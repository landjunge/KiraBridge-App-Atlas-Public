"""Test objects and independent expectations per app.

A provider creates its own objects, says what a property must be without asking the route
under test, and removes what it created. Everything else is derived from the dictionary.

oracle: "filesystem" or "fixture" (the value the harness put there itself) are independent of
the route; "app_readback" asks the same app again in a separate process.
"""

import hashlib
import html
import os
import plistlib
import shutil
import stat
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from unicodedata import normalize
from urllib.parse import unquote
from xml.etree import ElementTree

from . import jxa

SETUP_TIMEOUT = 90


def near(timestamp):
    def match(value):
        try:
            seconds = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except (AttributeError, ValueError):
            return False
        return abs(seconds - timestamp) <= 2
    return match


def nfc(value):
    """Finder stores some text decomposed; both forms are the same text."""
    return normalize("NFC", value) if isinstance(value, str) else value


def is_(expected):
    return lambda value: type(value) is type(expected) and nfc(value) == nfc(expected)


def same_address(url, path):
    """Finder escapes fewer characters than Python does; compare the decoded address."""
    return nfc(unquote(str(url).rstrip("/"))) == nfc(f"file://{path}")


def xattr(path, name):
    done = subprocess.run(["/usr/bin/xattr", "-px", name, str(path)], capture_output=True,
                          text=True)
    return bytes.fromhex("".join(done.stdout.split())) if done.returncode == 0 else b""


def finder_comment(path):
    data = xattr(path, "com.apple.metadata:kMDItemFinderComment")
    return plistlib.loads(data) if data else ""


def finder_label(path):
    """Finder's label index is stored reversed in the FinderInfo colour bits."""
    info = xattr(path, "com.apple.FinderInfo")
    bits = (info[9] >> 1) & 7 if len(info) > 9 else 0
    return 8 - bits if bits else 0


