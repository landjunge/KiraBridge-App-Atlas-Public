"""TextEdit: plain text files made here, addressed by their unique file name.

Needs KiraBridge App Adapters 0.4.0, which reads TextEdit's dictionary. A change of text is
judged by the file after a save the harness asks for.
"""

from .. import jxa
from ..providers import is_
from .image_events import Documents, by_name


def translate(route, values):
    return by_name("document", route, values)


class TextEdit(Documents):
    app_id = "com.apple.TextEdit"
    bundle = "/System/Applications/TextEdit.app"
    process = "TextEdit"
    extension = "txt"
    cls = "document"
    classes = ("document",)
    close_arguments = {"arguments": {"saving": "no"}}
    excluded = {
        "quit": "stops the user's app", "print": "would print",
        **{name: "the card standard has no such command" for name in ("open", "close", "save")},
        **{name: "no scenario on the harness's own documents yet"
           for name in ("count", "delete", "duplicate", "make", "move")},
    }

    def write(self, path, number):
        path.write_text(f"Nordlicht {number}\nKuestenprobe", encoding="utf-8")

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
        def text(number):
            name = self.fresh("document")
            wanted = f"Suedlicht {number}\nGeaendert"
            return {"object": name, "value": wanted}, lambda reply: self.saved(name) == wanted

        route = {"command": "set", "class": "document", "property": "text"}
        params = {"object": {"type": "app_object"}, "value": {"type": "text"}}
        return [*super().scenarios(),
                ("set.document.text", route, params, text, "write", "filesystem")]

    def saved(self, name):
        """What the file holds once the app has saved the document."""
        reply = jxa.call(self.bundle, "command.save",
                         {"direct": {"$object": [{"class": "document", "name": name}]}})
        if not reply["ok"]:
            raise RuntimeError(f"could not save: {reply['error']}")
        return (self.folder / name).read_text(encoding="utf-8")

    def snapshot(self):
        """Only the control file: a write is meant to change the document under test."""
        return self.control.read_bytes(), self.control.stat().st_mtime_ns


PROVIDERS = (TextEdit,)
TRANSLATORS = {TextEdit.app_id: translate}
