"""Image Events: properties of PNG files made here, addressed by their unique file name.

The expectation is what was written into the file. Never lists images; only images opened
here are read and closed.
"""

import shutil
import struct
import subprocess
import uuid
import zlib
from pathlib import Path

from .. import jxa
from ..providers import is_


def by_name(cls, route, values):
    """Route -> (operation, parameters): the object is the file name of an open ``cls``."""
    command = route["command"]
    if command not in ("get", "set", "exists"):
        raise jxa.Blocked(f"{command} is not translated")
    params = {"object": [{"class": cls, "name": values["object"]}]}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        params["value"] = values["value"]
    return command, params


def translate(route, values):
    return by_name("image", route, values)


def running(process):
    try:
        return subprocess.run(["/usr/bin/pgrep", "-x", process],
                              capture_output=True).returncode == 0
    except OSError:
        return False


def png(width, height, gray, dpi):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    row = b"\0" + (b"\x80" if gray else b"\x40\x80\xc0") * width
    per_metre = round(dpi / 0.0254)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0 if gray else 2, 0, 0, 0))
            + chunk(b"pHYs", struct.pack(">IIB", per_metre, per_metre, 1))
            + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b""))


class Documents:
    """Files made here and opened in the app; everything is addressed by unique file name."""

    suffix = ""  # set per run by the robot
    write_oracle = "filesystem"

    def __init__(self, base=None):
        self.base = Path(base or Path.home() / "KiraBridge-Atlas-Test")
        self.started = not running(self.process)
        self.own, self.opened = set(), []

    def setup(self):
        self.root = self.base / f"run-{uuid.uuid4().hex[:8]}"
        self.folder = self.root / "A"
        self.folder.mkdir(parents=True)
        self.control = self.root / f"Kontrolle.{self.extension}"
        self.write(self.control, 0)
        self.count = 0

    def new_name(self):
        name = f"atlas-{uuid.uuid4().hex[:8]}{self.suffix}.{self.extension}"
        self.own.add(name)
        return name

    def fresh(self, cls):
        self.close()
        self.count += 1
        name = self.new_name()
        self.write(self.folder / name, self.count)
        self.open(self.folder / name)
        return name

    scratch = fresh

    def open(self, path):
        self.opened.append(path.name)
        reply = jxa.call(self.bundle, "command.open", {"direct": {"$path": str(path)}})
        if not reply["ok"]:
            raise RuntimeError(f"could not open the test file: {reply['error']}")

    def close(self):
        while self.opened:
            name = self.opened.pop()
            target = [{"class": self.cls, "name": name}]
            if jxa.call(self.bundle, "exists", {"object": target})["value"]:
                reply = jxa.call(self.bundle, "command.close",
                                 {"direct": {"$object": target}, **self.close_arguments})
                if not reply["ok"]:
                    raise RuntimeError(f"could not close a test file: {reply['error']}")

    def missing(self, cls):
        name = f"atlas-missing-{uuid.uuid4().hex[:8]}.{self.extension}"
        self.own.add(name)
        return name

    def guard(self, values):
        for key in ("object", "container"):
            if key in values and values[key] not in self.own:
                raise RuntimeError("not an object of this test run")

    def snapshot(self):
        """Reading must change neither the control file nor any test file."""
        files = sorted(p for p in self.root.rglob("*") if p.is_file())
        return [(p.name, p.stat().st_mtime_ns, p.read_bytes()) for p in files]

    def cleanup(self):
        try:
            self.close()
            if self.started:
                subprocess.run(["/usr/bin/osascript", "-e",
                                f'tell application id "{self.app_id}" to quit'],
                               check=True, capture_output=True, timeout=30)
        except subprocess.SubprocessError as exc:
            raise RuntimeError(f"could not quit the app: {type(exc).__name__}") from exc
        finally:
            shutil.rmtree(self.root)
            if not any(self.base.iterdir()):
                self.base.rmdir()

    def change(self, cls, prop, ref, number):
        return None

    def scenarios(self):
        def exists(number):
            return {"object": self.fresh(self.cls)}, lambda reply: reply["value"] is True

        route = {"command": "exists", "class": self.cls}
        return [(f"script.exists.{self.cls}", route, {"object": {"type": "app_object"}},
                 exists, "read", "fixture")]


NO_NEGATIVE = ("the shared driver cannot refuse this command on a missing object before the "
               "call; its outcome would be unknown")


class ImageEvents(Documents):
    app_id = "com.apple.imageevents"
    bundle = "/System/Library/CoreServices/Image Events.app"
    process = "Image Events"
    extension = "png"
    cls = "image"
    classes = ("image",)
    close_arguments = {}
    excluded = {
        **{name: NO_NEGATIVE for name in ("open", "close", "save", "crop", "flip", "pad",
                                          "rotate", "scale", "embed", "match", "unembed")},
        "delete": "would delete files through another app",
        "move": "no scenario for disk items",
        "quit": "stops the app", "print": "would print",
    }

    def shape(self, number):
        """Size, colour model and resolution differ from file to file."""
        return 11 + number % 7, 5 + number % 5, number % 2 == 1, 144 if number % 3 == 0 else 72

    def write(self, path, number):
        path.write_bytes(png(*self.shape(number)))

    def expected(self, cls, prop, ref):
        path = self.folder / ref
        data = path.read_bytes()
        width, height, depth, color = struct.unpack(">IIBB", data[16:26])
        gray = color == 0
        per_metre = struct.unpack(">I", data[data.index(b"pHYs") + 4:][:4])[0]

        def resolution(value):
            return (isinstance(value, list) and len(value) == 2
                    and all(abs(v - per_metre * 0.0254) < 0.5 for v in value))

        values = {
            "name": lambda: is_(path.name),
            "dimensions": lambda: is_([width, height]),
            "file type": lambda: is_("PNG"),
            "bit depth": lambda: is_("two hundred fifty six grays" if gray
                                     else "millions of colors"),
            "color space": lambda: is_("Gray" if gray else "RGB"),
            "resolution": lambda: resolution,
            "location": lambda: is_(f"{path.parent.name},-100,{path.parent.stat().st_ino}"),
        }
        if prop not in values:
            return None
        return values[prop](), "filesystem"


PROVIDERS = (ImageEvents,)
TRANSLATORS = {ImageEvents.app_id: translate}