class Finder:
    suffix = ""  # set per run by the robot
    app_id = "com.apple.finder"
    bundle = "/System/Library/CoreServices/Finder.app"
    classes = ("file", "folder")
    write_oracle = "filesystem"
    excluded = {"delete": "would leave test items in the user's Trash",
                "empty": "destructive for the user's Trash", "eject": "affects real volumes",
                "quit": "stops the user's Finder", "open": "changes the user's windows",
                "reveal": "changes the user's windows", "select": "changes the user's selection"}

    def __init__(self, base=None):
        self.base = Path(base or Path.home() / "KiraBridge-Atlas-Test")

    def setup(self):
        self.root = self.base / f"run-{uuid.uuid4().hex[:8]}"
        self.control = self.root / "B" / "Kontrolle.txt"
        self.control.parent.mkdir(parents=True)
        self.control.write_text("Suedlicht 47\n")
        self.count = 0

    def cleanup(self):
        for path in [self.root, *self.root.rglob("*")]:
            if not path.is_symlink():
                os.chflags(path, 0)
        shutil.rmtree(self.root)
        if not any(self.base.iterdir()):
            self.base.rmdir()

    def snapshot(self):
        info = self.control.stat()
        return (self.control.read_bytes(), info.st_mtime_ns, info.st_flags,
                finder_comment(self.control), finder_label(self.control),
                sorted(p.name for p in self.control.parent.iterdir()))

    def fresh(self, cls):
        self.count += 1
        folder = self.root / "A" / f"{cls}-{self.count}"
        folder.mkdir(parents=True)
        if cls == "file":
            target = folder / f"Probe-47{self.suffix}.txt"
            target.write_text("Nordlicht 47\n" * 3)
        else:
            target = folder / f"Ordner-47{self.suffix}"
            target.mkdir()
            (target / "inhalt.txt").write_text("Nordlicht 47\n")
        return str(target)

    scratch = fresh  # every Finder object is new anyway

    def missing(self, cls):
        return str(self.root / "A" / "fehlt-47")

    def expected(self, cls, prop, ref):
        path = Path(ref)
        info = path.stat()
        values = {
            "name": lambda: is_(path.name),
            "name extension": lambda: is_(path.suffix[1:]),
            "comment": lambda: is_(finder_comment(path)),
            "label index": lambda: is_(finder_label(path)),
            "locked": lambda: is_(bool(info.st_flags & stat.UF_IMMUTABLE)),
            "URL": lambda: (lambda v: same_address(v, path)),
            "creation date": lambda: near(info.st_birthtime),
            "modification date": lambda: near(info.st_mtime),
            "size": lambda: is_(info.st_size) if path.is_file() else None,
            "physical size": lambda: is_(info.st_blocks * 512) if path.is_file() else None,
            "class": lambda: is_("folder" if path.is_dir() else "documentFile"),
        }
        match = values[prop]() if prop in values else None
        return (match, "filesystem") if match else None

    def change(self, cls, prop, ref, number):
        """Returns (new value, check(ref) -> bool, new ref) or None."""
        path = Path(ref)
        suffix = path.suffix
        if prop == "name":
            value = f"Neu-{number}-47{suffix}"
            renamed = path.with_name(value)
            return value, lambda: renamed.exists() and not path.exists()
        if prop == "name extension" and suffix:
            renamed = path.with_suffix(".md")
            return "md", lambda: renamed.exists() and not path.exists()
        if prop == "comment":
            value = f"Atlas {number} Küste"
            return value, lambda: nfc(finder_comment(path)) == value
        if prop == "label index":
            value = 1 + number % 7
            return value, lambda: finder_label(path) == value
        if prop == "locked":
            return True, lambda: bool(path.stat().st_flags & stat.UF_IMMUTABLE)
        return None

    def scenarios(self):
        """Commands beyond get/set: (action id, route, params, prepare(n) -> (values, check))."""
        def digest(path):
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()

        def duplicate(number):
            source = Path(self.fresh("file"))

            def check(_):
                others = [p for p in source.parent.iterdir() if p != source]
                return len(others) == 1 and digest(others[0]) == digest(source)
            return {"object": str(source)}, check

        def move(number):
            source = Path(self.fresh("file"))
            target = source.parent / "ziel"
            target.mkdir()
            wanted = digest(source)
            return ({"object": str(source), "container": str(target)},
                    lambda _: not source.exists() and digest(target / source.name) == wanted)

        def make_folder(number):
            parent = Path(self.fresh("folder"))
            name = f"Angelegt-{number}"
            return ({"container": str(parent), "name": name},
                    lambda _: (parent / name).is_dir())

        def exists(number):
            return {"object": self.fresh("file")}, lambda reply: reply["value"] is True

        obj = {"type": "app_object"}
        return [
            ("script.exists.file", {"command": "exists", "class": "file"}, {"object": obj},
             exists, "read", "filesystem"),
            ("script.duplicate", {"command": "duplicate", "class": "file"}, {"object": obj},
             duplicate, "write", "filesystem"),
            ("script.move", {"command": "move", "class": "file"},
             {"object": obj, "container": obj}, move, "write", "filesystem"),
            ("script.make.folder", {"command": "make", "class": "folder"},
             {"container": obj, "name": {"type": "text"}}, make_folder, "write", "filesystem"),
        ]


