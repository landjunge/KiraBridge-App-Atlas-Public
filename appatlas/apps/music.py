"""Music: only playlists and equalizer presets made here.

Never lists, reads or plays library content and adds no track: an added file would join the
user's library and sync. Every playlist lives in a folder playlist made here, so removing the
folders also removes copies a failed trial may have left. Objects are addressed by id; a name
is only used to find what a failed ``make`` may have left.
"""

import random
import uuid

from .. import jxa
from ..providers import is_
from .calendar import Container

PLAYLISTS = ("user playlist", "folder playlist")
BANDS = tuple(f"band {number}" for number in range(1, 11))
REALS = (*BANDS, "preamp")


def ref_to(cls, ident):
    # The application answers "playlists" and "userPlaylists", but has no "folderPlaylists".
    step = "playlist" if cls == "folder playlist" else cls
    return [{"class": step, "id": int(ident)}]


def translate(route, values):
    """Route -> (operation, parameters): playlists and presets are addressed by their id."""
    command, cls = route["command"], route["class"]
    if command == "make":
        if cls not in PLAYLISTS:
            raise jxa.Blocked("only playlists are made through a card")
        return command, {"class": cls, "at": ref_to("folder playlist", values["container"]),
                         "properties": {"name": values["name"]}}
    params = {"object": ref_to(cls, values["object"])}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        value = values["value"]
        params["value"] = float(value) if route["property"] in REALS else value
    if command == "move":
        params["to"] = ref_to("folder playlist", values["container"])
    return command, params


def equals(expected):
    """Numbers come back as integers or reals alike."""
    return lambda value: (isinstance(value, (int, float)) and not isinstance(value, bool)
                          and abs(value - expected) < 0.05)


class Playlists(Container):
    """Shared by the apps with this playlist model."""

    classes = PLAYLISTS
    write_oracle = "app_readback"
    excluded = {
        **dict.fromkeys(("play", "playpause", "pause", "resume", "stop", "next track",
                         "previous track", "back track", "fast forward", "rewind"),
                        "controls playback the user would hear"),
        **dict.fromkeys(("add", "convert"), "changes the library and syncs"),
        "download": "downloads from the store", "search": "reads the user's library",
        "refresh": "reloads from the source file of a library track",
        "open location": "opens a stream",
        **dict.fromkeys(("reveal", "select", "open", "close"), "changes the user's windows"),
        "quit": "stops the user's app", "run": "starts the app", "print": "would print",
        "save": "no scenario with a checkable result", "export": "no scenario yet",
    }

    def reset(self):
        super().reset()
        self.absent = random.randint(10**8, 2 * 10**8)  # an id no object has
        self.folders, self.items, self.unanswered = [], [], {}
        self.readers, self.writers, self.titles, self.parents = {}, {}, {}, {}

    def setup(self):
        self.reset()
        try:
            self.reader()
            self.writer()
            self.other = self.new("folder playlist")
            self.control = self.new("user playlist", self.other, description="Kontrolle-47")
        except BaseException:
            self.cleanup()
            raise

    def new(self, cls, folder=None, **properties):
        name = self.new_name()
        params = {"class": cls, "properties": {"name": name, **properties}}
        if folder is not None:
            params["at"] = ref_to("folder playlist", folder)
        self.unanswered[name] = cls
        ref = self.call("make", params)
        del self.unanswered[name]
        self.keep(cls, ref)
        self.titles[ref], self.parents[ref] = name, folder
        return ref

    def keep(self, cls, ref):
        """Accept an object the app says it made for us."""
        self.own.add(ref)
        (self.folders if cls == "folder playlist" else self.items).append((cls, ref))

    def check(self, operation, params):
        # A new object without a place (top folder, preset) needs one of our names.
        if operation == "make" and "at" not in params:
            if params["properties"].get("name") not in self.own:
                raise RuntimeError("a new object needs a test name")
            return
        super().check(operation, params)

    def reader(self):
        """Objects for the read trials of the current name variant."""
        if self.suffix not in self.readers:
            self.readers[self.suffix] = self.objects("Atlas Beschreibung")
        return self.readers[self.suffix]

    def writer(self):
        if self.suffix not in self.writers:
            self.writers[self.suffix] = self.objects("Entwurf")
        return self.writers[self.suffix]

    def objects(self, description):
        folder = self.new("folder playlist", description=description)
        return {"folder playlist": folder,
                "user playlist": self.new("user playlist", folder, description=description)}

    def get(self, cls, prop, ref):
        return self.call("get", {"object": ref_to(cls, ref), "property": prop})

    def exists(self, cls, ref):
        return self.call("exists", {"object": ref_to(cls, ref)})

    def guard(self, values):
        allowed = self.own | {self.absent}
        for key in ("object", "container"):
            if key in values and values[key] not in allowed:
                raise RuntimeError(f"not a test object: {values[key]}")

    def cleanup(self):
        # Folders take their content with them; then whatever is left, by id. A "make" that
        # never answered is looked up by its name.
        lost = [[{"class": "playlist" if cls in PLAYLISTS else cls, "name": name}]
                for name, cls in self.unanswered.items()]
        self.remove(lost + [ref_to(cls, ref) for cls, ref in self.folders]
                    + [ref_to(cls, ref) for cls, ref in self.items])

    def snapshot(self):
        return tuple(self.get("user playlist", p, self.control)
                     for p in ("name", "description", "parent"))

    def fresh(self, cls):
        return self.reader()[cls]

    def scratch(self, cls):
        return self.writer()[cls]

    def missing(self, cls):
        return self.absent

    def expected(self, cls, prop, ref):
        table = {
            "name": (is_(self.titles.get(ref)), "fixture"),
            "description": (is_("Atlas Beschreibung"), "fixture"),
            "id": (is_(ref), "app_readback"),
            # Fixed by how the object was made: new, empty and private.
            "duration": (is_(0), "fixture"), "size": (is_(0), "fixture"),
            "favorited": (is_(False), "fixture"), "disliked": (is_(False), "fixture"),
        }
        if cls == "user playlist":
            table |= {"smart": (is_(False), "fixture"), "genius": (is_(False), "fixture"),
                      "shared": (is_(False), "fixture"),
                      "parent": (is_(self.parents.get(ref)), "app_readback")}
        return table.get(prop)

    def change(self, cls, prop, ref, number):
        # Never "shared" (publishes the playlist) or "favorited"/"disliked" (recommendations).
        marker = f"Atlas-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"
        if prop == "name":
            marker = self.new_name()
        elif prop != "description":
            return None
        return marker, lambda: self.get(cls, prop, ref) == marker

    def scenarios(self):
        obj, text = {"type": "app_object"}, {"type": "text"}

        def exists(cls):
            def prepare(number):
                return {"object": self.reader()[cls]}, lambda reply: reply["value"] is True
            return (f"script.exists.{cls.replace(' ', '-')}", {"command": "exists", "class": cls},
                    {"object": obj}, prepare, "read", "fixture")

        def make(cls):
            def prepare(number):
                folder, name = self.writer()["folder playlist"], self.new_name()

                def check(reply):
                    ref = reply["value"]
                    self.keep(cls, ref)
                    return (self.get(cls, "name", ref) == name
                            and (cls != "user playlist"
                                 or self.get(cls, "parent", ref) == folder))
                return {"container": folder, "name": name}, check
            return (f"script.make.{cls.replace(' ', '-')}", {"command": "make", "class": cls},
                    {"container": obj, "name": text}, prepare, "write", "app_readback")

        def move(number):
            writer = self.writer()
            ref = self.new("user playlist", writer["folder playlist"])
            target = self.reader()["folder playlist"]
            return ({"object": ref, "container": target},
                    lambda _: self.get("user playlist", "parent", ref) == target)

        def duplicate(number):
            ref = self.new("user playlist", self.writer()["folder playlist"])

            def check(reply):
                copy = reply["value"]
                if copy == ref or not isinstance(copy, int):
                    return False
                self.keep("user playlist", copy)
                return self.get("user playlist", "name", copy).startswith(self.titles[ref])
            return {"object": ref}, check

        def delete(cls):
            def prepare(number):
                folder = self.writer()["folder playlist"]
                ref = self.new(cls, folder)
                return {"object": ref}, lambda _: not self.exists(cls, ref)
            return (f"script.delete.{cls.replace(' ', '-')}", {"command": "delete", "class": cls},
                    {"object": obj}, prepare, "destructive", "app_readback")

        return [
            exists("user playlist"), exists("folder playlist"),
            make("user playlist"), make("folder playlist"),
            ("script.move.user-playlist", {"command": "move", "class": "user playlist"},
             {"object": obj, "container": obj}, move, "write", "app_readback"),
            ("script.duplicate.user-playlist",
             {"command": "duplicate", "class": "user playlist"}, {"object": obj}, duplicate,
             "write", "app_readback"),
            delete("user playlist"), delete("folder playlist"),
        ]


