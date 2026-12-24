"""System Settings: read the names of a few panes every Mac has. Nothing is changed or shown.

The expected name is the one in the pane's own settings extension, read from disk. Each run
asks for another pane; that is what the robot's per-run suffix selects here.
"""

import plistlib
import subprocess
import uuid
from pathlib import Path

from .. import discover, jxa
from ..providers import is_
from ..verify import NAMES
from .image_events import running

EXTENSIONS = Path("/System/Library/ExtensionKit/Extensions")
PANES = ("com.apple.Appearance-Settings.extension",
         "com.apple.Software-Update-Settings.extension",
         "com.apple.Sound-Settings.extension",
         "com.apple.Accessibility-Settings.extension",
         "com.apple.Localization-Settings.extension")


def pane_names(language, folder=EXTENSIONS):
    """Pane id -> the name its extension declares for this language."""
    names = {}
    for bundle in sorted(Path(folder).glob("*.appex")):
        try:
            info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
            table = plistlib.loads(
                (bundle / "Contents/Resources/InfoPlist.loctable").read_bytes())
        except (OSError, plistlib.InvalidFileException):
            continue
        name = table.get(language, {}).get("CFBundleDisplayName")
        if name and info.get("CFBundleIdentifier") in PANES:
            names[info["CFBundleIdentifier"]] = name
    return names


class SystemSettings:
    app_id = "com.apple.systempreferences"
    bundle = "/System/Applications/System Settings.app"
    classes = ("pane",)
    suffix = ""  # set per run by the robot; chooses the pane
    write_oracle = "filesystem"
    excluded = {
        "reveal": "would move the user's open window to another pane",
        "authorize": "asks for an administrator password",
        "open": "changes the user's windows", "close": "changes the user's windows",
        "quit": "stops the user's app", "print": "would print",
        **{name: "panes cannot be created, changed or removed"
           for name in ("delete", "duplicate", "make", "move", "save")},
        "count": "no scenario with an independent expectation",
    }

    def __init__(self, extensions=EXTENSIONS, language=None):
        self.extensions, self.language = extensions, language
        self.started = not running("System Settings")
        self.absent = set()

    def setup(self):
        language = self.language or discover.host()["locale"].split("-")[0]
        self.names = pane_names(language, self.extensions)
        missing = [pane for pane in PANES if pane not in self.names]
        if missing:
            raise RuntimeError(f"no name on disk for {missing}")

    def cleanup(self):
        if not self.started:
            return
        try:
            subprocess.run(["/usr/bin/osascript", "-e",
                            f'tell application id "{self.app_id}" to quit'],
                           check=True, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"could not quit the app: {type(exc).__name__}") from exc

    def fresh(self, cls):
        return PANES[NAMES.index(self.suffix)]

    scratch = fresh

    def missing(self, cls):
        pane = f"com.apple.atlas-missing-{uuid.uuid4().hex[:8]}"
        self.absent.add(pane)
        return pane

    def guard(self, values):
        if set(values) != {"object"} or values["object"] not in {*PANES, *self.absent}:
            raise RuntimeError("only the listed panes are read")

    def snapshot(self):
        """Reading must not move the window: the pane shown stays the same."""
        return jxa.call(self.bundle, "get", {"object": [], "property": "current pane"})

    def expected(self, cls, prop, ref):
        if prop != "name":
            return None  # the id is the address itself
        return is_(self.names[ref]), "filesystem"

    def change(self, cls, prop, ref, number):
        return None

    def scenarios(self):
        def exists(number):
            return {"object": self.fresh("pane")}, lambda reply: reply["value"] is True

        return [("script.exists.pane", {"command": "exists", "class": "pane"},
                 {"object": {"type": "app_object"}}, exists, "read", "fixture")]


PROVIDERS = (SystemSettings,)
