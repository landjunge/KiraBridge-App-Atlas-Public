"""Reminders: only lists with a random name made here, and the reminders inside them.

Never lists lists or reminders. Objects are addressed by id. No "remind me date" is set by the
harness; due dates lie in 2099. Lists are made and removed only in the account that holds the
first test list.
"""

import time
import uuid
from datetime import datetime

from ..providers import is_, near
from .calendar import Container, date, stamp

DATES = ("due date", "allday due date", "completion date")
DUE = "2099-05-04T10:00:00Z"
ALLDAY = "2099-06-07T12:00:00Z"
DONE = "2099-05-05T10:00:00Z"


def midnight(text):
    """Local midnight of the day an all-day date falls on."""
    day = datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone()
    return datetime(day.year, day.month, day.day).astimezone().timestamp()


def ref_to(cls, ident):
    return [{"class": cls, "id": ident}]


def translate(route, values):
    """Route -> (operation, parameters): the container of a reminder is a list, of a list an
    account, and date texts become dates."""
    command, cls = route["command"], route["class"]
    if command == "make":
        properties = {"name": values["name"]}
        if cls == "reminder":
            properties["body"] = values["body"]
            if "due" in values:
                properties["due date"] = date(values["due"])
        outer = "list" if cls == "reminder" else "account"
        return command, {"class": cls, "at": ref_to(outer, values["container"]),
                         "properties": properties}
    params = {"object": ref_to(cls, values["object"])}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        value = values["value"]
        params["value"] = date(value) if route["property"] in DATES else value
    if command == "move":
        params["to"] = ref_to("list", values["container"])
    return command, params