class Music(Playlists):
    """Playlists, and equalizer presets made here (a local setting, no preset gets selected)."""

    app_id = "com.apple.Music"
    bundle = "/System/Applications/Music.app"
    classes = (*PLAYLISTS, "EQ preset")

    def objects(self, description):
        preset = self.new("EQ preset", preamp=-2.0,
                          **{band: float(index - 4) for index, band in enumerate(BANDS)})
        return {**super().objects(description), "EQ preset": preset}

    def expected(self, cls, prop, ref):
        if cls != "EQ preset":
            return super().expected(cls, prop, ref)
        table = {"name": (is_(self.titles.get(ref)), "fixture"),
                 "id": (is_(ref), "app_readback"), "modifiable": (is_(True), "fixture"),
                 "preamp": (equals(-2), "fixture")}
        table |= {band: (equals(index - 4), "fixture") for index, band in enumerate(BANDS)}
        return table.get(prop)

    def change(self, cls, prop, ref, number):
        # "update tracks" could touch library tracks.
        if cls == "EQ preset" and prop != "name":
            return None
        return super().change(cls, prop, ref, number)

    def scenarios(self):
        obj = {"type": "app_object"}

        def set_real(prop):
            def prepare(number):
                ref, value = self.writer()["EQ preset"], number % 11 - 5
                if equals(value)(self.get("EQ preset", prop, ref)):
                    value += 6
                return ({"object": ref, "value": value},
                        lambda _: equals(value)(self.get("EQ preset", prop, ref)))
            return (f"set.eq-preset.{prop.replace(' ', '-')}",
                    {"command": "set", "class": "EQ preset", "property": prop},
                    {"object": obj, "value": {"type": "integer"}}, prepare, "write",
                    "app_readback")

        def exists(number):
            return ({"object": self.reader()["EQ preset"]},
                    lambda reply: reply["value"] is True)

        def delete(number):
            ref = self.new("EQ preset")
            return {"object": ref}, lambda _: not self.exists("EQ preset", ref)

        return [
            *super().scenarios(), *(set_real(prop) for prop in REALS),
            ("script.exists.eq-preset", {"command": "exists", "class": "EQ preset"},
             {"object": obj}, exists, "read", "fixture"),
            ("script.delete.eq-preset", {"command": "delete", "class": "EQ preset"},
             {"object": obj}, delete, "destructive", "app_readback"),
        ]


PROVIDERS = (Music,)
TRANSLATORS = {Music.app_id: translate}
