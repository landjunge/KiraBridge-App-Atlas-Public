"""Terminal, reading only, and only two windows this run opens itself.

Each window runs a fixed script that records its tty and process id and waits; Terminal names
the tab after the script file. Nothing is typed into any session. Of other windows only the tab title is read, to find the own one. Objects are
passed as the shared driver's references, so no translation of its own is needed: a tab has no
identifier and can only be addressed below its window.
"""

import os
import shlex
import signal
import subprocess
import time
import uuid
from pathlib import Path

from .. import discover, jxa
from ..providers import is_
from .image_events import Documents

SECONDS = 240  # how long a test window stays busy


class Terminal(Documents):
    app_id = "com.apple.Terminal"
    bundle = "/System/Applications/Utilities/Terminal.app"
    process = "Terminal"
    extension = "command"
    classes = ()  # only the scenarios below: nothing is read from a session the run did not open
    excluded = {
        "do-script": "runs any code", "get-url": "opens an address",
        "close": "the card standard has no such command", "quit": "would end the user's sessions",
        "print": "would print",
        **{name: "not part of a read-only card" for name in ("open", "save", "count", "delete",
                                                           "duplicate", "exists", "make",
                                                           "move")},
    }

    # The three places that touch the machine; tests replace them.
    def launch(self, script):
        subprocess.run(["/usr/bin/open", "-g", "-a", "Terminal", str(script)], check=True)

    def process_of(self, pid):
        """(tty, start time, command) of a running process, or None."""
        out = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "tty=,lstart=,command="],
                             capture_output=True, text=True, env={"LC_ALL": "C"}).stdout.split(None, 6)
        return (out[0], " ".join(out[1:6]), out[6].strip()) if len(out) == 7 else None

    def kill(self, pid):
        os.kill(pid, signal.SIGTERM)

    def pause(self):
        time.sleep(0.25)

    def setup(self):
        """Either both test windows stand, or whatever was opened is taken down again."""
        self.windows = []
        self.root = self.base / f"run-{uuid.uuid4().hex[:8]}"
        self.root.mkdir(parents=True)
        try:
            self.test, self.control = self.window("Test"), self.window("Kontrolle")
        except BaseException as exc:
            try:
                self.cleanup()
            except RuntimeError as left:
                raise RuntimeError(f"{exc}; cleanup: {left}") from exc
            raise

    def window(self, label):
        title = f"atlas-{label}-{uuid.uuid4().hex[:6]}"
        script, seen = self.root / f"{title}.command", self.root / f"{title}.tty"
        # A duration no other process has: it tells this script's sleep from any other.
        argument = f"{SECONDS}.{uuid.uuid4().int % 1_000_000:06d}"
        script.write_text("#!/bin/sh\n"
                          "echo 'App Atlas Testfenster'\n"
                          f"echo $$ > {shlex.quote(str(seen) + '.pid')}\n"
                          f"tty > {shlex.quote(str(seen))}\n"
                          f"exec /bin/sleep {argument}\n", encoding="utf-8")
        script.chmod(0o700)
        found = {"title": script.name, "seen": seen, "command": f"/bin/sleep {argument}",
                 "pid": None, "tty": None, "start": None, "id": None}
        self.windows.append(found)  # before opening: a half-made window is cleaned up too
        self.launch(script)
        for _ in range(60):
            pid = self.pid_of(found)
            process = self.process_of(pid) if pid and seen.exists() else None
            if process and process[2] == found["command"]:
                break
            self.pause()
        else:
            raise RuntimeError("the test window did not start")
        found.update(pid=pid, tty=seen.read_text().strip(), start=process[1])
        ids = self.listed(found["title"])
        if len(ids) != 1:
            raise RuntimeError("the test window was not found")
        found["id"] = ids[0]
        _, _, shared = jxa.library()
        found["window"] = shared.encode_ref([{"class": "window", "id": ids[0]}])
        found["tab"] = shared.encode_ref([{"class": "window", "id": ids[0]},
                                          {"class": "tab", "index": 0}])
        self.own.update((found["window"], found["tab"]))
        return found

    def pid_of(self, found):
        if found["pid"]:
            return found["pid"]
        try:
            return int(Path(f"{found['seen']}.pid").read_text())
        except (OSError, ValueError):
            return None

    def own_process(self, found):
        """The script's own sleep if it still runs: a reused process id does not count."""
        pid = self.pid_of(found)
        process = self.process_of(pid) if pid else None
        if not process or process[2] != found["command"]:
            return None
        if found["start"] and process[1] != found["start"]:
            return None
        if found["tty"] and process[0] != found["tty"].removeprefix("/dev/"):
            return None
        return pid

    def ask(self, operation, params):
        reply = jxa.call(self.bundle, operation, params)
        return reply["value"] if reply["ok"] else None

    def listed(self, title):
        """Ids of the windows whose first tab carries this run's title. A tty alone is not
        enough: a closed window still reports one that may belong to another window by now."""
        windows = self.ask("list", {"object": [], "element": "window"})
        if windows is None:
            raise RuntimeError("could not list windows")
        ids = [w["id"] if isinstance(w, dict) else w for w in windows]
        return [i for i in ids
                if self.ask("get", {"object": [{"class": "window", "id": i},
                                               {"class": "tab", "index": 0}],
                                    "property": "custom title"}) == title]

    def read(self, ref, prop):
        _, _, shared = jxa.library()
        reply = jxa.call(self.bundle, "get", {"object": shared.decode_ref(ref), "property": prop})
        return reply["value"] if reply["ok"] else None

    def missing(self, cls):
        _, _, shared = jxa.library()
        chain = [{"class": "window", "id": 999999999}]
        value = shared.encode_ref(chain + ([{"class": "tab", "index": 0}] if cls == "tab" else []))
        self.own.add(value)
        return value

    def scenarios(self):
        test = self.test
        cases = [
            ("window", "name", lambda v: test["title"].removesuffix(".command") in str(v),
             "fixture"),
            ("tab", "tty", is_(test["tty"]), "filesystem"),
            ("tab", "busy", is_(True), "fixture"),
            ("tab", "processes", lambda v: "sleep" in [str(p) for p in v], "fixture"),
            ("tab", "custom title", is_(test["title"]), "fixture"),
        ]
        found = []
        for cls, prop, match, oracle in cases:
            def prepare(number, cls=cls, match=match):
                return {"object": test[cls]}, lambda reply: match(reply["value"])

            found.append((discover.slug("get", cls, prop),
                          {"command": "get", "class": cls, "property": prop},
                          {"object": {"type": "app_object"}}, prepare, "read", oracle))
        return found

    def snapshot(self):
        """Reading must leave the control window as it is."""
        return [self.read(self.control["tab"], prop) for prop in ("tty", "custom title", "busy")]

    def cleanup(self):
        """End only this run's own scripts, close only their windows and read back that they
        are gone. Whatever cannot be shown to be done is reported, not forced."""
        windows, self.windows = self.windows, []
        problems = []
        for found in windows:
            pid = self.own_process(found)
            if pid:
                try:
                    self.kill(pid)
                except ProcessLookupError:
                    pass
                for _ in range(20):
                    if not self.own_process(found):
                        break
                    self.pause()
                else:
                    problems.append(f"{found['title']}: its script still runs")
        for found in windows:
            try:
                problems += self.close_window(found["title"])
            except (RuntimeError, jxa.Blocked, jxa.Uncertain) as exc:
                problems.append(f"{found['title']}: {exc}")
        for path in self.root.iterdir():
            path.unlink()
        self.root.rmdir()
        if not any(self.base.iterdir()):
            self.base.rmdir()
        if problems:
            raise RuntimeError("; ".join(problems))

    def close_window(self, title):
        for ident in self.listed(title):
            window = [{"class": "window", "id": ident}]
            tab = [*window, {"class": "tab", "index": 0}]
            tabs = self.ask("list", {"object": window, "element": "tab"})
            if tabs is None or len(tabs) != 1:
                return [f"{title}: the window has other tabs, left open"]
            for _ in range(20):
                if self.ask("get", {"object": tab, "property": "busy"}) is False:
                    break
                self.pause()
            else:
                return [f"{title}: still busy, left open"]
            jxa.call(self.bundle, "command.close", {"direct": {"$object": window}})
            self.pause()
            if ident in self.listed(title) \
                    and self.ask("get", {"object": window, "property": "visible"}) is not False:
                return [f"{title}: still listed after closing"]
        return []


PROVIDERS = (Terminal,)