class Reminders(Container):
    app_id = "com.apple.reminders"
    bundle = "/System/Applications/Reminders.app"
    classes = ("reminder", "list")
    write_oracle = "app_readback"
    excluded = {
        "show": "changes the user's windows", "open": "changes the user's windows",
        "close": "changes the user's windows", "quit": "stops the user's app",
        "print": "would print", "save": "no scenario with a checkable result",
        "duplicate": "Reminders refuses to copy (-1717)",
    }

    def setup(self):
        self.reset()
        self.lists, self.account = [], None
        self.readers, self.writers, self.titles = {}, {}, {}
        self.started = self.created = time.time()
        try:
            self.reader()
            self.writer()
            self.other = self.new_list()
            self.control = self.new_reminder(self.other, name="Suedlicht 47",
                                             body="Kontrolle-47")
            self.created = time.time()
        except BaseException:
            self.cleanup()
            raise

    def reader(self):
        """List and reminder for the read trials of the current name variant."""
        if self.suffix not in self.readers:
            home = self.new_list(color="#FF2968", emblem="symbol3")
            if not self.account:
                self.account = self.get("list", "container", home)
                self.own.add(self.account)
            title = f"Nordlicht 47{self.suffix}"
            reminder = self.new_reminder(
                home, name=title, body="Kuestenprobe-47", flagged=True,
                priority=5, **{"due date": date(DUE)})
            self.titles[reminder] = title
            self.readers[self.suffix] = {"list": home, "reminder": reminder}
            self.created = time.time()
        return self.readers[self.suffix]

    def writer(self):
        if self.suffix not in self.writers:
            ref = self.new_list()
            self.writers[self.suffix] = {"list": ref, "reminder": self.new_reminder(ref)}
        return self.writers[self.suffix]

    def new_list(self, **properties):
        name = self.new_name()
        ref = self.call("make", {"class": "list", "properties": {"name": name, **properties}})
        self.own.add(ref)
        self.lists.append(ref)
        self.titles[ref] = name
        return ref

    def new_reminder(self, container, **properties):
        ref = self.call("make", {"class": "reminder", "at": ref_to("list", container),
                                 "properties": {"name": f"Entwurf 47{self.suffix}",
                                                **properties}})
        self.own.add(ref)
        return ref

    def get(self, cls, prop, ref):
        return self.call("get", {"object": ref_to(cls, ref), "property": prop})

    def exists(self, cls, ref):
        return self.call("exists", {"object": ref_to(cls, ref)})

    def guard(self, values):
        allowed = self.own | {self.absent}
        for key in ("object", "container"):
            if key in values and values[key] not in allowed:
                raise RuntimeError(f"not a test object: {values[key]}")
        account = getattr(self, "account", None)
        if account and values.get("object") == account:
            raise RuntimeError("the account is no test object")

    def cleanup(self):
        # By id and by name: a list made or renamed during a trial is found either way.
        self.remove([ref_to("list", ref) for ref in self.lists]
                    + [[{"class": "list", "name": name}] for name in self.names])

    def snapshot(self):
        return tuple(self.get("reminder", p, self.control)
                     for p in ("name", "body", "completed", "flagged", "container"))

    def fresh(self, cls):
        return self.reader()[cls]

    def scratch(self, cls):
        return self.writer()[cls]

    def missing(self, cls):
        return self.absent

    def expected(self, cls, prop, ref):
        def between(value):
            """Set while the harness created the reminder."""
            try:
                return self.started - 2 <= stamp(value) <= self.created + 2
            except (AttributeError, ValueError):
                return False

        if cls == "reminder":
            table = {
                "name": (is_(self.titles.get(ref)), "fixture"),
                "body": (is_("Kuestenprobe-47"), "fixture"),
                "flagged": (is_(True), "fixture"), "priority": (is_(5), "fixture"),
                "completed": (is_(False), "fixture"),
                "due date": (near(stamp(DUE)), "fixture"),
                "id": (is_(ref), "app_readback"),
                "container": (is_(self.reader()["list"]), "app_readback"),
                "creation date": (between, "fixture"),
                "modification date": (between, "fixture"),
            }
        else:
            table = {
                "name": (is_(self.titles.get(ref)), "fixture"),
                "color": (is_("#FF2968"), "fixture"), "emblem": (is_("symbol3"), "fixture"),
                "id": (is_(ref), "app_readback"),
                "container": (is_(self.account), "app_readback"),
            }
        return table.get(prop)

    def change(self, cls, prop, ref, number):
        marker = f"Atlas-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"

        def holds_value(value):
            return value, lambda: self.get(cls, prop, ref) == value

        if prop == "name":
            if cls == "list":
                return holds_value(self.new_name())
            return holds_value(marker)
        if cls == "list":
            if prop == "color":
                return holds_value(f"#{(number * 37 + 17) % 256:02X}8040")
            if prop == "emblem":
                current = self.get(cls, prop, ref)
                return holds_value("symbol2" if current != "symbol2" else "symbol1")
            return None
        if prop == "body":
            return holds_value(marker)
        if prop in ("completed", "flagged"):
            return holds_value(not self.get(cls, prop, ref))
        if prop == "priority":
            return holds_value(1 if self.get(cls, prop, ref) != 1 else 9)
        return None

    def scenarios(self):
        obj, text = {"type": "app_object"}, {"type": "text"}

        def read_date(prop, given, wanted):
            def prepare(number):
                ref = self.new_reminder(self.writer()["list"], **{prop: date(given)})
                return {"object": ref}, lambda reply: near(wanted)(reply["value"])
            route = {"command": "get", "class": "reminder", "property": prop}
            return (f"get.reminder.{prop.replace(' ', '-')}", route, {"object": obj}, prepare,
                    "read", "fixture")

        def set_date(prop, value, wanted):
            def prepare(number):
                ref = self.new_reminder(self.writer()["list"])
                return ({"object": ref, "value": value},
                        lambda _: near(wanted)(self.get("reminder", prop, ref)))
            route = {"command": "set", "class": "reminder", "property": prop}
            return (f"set.reminder.{prop.replace(' ', '-')}", route,
                    {"object": obj, "value": text}, prepare, "write", "app_readback")

        def exists_reminder(number):
            return {"object": self.reader()["reminder"]}, lambda reply: reply["value"] is True

        def exists_list(number):
            return {"object": self.reader()["list"]}, lambda reply: reply["value"] is True

        def make_reminder(with_due):
            def prepare(number):
                name = f"Neu-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"
                target = self.writer()["list"]
                values = {"container": target, "name": name, "body": f"Text {name}"}
                if with_due:
                    values["due"] = DUE

                def check(reply):
                    ref = reply["value"]
                    self.own.add(ref)
                    return (self.get("reminder", "name", ref) == name
                            and self.get("reminder", "body", ref) == f"Text {name}"
                            and self.get("reminder", "container", ref) == target
                            and (not with_due
                                 or near(stamp(DUE))(self.get("reminder", "due date", ref))))
                return values, check
            params = {"container": obj, "name": text, "body": text}
            if with_due:
                params["due"] = text
            identifier = "script.make.reminder" + (".due" if with_due else "")
            return (identifier, {"command": "make", "class": "reminder"}, params, prepare,
                    "write", "app_readback")

        def make_list(number):
            name = self.new_name()

            def check(reply):
                ref = reply["value"]
                self.own.add(ref)
                self.lists.append(ref)
                return (self.get("list", "name", ref) == name
                        and self.get("list", "container", ref) == self.account)
            return {"container": self.account, "name": name}, check

        def move_reminder(number):
            ref = self.new_reminder(self.writer()["list"], name=f"Umzug-{number}{self.suffix}")
            target = self.reader()["list"]
            return ({"object": ref, "container": target},
                    lambda _: self.get("reminder", "container", ref) == target)

        def delete_reminder(number):
            ref = self.new_reminder(self.writer()["list"],
                                    name=f"Loeschen-{number}{self.suffix}")
            return {"object": ref}, lambda _: not self.exists("reminder", ref)

        def delete_list(number):
            ref = self.new_list()
            self.new_reminder(ref)
            return {"object": ref}, lambda _: not self.exists("list", ref)

        return [
            ("script.exists.reminder", {"command": "exists", "class": "reminder"},
             {"object": obj}, exists_reminder, "read", "fixture"),
            ("script.exists.list", {"command": "exists", "class": "list"}, {"object": obj},
             exists_list, "read", "fixture"),
            read_date("allday due date", ALLDAY, midnight(ALLDAY)),
            read_date("completion date", DONE, stamp(DONE)),
            set_date("due date", "2099-07-08T09:00:00Z", stamp("2099-07-08T09:00:00Z")),
            set_date("allday due date", ALLDAY, midnight(ALLDAY)),
            set_date("completion date", DONE, stamp(DONE)),
            make_reminder(False),
            make_reminder(True),
            ("script.make.list", {"command": "make", "class": "list"},
             {"container": obj, "name": text}, make_list, "write", "app_readback"),
            ("script.move.reminder", {"command": "move", "class": "reminder"},
             {"object": obj, "container": obj}, move_reminder, "write", "app_readback"),
            ("script.delete.reminder", {"command": "delete", "class": "reminder"},
             {"object": obj}, delete_reminder, "destructive", "app_readback"),
            ("script.delete.list", {"command": "delete", "class": "list"}, {"object": obj},
             delete_list, "destructive", "app_readback"),
        ]


PROVIDERS = (Reminders,)
TRANSLATORS = {Reminders.app_id: translate}
