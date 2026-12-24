"""One targeted run of the twelve PhotoKit routes, on two synthetic pictures made for it.

usage: APPATLAS_PHOTOS_HELPER=<KBAAPhotos.app> python -B scripts/photokit_check.py <pictures> <out>

Only objects created by this run are addressed: two albums named "AppAtlas-PhotoKit ..." and two
imported pictures (01 is the subject, 02 the control). Deleting shows system dialogs, four in
all; deleted pictures stay 30 days in "Recently Deleted". An unclear outcome (including a
declined dialog) stops the run; nothing is tried another way. Holds build/native.lock.
"""

import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from appatlas import discover, execpath, jxa, package, photokit, robot, runners, schema  # noqa: E402

PHOTOS = "/System/Applications/Photos.app"
DRAFT = ROOT / "cards/drafts/photos-photokit/card.json"
NOTHING = "00000000-0000-0000-0000-000000000000/L0/001"


class Failed(Exception):
    pass


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Check:
    def __init__(self, out, call, scripting, host, fingerprint, library="0.5.0"):
        """call(route, values) -> runner result; scripting(operation, params) -> value, the
        independent view through the Photos scripting dictionary."""
        self.out, self.call, self.scripting, self.host = Path(out), call, scripting, host
        self.card = json.loads(DRAFT.read_text("utf-8"))
        self.fingerprint, self.library = fingerprint, library
        self.receipts, self.done, self.control = [], [], None

    def action(self, name):
        return next(a for a in self.card["actions"] if a["id"] == name)

    def run(self, name, values):
        return self.call(self.action(name)["routes"][0], values)

    def ok(self, name, values):
        reply = self.run(name, values)
        if not reply["accepted"]:
            raise Failed(f"{name}: {reply['error']}")
        return reply["value"], reply["metrics"]["ms"]

    def asset(self, identifier):
        return self.ok("asset", {"id": identifier, "hashes": "true"})[0]

    def control_unchanged(self):
        if self.control is None:
            return True
        now = self.asset(self.control[0])
        return (now["sha256_current"], now["favorite"], now["edited"]) == self.control[1]

    def check(self, name, values, proof, negative):
        """positive (proof says the effect happened), negative (must be refused), control."""
        cases, ms, value = {}, 0, None
        try:
            value, ms = self.ok(name, values)
            cases["positive"] = "pass" if proof(value) else "fail"
        except Failed as exc:
            cases["positive"] = f"fail: {exc}"
        cases["negative"] = "fail" if negative()["accepted"] else "pass"
        cases["control_unchanged"] = "pass" if self.control_unchanged() else "fail"
        self.record(name, cases, ms)
        print(name, cases, flush=True)
        if set(cases.values()) != {"pass"}:
            raise Failed(f"{name}: {cases}")
        return value

    def record(self, name, cases, ms):
        if set(cases.values()) != {"pass"}:
            return
        action = self.action(name)
        route = action["routes"][0]
        self.receipts.append({
            "format": "kb-receipt/1", "mode": "native", "action": name, "route": route["id"],
            "digest": schema.action_digest(self.card, action, route),
            "plan_sha256": schema.digest(Path(__file__).read_bytes()),
            "oracle": "photokit+scripting+filesystem",
            "host": {k: self.host[k]
                     for k in ("platform", "os", "arch", "locale", "version", "build")},
            "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "python": platform.python_version(), "runs": 1, "passed": 1, "variants": 1,
            "cases": cases, "metrics": {"p50_ms": ms, "p95_ms": ms}, "ack_reliable": True,
            "path": execpath.fingerprint("adapter"),
            "adapter": {"library": self.library, "adapter": "macos.photos",
                        "sha256": self.fingerprint}})
        self.done.append(name)
        card = {**self.card, "actions": [a for a in self.card["actions"] if a["id"] in self.done]}
        robot.checkpoint(self.out, card, self.receipts)

    def package(self):
        if not self.done:
            return None
        card = {**self.card, "actions": [a for a in self.card["actions"] if a["id"] in self.done]}
        target = self.out / f"{card['id']}-{card['version']}.kbcard"
        target.write_bytes(package.build(card, self.receipts))
        return target

    def scenario(self, pictures, work):
        stamp = time.strftime("%Y-%m-%d %H%M%S")
        names = [f"AppAtlas-PhotoKit {stamp}", f"AppAtlas-PhotoKit {stamp} B"]
        subject, control, other = work / "01.png", work / "02.png", work / "01-gespiegelt.png"
        shutil.copy2(Path(pictures) / "01-Orientierung.png", subject)
        shutil.copy2(Path(pictures) / "02-Farbtafel.png", control)
        mirror(subject, other, work)

        def scripted(cls, identifier):
            return self.scripting("exists", {"object": [{"class": cls, "id": identifier}]})

        self.check("status", {}, lambda v: v["authorization"] == "authorized",
                   # status takes no value, so the refused case is an unknown parameter
                   lambda: self.call({**self.action("status")["routes"][0],
                                      "params": {"nothing": "{x}"}}, {"x": "1"}))
        album = self.check("album-create", {"name": names[0]},
                           lambda v: scripted("album", v["album"]),
                           lambda: self.run("album-create", {"name": ""}))["album"]
        control_id = self.ok("import", {"files": str(control), "album": album})[0]["ids"][0]
        first = self.asset(control_id)
        self.control = (control_id, (first["sha256_current"], False, False))
        item = self.check(
            "import", {"files": str(subject), "album": album},
            lambda v: self.asset(v["ids"][0])["sha256_original"] == sha(subject),
            lambda: self.run("import", {"files": str(work / "fehlt.png"), "album": album})
        )["ids"][0]
        missing = {"id": NOTHING}
        self.check("asset", {"id": item, "hashes": "true"},
                   lambda v: v["sha256_original"] == sha(subject) and not v["edited"],
                   lambda: self.run("asset", {**missing, "hashes": "true"}))
        self.check("album-assets", {"album": album, "limit": "10"},
                   lambda v: {a["id"] for a in v["assets"]} == {item, control_id},
                   lambda: self.run("album-assets", {"album": NOTHING, "limit": "10"}))
        self.check("set-favorite", {"id": item, "favorite": "true"},
                   lambda v: self.scripting("get", {"object": [{"class": "media item", "id": item}],
                                                    "property": "favorite"}) is True,
                   lambda: self.run("set-favorite", {**missing, "favorite": "true"}))
        target = work / "export.png"
        self.check("export", {"id": item, "path": str(target), "version": "original"},
                   lambda v: sha(target) == sha(subject),
                   lambda: self.run("export", {"id": item, "path": str(target),
                                               "version": "original"}))

        def edited(value):
            now = self.asset(item)
            return now["edited"] and now["sha256_current"] != sha(subject) \
                and now["sha256_original"] == sha(subject)

        self.check("edit", {"id": item, "image": str(other)}, edited,
                   lambda: self.run("edit", {**missing, "image": str(other)}))
        self.check("revert", {"id": item},
                   lambda v: not self.asset(item)["edited"]
                   and self.asset(item)["sha256_current"] == sha(subject),
                   lambda: self.run("revert", missing))
        second = self.ok("album-create", {"name": names[1]})[0]["album"]
        self.check("album-add", {"album": second, "ids": item},
                   lambda v: [a["id"] for a in self.ok(
                       "album-assets", {"album": second, "limit": "10"})[0]["assets"]] == [item],
                   lambda: self.run("album-add", {"album": NOTHING, "ids": item}))
        self.check("delete-album", {"album": second},
                   lambda v: not scripted("album", second) and self.asset(item)["id"] == item,
                   lambda: self.run("delete-album", {"album": NOTHING}))
        self.check("delete-assets", {"ids": item},
                   lambda v: not self.run("asset", {"id": item, "hashes": "false"})["accepted"],
                   lambda: self.run("delete-assets", {"ids": NOTHING}))
        # Clean up the control picture and the first album: two more dialogs.
        self.control = None
        self.ok("delete-assets", {"ids": control_id})
        self.ok("delete-album", {"album": album})
        return {"albums": names, "assets": [item, control_id]}


