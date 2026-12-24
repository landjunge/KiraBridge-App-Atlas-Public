"""Native route execution. A card names a tool; only this reviewed table maps it to a program.

Apple events go through the shared adapter library (see jxa.py)."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import jxa
from .flags import STRICT
from .jxa import Blocked, Uncertain
from .schema import PLACEHOLDER
from .tools import TOOLS

__all__ = ["TOOLS", "Blocked", "Uncertain", "run"]

TIMEOUT = 15


def bundle_of(app_id):
    """Installed app for a bundle id, asked from Spotlight."""
    done = subprocess.run(["/usr/bin/mdfind", f'kMDItemCFBundleIdentifier == "{app_id}"'],
                          capture_output=True, text=True, timeout=TIMEOUT)
    found = sorted(done.stdout.splitlines(), key=lambda p: (not p.startswith("/System/"), p))
    if not found:
        raise Blocked(f"app not found: {app_id}")
    return found[0]


class Refused(Blocked):
    """The runner's rules forbid this call; nothing was started."""


def check_values(card, route, values):
    """Refuse values that would act as switches, and targets that lead elsewhere."""
    previous = ""
    for template in route.get("args", []):
        for name in PLACEHOLDER.findall(template):
            guarded = route["tool"] in STRICT or not previous.startswith("-")
            if template.startswith("{") and guarded and values[name].startswith("-"):
                raise Refused(f"{name}: value must not start with '-'")
        previous = template
    action = next((a for a in card["actions"] if route in a["routes"]), {"params": {}})
    for name, spec in action["params"].items():
        if spec["type"] == "integer" and name in values:
            number = int(values[name])
            if not spec.get("min", number) <= number <= spec.get("max", number):
                raise Refused(f"{name}: outside the allowed range")
        if spec["type"] == "output_file" and name in values:
            target = Path(values[name])
            if target.is_symlink() or (target.is_dir()
                                       and any(p.is_symlink() for p in target.rglob("*"))):
                raise Refused(f"{name}: target is or contains a symlink")
            if action.get("on_existing") == "fail" and target.exists():
                raise Refused(f"{name}: target already exists")


def run(card, route, values, cwd, bundle=None):
    begun = time.perf_counter()
    if route["kind"] == "apple_event" and card["platform"] == "macos" and sys.platform == "darwin":
        check_values(card, route, values)  # existing export targets, ranges
        bundle = bundle or bundle_of(card["app"]["id"])
        jxa.launch(bundle)
        reply, ms = jxa.execute(bundle, route, values)
        return {"accepted": reply["ok"], "value": reply.get("value"), "error": reply.get("error"),
                "metrics": {"ms": (time.perf_counter() - begun) * 1000}}
    if route["kind"] != "cli":
        raise Blocked(f"no reviewed runner for route kind {route['kind']}")
    program = TOOLS[card["platform"]].get(route["tool"])
    if not program or not os.path.isfile(program):
        raise Blocked(f"tool not available: {route['tool']}")
    check_values(card, route, values)
    args = [PLACEHOLDER.sub(lambda m: values[m[1]], a) for a in route["args"]]
    env = {k: os.environ[k] for k in ("PATH", "LANG", "SYSTEMROOT") if k in os.environ}
    env.update(HOME=str(cwd), TMPDIR=tempfile.gettempdir())
    target = None
    if "stdout" in route:
        target = Path(values[PLACEHOLDER.fullmatch(route["stdout"])[1]])
        if not target.parent.is_dir():
            raise Blocked("output folder does not exist")
        if target.exists():
            raise Blocked("output file already exists")
    captured, complaints = tempfile.TemporaryFile(), tempfile.TemporaryFile()
    start = time.perf_counter()
    try:
        process = subprocess.Popen([program, *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=captured if target else subprocess.DEVNULL,
                                   stderr=complaints)
    except OSError as exc:
        raise Blocked(str(exc)) from exc
    metrics = {}
    if sys.platform == "win32":
        try:
            code = process.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise Uncertain("timeout") from None
    else:
        while True:
            pid, status, usage = os.wait4(process.pid, os.WNOHANG)
            if pid:
                break
            if time.perf_counter() > start + TIMEOUT:
                process.kill()
                process.wait()
                raise Uncertain("timeout")
            time.sleep(0.002)
        code = process.returncode = os.waitstatus_to_exitcode(status)
        rss = usage.ru_maxrss // 1024 if sys.platform == "darwin" else usage.ru_maxrss
        metrics = {"cpu_ms": round((usage.ru_utime + usage.ru_stime) * 1000, 1),
                   "max_rss_kb": rss}
    if code < 0:
        raise Uncertain("terminated by signal")
    # A failed call leaves no output file behind.
    if target and code == 0:
        captured.seek(0)
        target.write_bytes(captured.read())
    captured.close()
    complaints.seek(0)
    cause = complaints.read(4000).decode("utf-8", "replace").strip().splitlines()
    complaints.close()
    # Time from the call until the result is there, output writing included.
    metrics["ms"] = (time.perf_counter() - begun) * 1000
    # "error" goes to the caller only; it may name the user's files, so no receipt keeps it.
    return {"accepted": code == 0, "metrics": metrics,
            "error": None if code == 0 or not cause else cause[-1][:300]}
