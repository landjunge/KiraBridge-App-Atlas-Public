"""Mail, only on objects of this run: an invisible draft that is never sent or saved, and test
signatures. Messages, accounts and rules are not touched."""

import uuid

from .. import jxa
from ..providers import is_
from .image_events import Documents

# Mail cannot delete a mailbox by script (error -10000), so no mailbox is made per run. An
# empty test mailbox of this name is read if it exists.
MAILBOX = "atlas-probe-7311"


def ref(cls, value):
    key = "id" if cls == "outgoing message" else "name"
    return [{"class": cls, key: int(value) if key == "id" else value}]


def translate(route, values):
    command, cls = route["command"], route["class"]
    if command == "make":
        if cls != "to recipient":
            raise jxa.Blocked("only recipients of a draft are made through a card")
        return command, {"class": cls, "at": ref("outgoing message", values["container"]),
                         "properties": {"address": values["address"]}}
    params = {"object": ref(cls, values["object"])}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        params["value"] = values["value"]
    if command not in ("get", "set", "exists", "delete"):
        raise jxa.Blocked(f"{command} is not translated")
    return command, params


class Mail(Documents):
    app_id = "com.apple.mail"
    bundle = "/System/Applications/Mail.app"
    process = "Mail"
    extension = "txt"
    classes = ()  # only the scenarios below: no existing mail or account is read
    excluded = {
        **{name: "would send or answer mail" for name in ("send", "reply", "forward",
                                                         "redirect", "bounce", "mailto",
                                                         "geturl")},
        **{name: "acts on real mail or accounts" for name in (
            "check-for-new-mail", "synchronize", "perform-mail-action-with-messages",
            "import-mail-mailbox", "duplicate", "move", "count", "open", "close", "save")},
        **{name: "reads addresses only from given text; no scenario yet"
           for name in ("extract-name-from", "extract-address-from")},
        "quit": "stops the user's app", "print": "would print",
    }

    def make(self, cls, properties):
        reply = jxa.call(self.bundle, "make", {"class": cls, "properties": properties})
        if not reply["ok"]:
            raise RuntimeError(f"could not make a test {cls}: {reply['error']}")
        return reply["value"]

    def read(self, chain, prop):
        reply = jxa.call(self.bundle, "get", {"object": chain, "property": prop})
        return reply["value"] if reply["ok"] else None

    def exists(self, chain):
        return jxa.call(self.bundle, "exists", {"object": chain})["value"] is True

    def setup(self):
        self.tag = f"AppAtlas-{uuid.uuid4().hex[:8]}"
        self.signatures, self.count = [], 0
        self.control = self.signature("Kontrolle")

    def signature(self, label):
        name = f"{self.tag}-{label}"
        self.make("signature", {"name": name, "content": f"Nordlicht {label}"})
        self.signatures.append(name)
        self.own.add(name)
        return name

    def draft(self):
        self.count += 1
        subject = f"{self.tag}-Entwurf-{self.count}"
        ident = str(self.make("outgoing message", {"subject": subject, "visible": False}))
        self.own.add(ident)
        return ident, subject

    def missing(self, cls):
        value = "987654321" if cls in ("outgoing message", "folder") else f"{self.tag}-fehlt"
        self.own.add(value)
        return value

    def scenarios(self):
        obj = {"object": {"type": "app_object"}}
        written = {**obj, "value": {"type": "text"}}
        found = []

        def add(identifier, command, cls, params, prepare, effect, oracle, prop=None):
            route = {"command": command, "class": cls, **({"property": prop} if prop else {})}
            found.append((identifier, route, params, prepare, effect, oracle))

        def is_true(reply):
            return reply["value"] is True

        def has(expected):
            return lambda reply: expected(reply["value"])

        add("script.exists.outgoing_message", "exists", "outgoing message", obj,
            lambda n: ({"object": self.draft()[0]}, is_true), "read", "fixture")

        def get_subject(number):
            ident, subject = self.draft()
            return {"object": ident}, has(is_(subject))

        add("get.outgoing_message.subject", "get", "outgoing message", obj, get_subject,
            "read", "fixture", "subject")

        def get_visible(number):
            return {"object": self.draft()[0]}, has(is_(False))

        add("get.outgoing_message.visible", "get", "outgoing message", obj, get_visible,
            "read", "fixture", "visible")

        def set_subject(number):
            ident, _ = self.draft()
            value = f"{self.tag}-Betreff-{number}"
            chain = ref("outgoing message", ident)
            return ({"object": ident, "value": value},
                    lambda reply: self.read(chain, "subject") == value)

        add("set.outgoing_message.subject", "set", "outgoing message", written, set_subject,
            "write", "app_readback", "subject")

        def recipient(number):
            ident, _ = self.draft()
            address = f"atlas{number}@example.invalid"
            chain = [*ref("outgoing message", ident), {"class": "to recipient", "index": 0}]
            return ({"container": ident, "address": address},
                    lambda reply: self.read(chain, "address") == address)

        add("make.to_recipient", "make", "to recipient",
            {"container": {"type": "app_object"}, "address": {"type": "text"}}, recipient,
            "write", "app_readback")

        add("script.exists.signature", "exists", "signature", obj,
            lambda n: ({"object": self.signature(f"S{n}")}, is_true), "read", "fixture")

        def get_content(number):
            name = self.signature(f"G{number}")
            # Mail answers with a trailing space.
            return ({"object": name},
                    has(lambda v: str(v).rstrip() == f"Nordlicht G{number}"))

        add("get.signature.content", "get", "signature", obj, get_content, "read", "fixture",
            "content")

        def set_content(number):
            name = self.signature(f"W{number}")
            value = f"Suedlicht {number}"
            return ({"object": name, "value": value}, lambda reply: str(
                self.read(ref("signature", name), "content")).rstrip() == value)

        add("set.signature.content", "set", "signature", written, set_content, "write",
            "app_readback", "content")

        def delete(number):
            name = self.signature(f"D{number}")
            return {"object": name}, lambda reply: not self.exists(ref("signature", name))

        add("delete.signature", "delete", "signature", obj, delete, "destructive",
            "app_readback")

        if self.exists(ref("mailbox", MAILBOX)):
            self.own.add(MAILBOX)
            add("script.exists.mailbox", "exists", "mailbox", obj,
                lambda n: ({"object": MAILBOX}, is_true), "read", "fixture")
            for prop, slug, expected in (("name", "name", MAILBOX),
                                         ("unread count", "unread_count", 0)):
                add(f"get.mailbox.{slug}", "get", "mailbox", obj,
                    lambda n, e=expected: ({"object": MAILBOX}, has(is_(e))), "read", "fixture",
                    prop)
        return found

    def snapshot(self):
        """The control signature must keep its text whatever else happens."""
        return self.read(ref("signature", self.control), "content")

    def cleanup(self):
        for name in self.signatures:
            chain = ref("signature", name)
            if self.exists(chain):
                jxa.call(self.bundle, "delete", {"object": chain})
        left = [name for name in self.signatures if self.exists(ref("signature", name))]
        if self.started:  # drafts exist only in the running app
            import subprocess

            subprocess.run(["/usr/bin/osascript", "-e",
                            f'tell application id "{self.app_id}" to quit'],
                           check=True, capture_output=True, timeout=30)
        if left:
            raise RuntimeError(f"test signatures left: {left}")


PROVIDERS = (Mail,)
TRANSLATORS = {Mail.app_id: translate}
