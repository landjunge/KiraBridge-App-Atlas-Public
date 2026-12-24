"""Calendar: only calendars with a random name made here, and the events inside them.

Never lists calendars or events. Events get no alarm, attendee or invitation and lie in 2099.
Calendars are addressed by name (``calendarIdentifier`` cannot be read), events by calendar
and uid, so the card's routes need the translator below.

Calendar answers unevenly, so preparing and checking calls get the longer setup limit; the call
under test keeps the usual one. Every name variant has its own calendars and events.
"""

import time
import uuid
from datetime import datetime

from .. import jxa
from ..providers import SETUP_TIMEOUT, is_, near

PREFIX = "AppAtlas-Test-"
DATES = ("start date", "end date")
START, END = "2099-05-04T10:00:00Z", "2099-05-04T11:00:00Z"


def date(text):
    return {"$date": text}


def stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def calendar_ref(name):
    return [{"class": "calendar", "name": name}]


def translate(route, values):
    """Route -> (operation, parameters): an event needs its calendar's name and its uid."""
    command, cls = route["command"], route["class"]
    if command == "make":
        if cls != "event":
            raise jxa.Blocked("only events are made through a card")
        properties = {"summary": values["summary"], "start date": date(values["start"]),
                      "end date": date(values["end"])}
        return command, {"class": cls, "at": calendar_ref(values["container"]),
                         "properties": properties}
    if cls == "calendar":
        chain = calendar_ref(values["object"])
    else:
        chain = [*calendar_ref(values["calendar"]), {"class": "event", "id": values["object"]}]
    params = {"object": chain}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        value = values["value"]
        params["value"] = date(value) if route["property"] in DATES else value
    return command, params


class Container:
    """Guarded access shared with the Reminders provider: every object named in a call must
    have been made here (or be the name reserved for the negative case)."""

    suffix = ""  # set per run by the robot

    def reset(self):
        self.own, self.names = set(), []
        self.absent = f"{PREFIX}fehlt-{uuid.uuid4().hex[:8]}"

    def new_name(self):
        name = f"{PREFIX}{uuid.uuid4().hex[:8]}{self.suffix}"
        self.own.add(name)
        self.names.append(name)
        return name

    def check(self, operation, params):
        allowed = self.own | {self.absent}
        chains = [params[key] for key in ("object", "at", "to") if key in params]
        if any(not chain for chain in chains):
            raise RuntimeError("the application itself is no test object")
        for step in (step for chain in chains for step in chain):
            ref = step.get("id", step.get("name"))
            if ref not in allowed:
                raise RuntimeError(f"not a test object: {step}")
        if operation == "make" and "at" not in params:
            if params["properties"].get("name") not in self.own:
                raise RuntimeError("a new container needs a test name")

    def call(self, operation, params):
        self.check(operation, params)
        # Preparing and checking may be slow; only the route under test has the usual limit.
        reply = jxa.call(self.bundle, operation, params, timeout=SETUP_TIMEOUT)
        if not reply["ok"]:
            raise RuntimeError(f"{self.app_id} {operation}: {reply['error']}")
        return reply["value"]

    def remove(self, chains):
        """Delete own containers and confirm each one is gone."""
        left = []
        for chain in chains:
            try:
                if self.call("exists", {"object": chain}):
                    self.call("delete", {"object": chain})
                if self.call("exists", {"object": chain}):
                    left.append(chain[0])
            except (RuntimeError, jxa.Blocked, jxa.Uncertain) as exc:
                left.append(f"{chain[0]}: {exc}")
        if left:
            raise RuntimeError(f"{self.app_id} test containers left behind: {left}")


