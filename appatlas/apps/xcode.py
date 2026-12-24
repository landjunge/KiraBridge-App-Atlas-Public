"""Xcode: plain text files made here, opened as source documents. No project is touched.

Nothing is built, run, tested or cleaned. The robot starts Xcode itself, without restoring
earlier windows, and refuses to work if Xcode is already running or shows any document.
Read only. A text set through the dictionary does not mark the document as modified, and there
is no save command: "close saving yes" leaves the file unchanged, so a write cannot be proven.
"""

import os
import signal
import subprocess
import time

from .. import jxa
from ..providers import is_
from .image_events import Documents, by_name, running

CLASS = "source document"


def translate(route, values):
    return by_name(CLASS, route, values)


class Xcode(Documents):
    app_id = "com.apple.dt.Xcode"
    bundle = "/Applications/Xcode.app"
    process = "Xcode"
    extension = "txt"
    cls = CLASS
    classes = (CLASS,)
    close_arguments = {"arguments": {"saving": "no"}}
    excluded = {
        **{name: "would execute code" for name in ("build", "run", "test", "clean", "debug",
                                                   "attach", "stop")},
        "create temporary debugging workspace": "for debugging, which executes code",
        "open": "the card standard has no such command",
        "close": "the card standard has no such command",
        "quit": "stops the user's app",
        "set": "the change never reaches the file, so it cannot be proven",
        **{name: "no scenario on the harness's own documents"
           for name in ("count", "delete", "make", "move")},
    }

    def __init__(self, base=None, start=True):
        super().__init__(base)
        self.pid = None
        if start:
            self.start()

    def start(self):
        """Started here so that the robot's own launch cannot restore the user's windows."""
        if running(self.process):
            raise RuntimeError("Xcode is already running; its windows are not touched")
        subprocess.run(["/usr/bin/open", "-g", "-j", "-a", self.bundle, "--args",
                        "-ApplePersistenceIgnoreState", "YES"], check=True, timeout=60)
        deadline = time.monotonic() + 90
        while True:
            time.sleep(3)
            found = subprocess.run(["/usr/bin/pgrep", "-x", self.process], capture_output=True,
                                   text=True).stdout.split()
            if found:
                self.pid = int(found[0])
                try:
                    reply = jxa.call(self.bundle, "count",
                                     {"object": [], "element": "document"})
                    break
                except (jxa.Blocked, jxa.Uncertain):
                    pass
            if time.monotonic() > deadline:
                self.quit()
                raise RuntimeError("Xcode does not answer; a dialog may be open")
        if not reply["ok"] or reply["value"] != 0:
            self.quit()
            raise RuntimeError("Xcode shows documents that are not from this run")

    def alive(self):
        """An Apple event would start a closed Xcode again, then with the user's windows."""
        if self.pid:
            try:
                os.kill(self.pid, 0)
            except ProcessLookupError:
                self.pid = None
                self.opened.clear()
                raise RuntimeError("the started Xcode has ended") from None

    def quit(self):
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            self.pid = None

    def write(self, path, number):
        path.write_text(f"Nordlicht {number}\nKuestenprobe\n", encoding="utf-8")

    def open(self, path):
        self.alive()
        super().open(path)
        target = {"object": [{"class": CLASS, "name": path.name}]}
        deadline = time.monotonic() + 20
        while not jxa.call(self.bundle, "exists", target)["value"]:
            if time.monotonic() > deadline:
                raise RuntimeError("the test file did not appear as a source document")
            time.sleep(0.5)

    def cleanup(self):
        self.started = False  # ended below by process id, not by an Apple event
        try:
            try:
                self.alive()
            except RuntimeError:
                pass  # nothing left to close
            super().cleanup()
        finally:
            self.quit()

    def expected(self, cls, prop, ref):
        path = self.folder / ref
        values = {"name": (lambda: is_(path.name), "filesystem"),
                  "path": (lambda: is_(str(path)), "filesystem"),
                  "text": (lambda: is_(path.read_text(encoding="utf-8")), "filesystem"),
                  "modified": (lambda: is_(False), "fixture")}
        if prop not in values:
            return None
        match, oracle = values[prop]
        return match(), oracle

    def scenarios(self):
        return [(identifier.replace(" ", "-"), *rest)
                for identifier, *rest in super().scenarios()]


PROVIDERS = (Xcode,)
TRANSLATORS = {Xcode.app_id: translate}