def mirror(source, target, work):
    """The same picture mirrored, made with the verified sips card: same size, other pixels."""
    card = package.read(sorted((ROOT / "dist/macos").glob("macos.sips-*.kbcard"))[-1])["card"]
    route = next(a for a in card["actions"] if a["id"] == "flip-horizontal")["routes"][0]
    if not runners.run(card, route, {"source": str(source), "target": str(target)}, work)[
            "accepted"]:
        raise Failed("sips did not mirror the picture")


def main(pictures, out):
    helper = os.environ[photokit.HELPER]
    used = photokit.adapter(helper)
    host = discover.host()
    app = discover.macos_app(PHOTOS)[0]
    host.update(version=app["version"], build=app["build"], app_id=app["id"])

    def scripting(operation, params):
        reply = jxa.call(PHOTOS, operation, params, timeout=120)
        return reply["value"] if reply["ok"] else False

    lock = Path(os.environ.get("APPATLAS_LOCK", ROOT / "build/native.lock"))
    lock.mkdir()  # fails if someone else is testing
    work = Path(tempfile.mkdtemp(prefix="atlas-photokit-")).resolve()
    check = Check(out, lambda route, values: photokit.run(route, values, used=used), scripting,
                  host, photokit.fingerprint())
    try:
        jxa.launch(PHOTOS)
        print(json.dumps(check.scenario(pictures, work), ensure_ascii=False))
    except (Failed, runners.Blocked, runners.Uncertain, jxa.Blocked, jxa.Uncertain) as exc:
        print(f"STOPPED: {type(exc).__name__}: {exc}\nObjects of this run may remain in albums "
              "named 'AppAtlas-PhotoKit ...'.")
    finally:
        print("package", check.package(), "verified", len(check.done), "of 12")
        shutil.rmtree(work, ignore_errors=True)
        lock.rmdir()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