class Notes:
    """Works only on folders and notes it created in the default account."""

    suffix = ""  # set per run by the robot
    app_id = "com.apple.Notes"
    bundle = "/System/Applications/Notes.app"
    classes = ("note", "folder")
    write_oracle = "app_readback"
    excluded = {"show": "changes the user's windows", "open location": "changes the user's windows",
                "open": "changes the user's windows", "quit": "stops the user's app",
                "print": "would print", "close": "changes the user's windows",
                "save": "no scenario with a checkable file result"}

    def call(self, command, cls, prop=None, **values):
        route = {"command": command, "class": cls}
        if prop:
            route["property"] = prop
        # Preparing and checking may be slow; only the route under test has the usual limit.
        reply, _ = jxa.execute(self.bundle, route, values, timeout=SETUP_TIMEOUT)
        if not reply["ok"]:
            raise RuntimeError(f"Notes {command} {cls}: {reply['error']}")
        return reply["value"]

    def get(self, cls, prop, ref):
        return self.call("get", cls, prop, object=ref)

    def new_folder(self, suffix=""):
        name = f"AppAtlas-Test-{uuid.uuid4().hex[:6]}{suffix}"
        # No container: Notes creates it in the default account.
        reply = jxa.call(self.bundle, "make", {"class": "folder", "properties": {"name": name}},
                         timeout=SETUP_TIMEOUT)
        if not reply["ok"]:
            raise RuntimeError(f"Notes make folder: {reply['error']}")
        ref = reply["value"]
        self.folders.append(ref)
        return ref

    def new_note(self, folder, title, marker):
        ref = self.call("make", "note", container=folder,
                        body=f"<div><h1>{html.escape(title, quote=False)}</h1></div>"
                             f"<div>{marker}</div>")
        self.notes.append(ref)
        return ref

    def setup(self):
        self.folders, self.notes, self.count = [], [], 0
        self.started = time.time()
        self.home = self.new_folder()
        self.name = self.get("folder", "name", self.home)
        self.other = self.new_folder()
        # Read trials use objects that no write trial touches.
        self.note = self.new_note(self.home, "Nordlicht 47", "Kuestenprobe-47")
        self.created = time.time()
        self.writable_folder = self.new_folder()
        self.writable_note = self.new_note(self.writable_folder, "Entwurf 47", "Entwurf")
        self.control = self.new_note(self.other, "Suedlicht 47", "Kontrolle-47")
        # Read trials: one folder and note per name variant.
        self.readers = {"": {"note": self.note, "folder": self.home}}
        self.titles = {self.note: "Nordlicht 47", self.home: self.name}

    def cleanup(self):
        left = []
        for ref in self.notes:
            try:
                if self.get("note", "container", ref) in self.folders:
                    self.call("delete", "note", object=ref)
            except RuntimeError:
                pass  # already gone, e.g. removed by the delete trial
        for ref in self.folders:
            try:
                if self.call("exists", "folder", object=ref):
                    self.call("delete", "folder", object=ref)
                if self.call("exists", "folder", object=ref):
                    left.append(ref)
            except RuntimeError as exc:
                left.append(f"{ref}: {exc}")
        if left:
            raise RuntimeError(f"Notes test folders left behind: {left}")

    def snapshot(self):
        return tuple(self.get("note", p, self.control) for p in ("name", "plaintext", "container"))

    def fresh(self, cls):
        if self.suffix not in self.readers:
            folder = self.new_folder(self.suffix)
            title = f"Nordlicht 47{self.suffix}"
            note = self.new_note(folder, title, "Kuestenprobe-47")
            self.created = time.time()
            self.readers[self.suffix] = {"note": note, "folder": folder}
            self.titles.update({note: title, folder: self.get("folder", "name", folder)})
        return self.readers[self.suffix][cls]

    def scratch(self, cls):
        return self.writable_note if cls == "note" else self.writable_folder

    def missing(self, cls):
        ref = self.fresh(cls)
        return ref.rsplit("/", 1)[0] + "/p99999999"

    def expected(self, cls, prop, ref):
        def between(value):
            """Set while the harness created the note."""
            try:
                seconds = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
            except (AttributeError, ValueError):
                return False
            return self.started - 2 <= seconds <= self.created + 2

        note = {
            "name": is_(self.titles.get(ref)), "id": is_(ref),
            "container": is_(self.readers[self.suffix]["folder"]),
            "plaintext": lambda v: "Kuestenprobe-47" in str(v),
            "body": lambda v: "Kuestenprobe-47" in str(v) and "<div>" in str(v),
            "shared": is_(False), "password protected": is_(False),
            "creation date": between, "modification date": between,
        }
        folder = {"id": is_(ref), "shared": is_(False), "name": is_(self.titles.get(ref))}
        table = note if cls == "note" else folder
        return (table[prop], "fixture") if prop in table else None

    def change(self, cls, prop, ref, number):
        marker = f"Atlas-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"
        if cls == "note" and prop in ("name", "body"):
            value = (marker if prop == "name"
                     else f"<div><h1>{html.escape(marker, quote=False)}</h1></div>")
            read = "name" if prop == "name" else "plaintext"
            return value, lambda: marker in self.get("note", read, ref)
        if cls == "folder" and prop == "name":
            value = f"AppAtlas-Test-{marker}"
            return value, lambda: self.get("folder", "name", ref) == value
        return None

    def scenarios(self):
        def make_note(number):
            marker = f"Neu-{number}-{uuid.uuid4().hex[:4]}"

            def check(reply):
                ref = reply["value"]
                self.notes.append(ref)
                return (self.get("note", "container", ref) == self.home
                        and marker in self.get("note", "plaintext", ref))
            return {"container": self.home, "body": f"<div><h1>{marker}</h1></div>"}, check

        def delete_note(number):
            ref = self.new_note(self.home, f"Loeschen-{number}", "weg")
            return {"object": ref}, lambda _: self.get("note", "container", ref) != self.home

        def move_note(number):
            ref = self.new_note(self.home, f"Umzug-{number}", "umzug")
            return ({"object": ref, "container": self.other},
                    lambda _: self.get("note", "container", ref) == self.other)

        def delete_folder(number):
            ref = self.new_folder()
            return {"object": ref}, lambda _: not self.call("exists", "folder", object=ref)

        def exists(number):
            return {"object": self.note}, lambda reply: reply["value"] is True

        obj, text = {"type": "app_object"}, {"type": "text"}
        return [
            ("script.exists.note", {"command": "exists", "class": "note"}, {"object": obj},
             exists, "read", "fixture"),
            ("script.make.note", {"command": "make", "class": "note"},
             {"container": obj, "body": text}, make_note, "write", "app_readback"),
            ("script.delete.note", {"command": "delete", "class": "note"}, {"object": obj},
             delete_note, "destructive", "app_readback"),
            ("script.move.note", {"command": "move", "class": "note"},
             {"object": obj, "container": obj}, move_note, "write", "app_readback"),
            ("script.delete.folder", {"command": "delete", "class": "folder"}, {"object": obj},
             delete_folder, "destructive", "app_readback"),
        ]