class Calendar(Container):
    app_id = "com.apple.iCal"
    bundle = "/System/Applications/Calendar.app"
    classes = ("event", "calendar")
    write_oracle = "app_readback"
    excluded = {
        "create calendar": "obsolete; creates a calendar outside the test set",
        "reload calendars": "reloads the user's accounts",
        "GetURL": "subscribes to a remote calendar",
        "switch view": "changes the user's windows",
        "view calendar": "changes the user's windows",
        "show": "changes the user's windows", "open": "changes the user's windows",
        "close": "changes the user's windows", "quit": "stops the user's app",
        "print": "would print", "save": "no scenario with a checkable result",
        "duplicate": "Calendar refuses to copy events (-1717)",
        "move": "moving an event between calendars failed and lost the test event (-10025)",
    }

    def setup(self):
        self.reset()
        self.readers, self.writers, self.titles = {}, {}, {}
        self.started = self.created = time.time()
        try:
            self.reader()
            self.writer()
            self.other = self.new_calendar()
            self.control = self.new_event(self.other, summary="Suedlicht 47",
                                          description="Kontrolle-47")
            self.created = time.time()
        except BaseException:
            self.cleanup()
            raise

    def reader(self):
        """Calendar and event for the read trials of the current name variant."""
        if self.suffix not in self.readers:
            home = self.new_calendar(description="Atlas Beschreibung")
            title = f"Nordlicht 47{self.suffix}"
            event = self.new_event(
                home, summary=title, description="Kuestenprobe-47",
                location="Raum 47", url="https://example.invalid/atlas",
                recurrence="FREQ=WEEKLY;INTERVAL=1;COUNT=3", **{"allday event": False})
            self.titles[event["object"]] = title
            self.readers[self.suffix] = {"calendar": home, "event": event}
            self.created = time.time()
        return self.readers[self.suffix]

    def writer(self):
        """One calendar and event per name variant for all writes: every call syncs."""
        if self.suffix not in self.writers:
            calendar = self.new_calendar()
            self.writers[self.suffix] = {"calendar": calendar,
                                         "event": self.new_event(calendar)}
        return self.writers[self.suffix]

    def new_calendar(self, **properties):
        name = self.new_name()
        self.call("make", {"class": "calendar", "properties": {"name": name, **properties}})
        return name

    def new_event(self, calendar, **properties):
        properties = {"summary": f"Entwurf 47{self.suffix}", "start date": date(START),
                      "end date": date(END), **properties}
        ref = self.call("make", {"class": "event", "at": calendar_ref(calendar),
                                 "properties": properties})
        self.own.add(ref)
        return {"object": ref, "calendar": calendar}

    def chain(self, cls, ref):
        if cls == "calendar":
            return calendar_ref(ref)
        return [*calendar_ref(ref["calendar"]), {"class": "event", "id": ref["object"]}]

    def get(self, cls, prop, ref):
        return self.call("get", {"object": self.chain(cls, ref), "property": prop})

    def exists(self, cls, ref):
        return self.call("exists", {"object": self.chain(cls, ref)})

    def guard(self, values):
        allowed = self.own | {self.absent}
        for key in ("object", "container", "calendar"):
            if key in values and values[key] not in allowed:
                raise RuntimeError(f"not a test object: {values[key]}")

    def cleanup(self):
        # Every name ever planned, so that renamed calendars are found too.
        self.remove([calendar_ref(name) for name in self.names])

    def snapshot(self):
        return (self.exists("calendar", self.other),
                *(self.get("event", p, self.control)
                  for p in ("summary", "description", "start date", "end date")))

    def fresh(self, cls):
        return self.reader()[cls]

    def scratch(self, cls):
        return self.writer()[cls]

    def missing(self, cls):
        return self.absent

    def expected(self, cls, prop, ref):
        def between(value):
            """Set while the harness created the event."""
            try:
                return self.started - 2 <= stamp(value) <= self.created + 2
            except (AttributeError, ValueError):
                return False

        if cls == "calendar":
            table = {"name": (is_(ref), "fixture"), "writable": (is_(True), "fixture"),
                     "description": (is_("Atlas Beschreibung"), "fixture")}
        else:
            table = {
                "summary": (is_(self.titles.get(ref["object"])), "fixture"),
                "description": (is_("Kuestenprobe-47"), "fixture"),
                "location": (is_("Raum 47"), "fixture"),
                "url": (is_("https://example.invalid/atlas"), "fixture"),
                "recurrence": (is_("FREQ=WEEKLY;INTERVAL=1;COUNT=3"), "fixture"),
                "allday event": (is_(False), "fixture"),
                "start date": (near(stamp(START)), "fixture"),
                "end date": (near(stamp(END)), "fixture"),
                "stamp date": (between, "fixture"),
                "uid": (is_(ref["object"]), "app_readback"),
            }
        return table.get(prop)

    def change(self, cls, prop, ref, number):
        marker = f"Atlas-{number}-{uuid.uuid4().hex[:4]}"
        if prop in ("summary", "description", "location"):
            marker += self.suffix
        if cls == "calendar":
            if prop == "name":
                value = self.new_name()

                def renamed():
                    return self.exists(cls, value) and not self.exists(cls, ref)

                def holds():
                    done = renamed()
                    if done:
                        writer = self.writer()
                        writer["calendar"] = writer["event"]["calendar"] = value
                    return done
                return value, holds
            if prop == "description":
                return marker, lambda: self.get(cls, prop, ref) == marker
            return None
        if prop in ("summary", "description", "location"):
            value = marker
        elif prop == "url":
            value = f"https://example.invalid/{marker}"
        elif prop == "recurrence":
            value = f"FREQ=DAILY;INTERVAL=1;COUNT={2 + number % 20}"
        elif prop == "allday event":
            value = not self.get(cls, prop, ref)
        else:
            return None
        return value, lambda: self.get(cls, prop, ref) == value

    def scenarios(self):
        obj, text = {"type": "app_object"}, {"type": "text"}
        event = {"object": obj, "calendar": text}

        def moved_date(prop, hour):
            def prepare(number):
                ref = self.new_event(self.writer()["calendar"])
                value = f"2099-05-04T{hour + number % 3:02d}:{number % 60:02d}:00Z"
                return ({**ref, "value": value},
                        lambda _: abs(stamp(self.get("event", prop, ref)) - stamp(value)) <= 2)
            route = {"command": "set", "class": "event", "property": prop}
            return (f"set.event.{prop.replace(' ', '-')}", route, {**event, "value": text},
                    prepare, "write", "app_readback")

        def exists_event(number):
            return dict(self.reader()["event"]), lambda reply: reply["value"] is True

        def exists_calendar(number):
            return {"object": self.reader()["calendar"]}, lambda reply: reply["value"] is True

        def make_event(number):
            summary = f"Neu-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"
            calendar = self.writer()["calendar"]

            def check(reply):
                self.own.add(reply["value"])
                ref = {"object": reply["value"], "calendar": calendar}
                return (self.get("event", "summary", ref) == summary
                        and abs(stamp(self.get("event", "start date", ref)) - stamp(START)) <= 2)
            return ({"container": calendar, "summary": summary, "start": START,
                     "end": END}, check)

        def delete_event(number):
            ref = self.new_event(self.writer()["calendar"],
                                 summary=f"Loeschen-{number}{self.suffix}")
            return dict(ref), lambda _: not self.exists("event", ref)

        def delete_calendar(number):
            name = self.new_calendar()
            self.new_event(name)
            return {"object": name}, lambda _: not self.exists("calendar", name)

        return [
            ("script.exists.event", {"command": "exists", "class": "event"}, event,
             exists_event, "read", "fixture"),
            ("script.exists.calendar", {"command": "exists", "class": "calendar"},
             {"object": obj}, exists_calendar, "read", "fixture"),
            ("script.make.event", {"command": "make", "class": "event"},
             {"container": obj, "summary": text, "start": text, "end": text}, make_event,
             "write", "app_readback"),
            moved_date("start date", 6),
            moved_date("end date", 12),
            ("script.delete.event", {"command": "delete", "class": "event"}, event,
             delete_event, "destructive", "app_readback"),
            ("script.delete.calendar", {"command": "delete", "class": "calendar"},
             {"object": obj}, delete_calendar, "destructive", "app_readback"),
        ]


PROVIDERS = (Calendar,)
TRANSLATORS = {Calendar.app_id: translate}
