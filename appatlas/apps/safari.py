"""Safari, only on local test pages of this run, each in a window of its own."""

import time
from pathlib import Path

from .. import discover, jxa
from ..providers import is_
from .image_events import Documents, by_name

UNTITLED = "Ohne Titel"  # a new window is called "<profile> — Ohne Titel"


def translate(route, values):
    return by_name("document", route, values)


class Safari(Documents):
    app_id = "com.apple.Safari"
    bundle = "/Applications/Safari.app"
    process = "Safari"
    extension = "html"
    close_arguments = {}
    cls = "document"
    classes = ()  # only the scenarios below: nothing is read from a page the run did not make
    excluded = {
        "do-javascript": "needs a developer setting that stays unchanged",
        "add-reading-list-item": "cannot be removed again by script",
        "email-contents": "would create a mail with page contents",
        "search-the-web": "contacts the search provider",
        "show-bookmarks": "shows personal bookmarks", "open": "no verifiable scenario",
        "close": "the card standard has no such command", "quit": "stops the user's app",
        "print": "would print", "save": "no scenario yet",
        **{name: "no scenario on the harness's own pages yet"
           for name in ("count", "delete", "duplicate", "make", "move")},
    }

    def __init__(self, base=None):
        super().__init__(base)
        self.pages, self.prefix = {}, ""  # window name -> (file, body)

    def html(self, title, body):
        return f"<meta charset=utf-8><title>{title}</title><body>{body}</body>"

    def write(self, path, number):
        path.write_text(self.html("atlas-kontrolle", f"Kontrolle {number}"), encoding="utf-8")

    def page(self, title, body, name=None):
        path = self.folder / (name or f"{title}.html")
        path.write_text(self.html(title, body), encoding="utf-8")
        return path

    def fresh(self, cls):
        self.close()
        self.count += 1
        title = self.new_name().removesuffix(".html")
        body = f"Nordlicht {self.count}"
        path = self.page(title, body)
        made = jxa.call(self.bundle, "make",
                        {"class": "document", "properties": {"URL": path.as_uri()}})
        if not made["ok"]:
            raise RuntimeError(f"could not open the test page: {made['error']}")
        reference = str(made["value"].get("reference", ""))
        if UNTITLED in reference:
            self.prefix = reference.split('byName("')[-1].split(UNTITLED)[0]
        name = self.prefix + title
        self.own.add(name)
        self.pages[name] = (path, body)
        self.opened.append(name)
        self.wait(lambda: self.read(name, "text") == body)
        return name

    def read(self, name, prop):
        reply = jxa.call(self.bundle, "get",
                         {"object": [{"class": "document", "name": name}], "property": prop})
        return reply["value"] if reply["ok"] else None

    def wait(self, holds):
        for _ in range(40):
            if holds():
                return True
            time.sleep(0.25)
        raise RuntimeError("the test page did not load")

    def missing(self, cls):
        name = f"{self.prefix}atlas-missing-{self.count}"
        self.own.add(name)
        return name

    def expected(self, prop, name):
        path, body = self.pages[name]
        return {"name": (is_(name), "fixture"), "URL": (is_(path.as_uri()), "filesystem"),
                "text": (is_(body), "filesystem"),
                "source": (is_(path.read_text(encoding="utf-8")), "filesystem"),
                "modified": (is_(False), "fixture")}[prop]

    def scenarios(self):
        def exists(number):
            return {"object": self.fresh("document")}, lambda reply: reply["value"] is True

        obj = {"object": {"type": "app_object"}}
        found = [("script.exists.document", {"command": "exists", "class": "document"}, obj,
                  exists, "read", "fixture")]
        for prop in ("name", "URL", "text", "source", "modified"):
            def get(number, prop=prop):
                name = self.fresh("document")
                match, _ = self.expected(prop, name)
                return {"object": name}, lambda reply: match(reply["value"])

            oracle = "fixture" if prop in ("name", "modified") else "filesystem"
            found.append((discover.slug("get", "document", prop),
                          {"command": "get", "class": "document", "property": prop}, obj,
                          get, "read", oracle))

        def set_url(number):
            name = self.fresh("document")
            title = name.removeprefix(self.prefix)
            body = f"Suedlicht {number}"
            other = self.page(title, body, f"ziel-{number}.html")  # same title, same window name

            def check(reply):
                return self.wait(lambda: self.read(name, "text") == body)

            return {"object": name, "value": other.as_uri()}, check

        found.append(("set.document.url", {"command": "set", "class": "document",
                                           "property": "URL"},
                      {**obj, "value": {"type": "text"}}, set_url, "write", "app_readback"))
        return found

    def snapshot(self):
        return Path(self.control).read_bytes(), Path(self.control).stat().st_mtime_ns


PROVIDERS = (Safari,)
TRANSLATORS = {Safari.app_id: translate}
