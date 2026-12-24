"""Photos: only objects this process made itself are ever addressed.

No selection and no library-wide list is used. Albums and folders are removed afterwards.
Imported media cannot be deleted by script, so everything that needs a picture is off unless
APPATLAS_PHOTOS_MEDIA=1 is set; it then imports copies of synthetic test pictures.
"""

import hashlib
import json
import os
import struct
import uuid
from pathlib import Path

from .. import jxa
from ..providers import SETUP_TIMEOUT, is_, nfc, remove_test_folder, test_folder
from ..verify import NAMES

# Imports are permanent: one control picture, five import runs, one negative case.
MAX_IMPORTS = 7
SUFFIX = {"album": "/L0/040", "folder": "/L0/020", "media item": "/L0/001"}
IMAGES = Path.home() / "Claude-Arbeiten" / "Atlas-Fotos-Testbilder-20261224"
# Imported pictures, for a later clean-up; APPATLAS_PHOTOS_ASSETS names another file.
ASSETS = Path.home() / "KiraBridge-App-Atlas" / "build" / "photos-test-assets.json"


def image_size(data):
    """Pixel size from a PNG or JPEG header, or None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if data[:2] != b"\xff\xd8":
        return None
    at = 2
    while at + 9 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[at + 5:at + 9])
            return width, height
        at += 2 + struct.unpack(">H", data[at + 2:at + 4])[0]
    return None


def record(path, entry):
    """Append to the list of imported pictures; earlier entries are never dropped."""
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(entries, list):
        raise RuntimeError("asset record is not a list; nothing is imported")
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps([*entries, entry], indent=1), encoding="utf-8")
    temporary.replace(path)


def exported(folder):
    return [p for p in Path(folder).rglob("*") if p.is_file() and p.name != ".DS_Store"]


def translate(route, values):
    """The shared translation has no form for import, export and add."""
    command = route["command"]

    def one(cls, identifier):
        return {"$object": [{"class": cls, "id": identifier}]}

    if command == "import":
        # Without "skip check duplicates" Photos may stop and ask on screen.
        return "command.import", {
            # Named "object" so that the negative case is a missing file and imports nothing.
            "direct": [{"$path": values["object"]}],
            "arguments": {"into": one("album", values["container"]),
                          "skip check duplicates": True}}
    if command == "export":
        return "command.export", {
            "direct": [one("media item", values["object"])],
            "arguments": {"to": {"$path": values["folder"]},
                          "using originals": str(values["originals"]).lower() == "true"}}
    if command == "add":
        return "command.add", {"direct": [one("media item", values["object"])],
                               "arguments": {"to": one("album", values["container"])}}
    return jxa.library()[2].from_atlas_route(route, values)


class Photos:
    app_id = "com.apple.Photos"
    bundle = "/System/Applications/Photos.app"
    classes = ("album", "folder")
    write_oracle = "app_readback"
    suffix = ""  # set per run by the robot
    excluded = {
        "duplicate": "no scenario yet",
        **dict.fromkeys(("import", "export", "add"),
                        "off by default: imported media stay in the library for good"),
        **dict.fromkeys(("start slideshow", "stop slideshow", "next slide", "previous slide",
                         "pause slideshow", "resume slideshow"),
                        "needs media and takes over the screen"),
        **dict.fromkeys(("open", "spotlight"), "changes the user's windows"),
        "search": "would return the user's media",
        "count": "no route in the card format",
        "quit": "stops the user's app",
    }

    def __init__(self, media=None, base=None, images=IMAGES, assets=None):
        self.assets = Path(assets or os.environ.get("APPATLAS_PHOTOS_ASSETS") or ASSETS)
        self.with_media = (os.environ.get("APPATLAS_PHOTOS_MEDIA") == "1"
                           if media is None else media)
        self.root = None
        self.imports = 0
        self.base, self.images = test_folder(base), Path(images)
        self.tag = f"AtlasTest{uuid.uuid4().hex[:8]}"
        self.ids, self.fakes = set(), set()
        self.albums, self.folders = [], {}  # folder id -> parent id or None

    def guard(self, values):
        for key in ("object", "container"):
            if (key in values and values[key] not in self.ids | self.fakes
                    and not (key == "object" and self.root
                             and str(values[key]).startswith(f"{self.root}{os.sep}"))):
                raise RuntimeError(f"not a test object: {key}")
        for key in ("object", "folder"):
            if key in values and (key == "folder" or str(values[key]).startswith(str(self.base))):
                path = Path(values[key])
                if (self.root is None or ".." in path.parts
                        or not path.is_relative_to(self.root)):
                    raise RuntimeError(f"not a test path: {key}")

    def send(self, operation, params):
        return jxa.call(self.bundle, operation, params, timeout=SETUP_TIMEOUT)

    def chain(self, cls, ref):
        """A nested folder is only found below its parent."""
        self.guard({"object": ref})
        step = {"class": cls, "id": ref}
        parent = self.folders.get(ref)
        return [*self.chain("folder", parent), step] if parent else [step]

    def alive(self, cls, ref, below=None):
        """`exists` answers true for any album id, so ask the object for its own id."""
        path = self.chain(cls, ref)
        if below:
            path = [*self.chain("folder", below), {"class": cls, "id": ref}]
        return self.answers(path, ref)

    def answers(self, path, ref):
        reply = self.send("get", {"object": path, "property": "id"})
        return reply["ok"] and reply["value"] == ref

    def name(self, cls, ref):
        reply = self.send("get", {"object": self.chain(cls, ref), "property": "name"})
        return reply["value"] if reply["ok"] else None

    def register(self, cls, ref, parent=None):
        if not isinstance(ref, str) or not ref.endswith(SUFFIX[cls]):
            raise RuntimeError(f"Photos returned no id for a new {cls}")
        self.ids.add(ref)
        if cls == "album":
            self.albums.append(ref)
        else:
            self.folders[ref] = parent
        return ref

    def new(self, cls, label):
        reply = self.send("make", {"class": cls})
        if not reply["ok"]:
            raise RuntimeError(f"Photos make {cls}: {reply['error']}")
        ref = self.register(cls, reply["value"])
        # Photos ignores a name given to make, so it is set afterwards.
        reply = self.send("set", {"object": self.chain(cls, ref), "property": "name",
                                  "value": f"{self.tag}-{label}{self.suffix}"})
        if not reply["ok"]:
            raise RuntimeError(f"Photos name {cls}: {reply['error']}")
        return ref

    def directory(self):
        self.count += 1
        folder = self.root / str(self.count)
        folder.mkdir(parents=True)
        return folder

    def picture(self, number):
        """A verified copy of one synthetic picture under a name with this run's suffix."""
        listed = json.loads((self.images / "manifest.json").read_text(encoding="utf-8"))
        if self.imports >= MAX_IMPORTS:
            raise RuntimeError("import limit reached; nothing more is imported")
        entry = listed[number % len(listed)]
        source = self.images / entry["file"]
        data = source.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise RuntimeError(f"test picture differs from its manifest: {entry['file']}")
        copy = self.directory() / f"{self.tag}-{self.count}{self.suffix}{source.suffix}"
        copy.write_bytes(data)
        # Before: the unique name, in case the import answers without an id.
        record(self.assets, {"run": self.tag, "file": copy.name, "id": None})
        return copy, entry["sha256"], image_size(data)

    def import_picture(self, path, album):
        self.imports += 1
        operation = translate({"command": "import", "class": "media item"},
                              {"object": str(path), "container": album})
        reply = self.send(*operation)
        if not reply["ok"]:
            raise RuntimeError(f"Photos import: {reply['error']}")
        return self.media_item(reply["value"], path.name)

    def media_item(self, value, filename):
        """The one id an import returns."""
        if not (isinstance(value, list) and len(value) == 1 and str(value[0].get("id", ""))):
            raise RuntimeError("Photos returned no single media item")
        self.ids.add(value[0]["id"])
        record(self.assets, {"run": self.tag, "file": filename, "id": value[0]["id"]})
        return value[0]["id"]

    def media(self, prop, ref):
        reply = self.send("get", {"object": [{"class": "media item", "id": ref}],
                                  "property": prop})
        return reply["value"] if reply["ok"] else None

    def contains(self, album, ref):
        return self.answers([*self.chain("album", album), {"class": "media item", "id": ref}],
                            ref)

    def original_of(self, ref):
        """SHA-256 of the one file an export of the original writes."""
        folder = self.directory() / "original"
        folder.mkdir()
        operation = translate({"command": "export", "class": "media item"},
                              {"object": ref, "folder": str(folder), "originals": True})
        reply = self.send(*operation)
        files = exported(folder)
        if not reply["ok"] or len(files) != 1:
            return None
        return hashlib.sha256(files[0].read_bytes()).hexdigest()

    def setup(self):
        try:
            self.create()
        except BaseException:
            self.cleanup()  # the robot only cleans up after a setup that succeeded
            raise

    def create(self):
        self.count, self.pictures = 0, {}
        if self.with_media:
            self.root = self.base / f"run-{uuid.uuid4().hex[:8]}"
            self.root.mkdir(parents=True)
        # One set of read, write and target containers per name suffix.
        self.read, self.writable, self.homes = {}, {}, {}
        for self.suffix in NAMES:
            self.read[self.suffix] = {c: self.new(c, f"Lesen-{c}") for c in self.classes}
            self.writable[self.suffix] = {c: self.new(c, f"Entwurf-{c}") for c in self.classes}
            self.homes[self.suffix] = self.new("folder", "Ziel")
        self.suffix = ""
        self.control = {cls: self.new(cls, f"Kontrolle-{cls}") for cls in self.classes}
        if self.with_media:
            path = self.picture(0)[0]
            self.control_picture = self.import_picture(path, self.control["album"])

    def cleanup(self):
        """A nested folder cannot be deleted by script; it goes with its test parent. So only
        albums and top-level folders are deleted, then every single id is checked."""
        left = []
        nested = [ref for ref, parent in self.folders.items() if parent]
        top = [ref for ref, parent in self.folders.items() if not parent]
        for cls, refs in (("album", self.albums), ("folder", top)):
            for ref in refs:
                try:
                    if self.alive(cls, ref):
                        self.send("delete", {"object": self.chain(cls, ref)})
                    if self.alive(cls, ref):
                        left.append(f"{cls} {ref}")
                except (jxa.Blocked, jxa.Uncertain) as exc:
                    left.append(f"{cls} {ref}: {exc}")
        for ref in nested:
            # Neither below its parent nor moved up to the top level.
            if self.alive("folder", ref) or self.answers([{"class": "folder", "id": ref}], ref):
                left.append(f"folder {ref}")
        # Imported media stay in the library; only the copies on disk are removed.
        if self.root and self.root.exists():
            remove_test_folder(self.root, self.base)
        if left:
            raise RuntimeError(f"Photos test containers left behind ({self.tag}): {left}")

    def snapshot(self):
        state = [(self.name(cls, ref), self.alive(cls, ref)) for cls, ref in self.control.items()]
        if self.with_media:
            state += [self.media("filename", self.control_picture),
                      self.contains(self.control["album"], self.control_picture)]
        return tuple(state)

    def fresh(self, cls):
        return self.read[self.suffix][cls]

    def scratch(self, cls):
        return self.writable[self.suffix][cls]

    def missing(self, cls):
        ref = str(uuid.uuid4()).upper() + SUFFIX.get(cls, SUFFIX["folder"])
        if cls == "media item" and self.root:  # also stands for a file that is not there
            ref = str(self.root / "missing" / ref.partition("/")[0])
        self.fakes.add(ref)
        return ref

    def expected(self, cls, prop, ref):
        # `parent` comes back as a reference the driver cannot turn into an id.
        table = {"id": is_(ref), "name": is_(f"{self.tag}-Lesen-{cls}{self.suffix}")}
        return (table[prop], "fixture") if prop in table else None

    def change(self, cls, prop, ref, number):
        if prop != "name":
            return None
        value = f"{self.tag}-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"
        return value, lambda: self.name(cls, ref) == value

    def scenarios(self):
        obj = {"type": "app_object"}
        plans = []
        for cls in self.classes:
            def make(number, cls=cls):
                home = self.homes[self.suffix]

                def check(reply):
                    ref = self.register(cls, reply["value"], home)
                    return self.alive(cls, ref, below=None if cls == "folder" else home)

                return {"container": home}, check

            def delete(number, cls=cls):
                ref = self.new(cls, f"Weg-{cls}-{number}")
                return {"object": ref}, lambda _: not self.alive(cls, ref)

            def exists(number, cls=cls):
                return {"object": self.fresh(cls)}, lambda reply: reply["value"] is True

            plans += [
                (f"script.make.{cls}", {"command": "make", "class": cls},
                 {"container": obj}, make, "write", "app_readback"),
                (f"script.delete.{cls}", {"command": "delete", "class": cls},
                 {"object": obj}, delete, "destructive", "app_readback"),
                (f"script.exists.{cls}", {"command": "exists", "class": cls},
                 {"object": obj}, exists, "read", "fixture"),
            ]
        return plans + (self.media_scenarios() if self.with_media else [])

    def media_scenarios(self):
        obj = {"type": "app_object"}

        def imported():
            """Export and add reuse the pictures the import runs brought in."""
            if self.suffix not in self.pictures:
                raise RuntimeError("no picture: import was not verified under this name")
            return self.pictures[self.suffix]

        def import_(number):
            path, sha, size = self.picture(number)
            album = self.new("album", f"Import-{number}")
            suffix = self.suffix

            def check(reply):
                self.imports += 1
                ref = self.media_item(reply["value"], path.name)
                ok = (self.contains(album, ref) and nfc(self.media("filename", ref)) == nfc(path.name)
                      and self.original_of(ref) == sha
                      and hashlib.sha256(path.read_bytes()).hexdigest() == sha)
                if ok:
                    self.pictures[suffix] = (ref, sha, size)
                return ok

            return {"object": str(path), "container": album}, check

        def export(number):
            ref, sha, size = imported()
            folder = self.directory() / "export"  # must not exist yet
            originals = number % 2 == 0

            def check(_):
                files = exported(folder)
                if len(files) != 1:
                    return False
                data = files[0].read_bytes()
                if originals:
                    return hashlib.sha256(data).hexdigest() == sha and image_size(data) == size
                # Rendered files are JPEG: only header and pixel size are checkable here.
                return data[:2] == b"\xff\xd8" and image_size(data) == size

            return {"object": ref, "folder": str(folder), "originals": originals}, check

        def add(number):
            ref = imported()[0]
            album = self.new("album", f"Dazu-{number}")
            if self.contains(album, ref):
                raise RuntimeError("picture is already in the new album")
            return {"object": ref, "container": album}, lambda _: self.contains(album, ref)

        def route(command):
            return {"command": command, "class": "media item"}

        return [
            ("script.import.media-item", route("import"),
             {"object": {"type": "input_file", "kind": "file"}, "container": obj},
             import_, "write", "filesystem"),
            ("script.export.media-item", route("export"),
             {"object": obj, "folder": {"type": "output_file", "kind": "directory"},
              "originals": {"type": "boolean"}}, export, "write", "filesystem"),
            ("script.add.media-item", route("add"), {"object": obj, "container": obj},
             add, "write", "app_readback"),
        ]


PROVIDERS = (Photos,)
TRANSLATORS = {Photos.app_id: translate}