def finder_info(path):
    return xattr(path, "com.apple.FinderInfo") or bytes(32)


def hidden(path):
    flags = int.from_bytes(finder_info(path)[8:10], "big")
    return bool(path.lstat().st_flags & stat.UF_HIDDEN or flags & 0x4000)


def stationery(path):
    return bool(int.from_bytes(finder_info(path)[8:10], "big") & 0x0800)


def volume_name():
    return next(p.name for p in Path("/Volumes").iterdir()
                if p.is_symlink() and p.resolve() == Path("/"))


def hfs_path(path):
    target = path.resolve()
    return ":".join([volume_name(), *target.parts[1:]]) + (":" if target.is_dir() else "")


def tree_size(path, measure):
    if not path.is_dir():
        return measure(path.lstat())
    return sum(measure(p.lstat()) for p in path.rglob("*") if not p.is_dir())


def plist_value(path, key):
    return plistlib.loads(Path(path).read_bytes()).get(key)


def test_folder(base):
    return Path(base or Path.home() / "KiraBridge-Atlas-Test")


def remove_test_folder(root, base):
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            os.chflags(path, 0)
    shutil.rmtree(root)
    try:
        base.rmdir()
    except OSError:
        pass  # other runs still use it


class SystemEvents:
    """Disk items, property lists and XML in its own test folder. Nothing else of System Events:
    no processes, user interface, keystrokes, login items, power commands or settings."""

    app_id = "com.apple.systemevents"
    bundle = "/System/Library/CoreServices/System Events.app"
    disk_classes = ("disk item", "file", "folder", "alias", "file package",
                    "property list file", "XML file")
    classes = (*disk_classes, "property list item", "XML element", "XML attribute")
    write_oracle = "filesystem"
    NAMES = {"disk item": "Probe-47.txt", "file": "Probe-47.txt", "folder": "Ordner-47",
             "alias": "Verweis-47", "file package": "Paket-47.rtfd",
             "property list file": "Probe-47.plist", "XML file": "Probe-47.xml"}
    TYPES = {"disk item": "public.plain-text", "file": "public.plain-text",
             "alias": "public.symlink", "file package": "com.apple.rtfd",
             "property list file": "com.apple.property-list", "XML file": "public.xml"}
    TYPED = ("file", "property list file", "XML file")  # carry an HFS type and creator
    ITEM, TEXT = "text", "Nordlicht 47"
    XML = ('<?xml version="1.0" encoding="UTF-8"?>\n<wurzel art="test">'
           '<kind nr="47">Nordlicht 47</kind></wurzel>\n')
    excluded = {
        "open": "can start programs and scripts",
        **dict.fromkeys(("log out", "restart", "shut down", "sleep"), "power and session"),
        **dict.fromkeys(("click", "key code", "keystroke", "perform", "select"),
                        "drives the user interface"),
        **dict.fromkeys(("connect", "disconnect"), "changes network connections"),
        **dict.fromkeys(("start", "stop"), "starts or stops the screen saver"),
        **dict.fromkeys(("abort transaction", "begin transaction", "end transaction",
                         "quit", "close", "save", "print", "count"),
                        "not a test-file function, or no route in the card format"),
    }

    def __init__(self, base=None):
        self.base = test_folder(base)

    def setup(self):
        self.root = self.base / f"run-{uuid.uuid4().hex[:8]}"
        control = self.root / "B"
        control.mkdir(parents=True)
        (control / "Kontrolle.txt").write_text("Suedlicht 47\n")
        (control / "Kontrolle.plist").write_bytes(plistlib.dumps({"text": "Suedlicht"}))
        (control / "Kontrolle.xml").write_text(self.XML.replace("Nordlicht", "Suedlicht"))
        self.count = 0

    def cleanup(self):
        remove_test_folder(self.root, self.base)

    def snapshot(self):
        files = sorted(p for p in (self.root / "B").iterdir() if p.name != ".DS_Store")
        return tuple((p.name, p.read_bytes(), p.stat().st_mtime_ns, p.stat().st_flags,
                      finder_info(p)) for p in files)

    def guard(self, values):
        for key in ("object", "container"):
            if key in values:
                path = Path(values[key])
                if ".." in path.parts or not path.is_relative_to(self.root / "A"):
                    raise RuntimeError(f"not a test object: {path}")

    def folder(self):
        self.count += 1
        folder = self.root / "A" / str(self.count)
        folder.mkdir(parents=True)
        return folder

    suffix = ""  # set per run by the robot

    def item(self, cls):
        stem, dot, extension = self.NAMES[cls].partition(".")
        path = self.folder() / f"{stem}{self.suffix}{dot}{extension}"
        if cls == "folder":
            path.mkdir()
            (path / "inhalt.txt").write_text("Nordlicht 47\n")
        elif cls == "file package":
            path.mkdir()
            (path / "TXT.rtf").write_text("{\\rtf1 Nordlicht 47}")
        elif cls == "alias":
            (path.parent / "Ziel-47.txt").write_text("Nordlicht 47\n")
            path.symlink_to(path.parent / "Ziel-47.txt")
        elif cls == "property list file":
            path.write_bytes(plistlib.dumps({self.ITEM: self.TEXT, "zahl": 47}))
        elif cls == "XML file":
            path.write_text(self.XML)
        else:
            path.write_text("Nordlicht 47\n" * 3)
        if cls in self.TYPED:
            info = b"TEXTttxt" + bytes(24)
            subprocess.run(["/usr/bin/xattr", "-wx", "com.apple.FinderInfo", info.hex(),
                            str(path)], check=True)
        return path

    def fresh(self, cls):
        if cls == "property list item":
            return {"object": str(self.item("property list file")), "item": self.ITEM}
        if cls in ("XML element", "XML attribute"):
            ref = {"object": str(self.item("XML file")), "element": "kind"}
            return {**ref, "attribute": "nr"} if cls == "XML attribute" else ref
        return str(self.item(cls))

    scratch = fresh

    def missing(self, cls):
        return str(self.root / "A" / "fehlt-47")

    def expected(self, cls, prop, ref):
        if cls not in self.disk_classes:
            table = {
                "property list item": {
                    "name": is_(self.ITEM), "kind": is_("string"), "value": is_(self.TEXT),
                    "text": lambda v: plistlib.loads(str(v).encode()) == self.TEXT},
                "XML element": {"name": is_("kind"), "value": is_(self.TEXT)},
                "XML attribute": {"name": is_("nr"), "value": is_("47")},
            }[cls]
            return (table[prop], "fixture") if prop in table else None
        path = Path(ref)
        info = path.lstat()
        parent = path.parent
        values = {
            "name": lambda: is_(path.name),
            "displayed name": lambda: is_(path.name),
            "name extension": lambda: is_(path.suffix[1:]),
            "POSIX path": lambda: is_(str(path)),
            "path": lambda: is_(hfs_path(path)),
            "URL": lambda: (lambda v: same_address(v, path)),
            "volume": lambda: is_(volume_name()),
            "id": lambda: is_(f"{path.name},-100,{info.st_ino}"),
            "container": lambda: is_(f"{parent.name},-100,{parent.stat().st_ino}"),
            "creation date": lambda: near(info.st_birthtime),
            "modification date": lambda: near(info.st_mtime),
            "size": lambda: is_(tree_size(path, lambda s: s.st_size)),
            "physical size": lambda: is_(tree_size(path, lambda s: s.st_blocks * 512)),
            "visible": lambda: is_(not hidden(path)),
            "package folder": lambda: is_(cls == "file package"),
            "busy status": lambda: is_(False),
        }
        fixtures = {"busy status", "package folder"}
        if cls in self.TYPES:
            values["type identifier"] = lambda: is_(self.TYPES[cls])
            fixtures.add("type identifier")
        if cls in (*self.TYPED, "alias", "file package"):
            values["stationery"] = lambda: is_(stationery(path))
        if cls in self.TYPED:
            values["file type"] = lambda: is_(finder_info(path)[:4].decode())
            values["creator type"] = lambda: is_(finder_info(path)[4:8].decode())
        if prop not in values:
            return None
        return values[prop](), "fixture" if prop in fixtures else "filesystem"

    def change(self, cls, prop, ref, number):
        if cls == "property list item" and prop == "text":
            marker = f"Atlas-{number}"
            return (plistlib.dumps(marker).decode(),
                    lambda: plist_value(ref["object"], self.ITEM) == marker)
        if cls not in self.disk_classes:
            return None
        path = Path(ref)
        if prop == "name":
            value = f"Neu-{number}-47{path.suffix}"
            renamed = path.with_name(value)
            return value, lambda: os.path.lexists(renamed) and not os.path.lexists(path)
        if prop == "visible":
            return False, lambda: hidden(path)
        if prop == "stationery":
            return True, lambda: stationery(path)
        return None

    def scenarios(self):
        obj, text = {"type": "app_object"}, {"type": "text"}
        plans = []

        def add(identifier, command, cls, params, prepare, effect="write",
                oracle="filesystem", prop=None):
            route = {"command": command, "class": cls}
            if prop:
                route["property"] = prop
            plans.append((identifier, route, params, prepare, effect, oracle))

        def slugged(cls):
            return cls.lower().replace(" ", "-")

        for cls in self.disk_classes:
            def modified(number, cls=cls):
                path = self.item(cls)
                wanted = f"2020-0{1 + number % 9}-02T03:04:05.000Z"
                seconds = datetime.fromisoformat(wanted.replace("Z", "+00:00")).timestamp()
                return ({"object": str(path), "value": wanted},
                        lambda _: abs(path.lstat().st_mtime - seconds) <= 2)

            def exists(number, cls=cls):
                return {"object": str(self.item(cls))}, lambda reply: reply["value"] is True

            add(f"set.{slugged(cls)}.modification-date", "set", cls,
                {"object": obj, "value": text}, modified, prop="modification date")
            add(f"script.exists.{slugged(cls)}", "exists", cls, {"object": obj}, exists, "read")

        for cls in self.TYPED:
            for prop, start in (("file type", 0), ("creator type", 4)):
                def four(number, cls=cls, start=start):
                    path = self.item(cls)
                    wanted = f"At{number % 100:02d}"
                    return ({"object": str(path), "value": wanted},
                            lambda _: finder_info(path)[start:start + 4] == wanted.encode())
                add(f"set.{slugged(cls)}.{slugged(prop)}", "set", cls,
                    {"object": obj, "value": text}, four, prop=prop)

        for cls in ("disk item", "file", "folder"):
            def delete(number, cls=cls):
                path = self.item(cls)
                return {"object": str(path)}, lambda _: not os.path.lexists(path)

            def move(number, cls=cls):
                source, target = self.item(cls), self.folder()
                moved = target / source.name
                return ({"object": str(source), "container": str(target)},
                        lambda _: not os.path.lexists(source) and os.path.lexists(moved))

            add(f"script.delete.{slugged(cls)}", "delete", cls, {"object": obj}, delete,
                "destructive")
            add(f"script.move.{slugged(cls)}", "move", cls, {"object": obj, "container": obj},
                move)

        def duplicate(number):
            source = self.item("file")

            def check(_):
                others = [p for p in source.parent.iterdir() if p.name != ".DS_Store"
                          and p != source]
                return len(others) == 1 and others[0].read_bytes() == source.read_bytes()
            return {"object": str(source)}, check

        add("script.duplicate.file", "duplicate", "file", {"object": obj}, duplicate)

        for cls in ("folder", "file"):
            def make(number, cls=cls):
                parent, name = self.folder(), f"Angelegt-{number}.txt"
                made = parent / name
                return ({"container": str(parent), "name": name},
                        lambda _: made.is_dir() if cls == "folder" else made.is_file())
            add(f"script.make.{cls}", "make", cls, {"container": obj, "name": text}, make)

        def make_item(number):
            path = self.item("property list file")
            value = f"Wert-{number}"
            return ({"container": str(path), "name": "neu", "value": value},
                    lambda _: plist_value(path, "neu") == value)

        def make_element(number):
            path = self.item("XML file")
            value = f"Wert-{number}"
            return ({"container": str(path), "name": "neu", "value": value},
                    lambda _: ElementTree.parse(path).getroot().findtext("neu") == value)

        add("script.make.property-list-item", "make", "property list item",
            {"container": obj, "name": text, "value": text}, make_item)
        add("script.make.xml-element", "make", "XML element",
            {"container": obj, "name": text, "value": text}, make_element)

        def set_item(number):
            ref, value = self.fresh("property list item"), f"Atlas-{number}"
            return ({**ref, "value": value},
                    lambda _: plist_value(ref["object"], self.ITEM) == value)

        def set_element(number):
            ref, value = self.fresh("XML element"), f"Atlas-{number}"
            return ({**ref, "value": value},
                    lambda _: ElementTree.parse(ref["object"]).getroot().findtext("kind")
                    == value)

        def set_attribute(number):
            ref, value = self.fresh("XML attribute"), f"Atlas-{number}"
            return ({**ref, "value": value},
                    lambda _: ElementTree.parse(ref["object"]).getroot().find("kind").get("nr")
                    == value)

        nested = {"object": obj, "element": text}
        add("set.property-list-item.value", "set", "property list item",
            {"object": obj, "item": text, "value": text}, set_item, prop="value")
        add("set.xml-element.value", "set", "XML element", {**nested, "value": text},
            set_element, prop="value")
        add("set.xml-attribute.value", "set", "XML attribute",
            {**nested, "attribute": text, "value": text}, set_attribute, prop="value")

        for cls in ("property list item", "XML element", "XML attribute"):
            def nested_exists(number, cls=cls):
                return self.fresh(cls), lambda reply: reply["value"] is True
            params = {key: obj if key == "object" else text for key in self.fresh(cls)}
            add(f"script.exists.{slugged(cls)}", "exists", cls, params, nested_exists, "read",
                "fixture")

        def delete_item(number):
            path = self.item("property list file")
            return ({"object": str(path), "item": self.ITEM},
                    lambda _: plist_value(path, self.ITEM) is None)

        add("script.delete.property-list-item", "delete", "property list item",
            {"object": obj, "item": text}, delete_item, "destructive")
        return plans


PROVIDERS = {p.app_id: p for p in (Finder, Notes, SystemEvents)}
