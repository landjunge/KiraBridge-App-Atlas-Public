"""Contacts: only the invented persons and groups this provider created itself.

Nothing is ever searched or enumerated outside its own test groups; "my card", accounts,
selection and settings are never addressed.
"""

import time
import uuid
from datetime import datetime

from .. import jxa
from ..providers import SETUP_TIMEOUT, is_
from ..verify import NAMES

ITEMS = ("email", "phone", "url", "address", "custom date", "related name", "social profile")
# Seen natively: delete reports success and the entry stays (address), or fails with -10000.
# They disappear with their person.
UNDELETABLE = ("address", "custom date", "social profile")
# Contacts takes these only as typed dates; the card value is text.
DATE_PROPERTIES = {("person", "birth date"), ("custom date", "value")}
BIRTHDAY, BIRTHDAY_NEW = "1990-04-07T12:00:00Z", "1985-11-23T12:00:00Z"
PERSON = {"nickname": "Quiri", "organization": "Erfundene Werke", "maiden name": "Niemals",
          "suffix": "Test", "home page": "https://example.invalid/home", "note": "Kontrolle 47",
          "middle name": "Zacharias", "phonetic first name": "Kwirin",
          "phonetic middle name": "Zakarias", "phonetic last name": "Atlas", "title": "Dr.",
          "department": "Abteilung 47", "job title": "Pruefer"}
ITEM_VALUES = {
    "email": {"label": "work", "value": "quirin@example.invalid"},
    "phone": {"label": "work", "value": "+00 000 0000047"},
    "url": {"label": "work", "value": "https://example.invalid/a"},
    "address": {"label": "home", "street": "Erfundene Gasse 47", "city": "Nirgendwo",
                "zip": "00047", "country": "Atlantis", "state": "XA", "country code": "zz"},
    "custom date": {"label": "Probe", "value": "2001-02-03T12:00:00Z"},
    "related name": {"label": "friend", "value": "Niemand Erfunden"},
    "social profile": {"service name": "atlas", "user name": "quirin47",
                       "user identifier": "id47", "url": "https://example.invalid/p"},
}


def slugged(text):
    return text.lower().replace(" ", "-")


def item_values(cls, suffix):
    """A detail's label is its free name, so it carries the run's name suffix.
    Social profiles have none; their person's name carries it."""
    values = dict(ITEM_VALUES[cls])
    if "label" in values:
        values["label"] += suffix
    return values


def parameter(prop):
    """Card parameter names allow no spaces."""
    return prop.replace(" ", "_")


def day(text):
    """Contacts keeps dates without a time and reports them at local noon."""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone().date()
    except (AttributeError, ValueError):
        return None


def translate(route, values):
    """Persons and groups are addressed by id; contact details only below their person."""
    command, cls = route["command"], route["class"]

    def ref(class_name, identifier):
        return {"class": class_name, "id": identifier}

    def typed(prop, value):
        return {"$date": value} if (cls, prop) in DATE_PROPERTIES else value

    if command == "make":
        owner = "person" if cls in ITEMS else "group"
        properties = {k.replace("_", " "): typed(k.replace("_", " "), v)
                      for k, v in values.items() if k != "container"}
        return "make", {"class": cls, "at": [ref(owner, values["container"])],
                        "properties": properties}
    if command in ("add", "remove"):
        key = "to" if command == "add" else "from"
        return f"command.{command}", {
            "direct": {"$object": [ref("person", values["object"])]},
            "arguments": {key: {"$object": [ref("group", values["container"])]}}}
    if cls in ITEMS:
        chain = [ref("person", values["object"])]
        if "item" in values:
            chain.append(ref(cls, values["item"]))
    else:
        chain = [ref(cls, values["object"])]
    params = {"object": chain}
    if command in ("get", "set"):
        params["property"] = route["property"]
    if command == "set":
        params["value"] = typed(route["property"], values["value"])
    return command, params


class Contacts:
    app_id = "com.apple.AddressBook"
    bundle = "/System/Applications/Contacts.app"
    classes = ("person", "group", *ITEMS)
    write_oracle = "app_readback"
    suffix = ""  # set per run by the robot
    excluded = {
        "save": "no object, so the robot has no honest negative case for it",
        **dict.fromkeys(("action property", "action title", "perform action",
                         "should enable action"), "plug-in callbacks, not user functions"),
        "quit": "stops the user's app",
    }

    def __init__(self):
        self.tag = f"AtlasTest{uuid.uuid4().hex[:8]}"
        self.ids, self.fakes = set(), set()
        self.persons, self.groups = [], []

    # Every call passes the guard: only ids this provider got back from its own make calls.

    def guard(self, values):
        for key in ("object", "container", "item"):
            if key in values and values[key] not in self.ids | self.fakes:
                raise RuntimeError(f"not a test object: {key}")

    def send(self, operation, params):
        return jxa.call(self.bundle, operation, params, timeout=SETUP_TIMEOUT)

    def call(self, command, cls, prop=None, **values):
        self.guard(values)
        route = {"command": command, "class": cls}
        if prop:
            route["property"] = prop
        reply = self.send(*translate(route, values))
        if not reply["ok"]:
            raise RuntimeError(f"Contacts {command} {cls}: {reply['error']}")
        return reply["value"]

    def get(self, cls, prop, ref):
        values = ref if isinstance(ref, dict) else {"object": ref}
        return self.call("get", cls, prop, **values)

    def register(self, cls, identifier):
        if not isinstance(identifier, str) or not identifier:
            raise RuntimeError(f"Contacts returned no id for a new {cls}")
        self.ids.add(identifier)
        if cls == "person":
            self.persons.append(identifier)
        elif cls == "group":
            self.groups.append(identifier)
        return identifier

    def save(self):
        reply = self.send("command.save", {})
        if not reply["ok"]:
            raise RuntimeError(f"Contacts save: {reply['error']}")

    def new_group(self, label):
        reply = self.send("make", {"class": "group",
                                   "properties": {"name": f"{self.tag}-{label}{self.suffix}"}})
        if not reply["ok"]:
            raise RuntimeError(f"Contacts make group: {reply['error']}")
        return self.register("group", reply["value"])

    def new_person(self, group, first="Quirin", **more):
        ref = self.call("make", "person", container=group,
                        **{"first name": first + self.suffix, "last name": self.tag, **more})
        return self.register("person", ref)

    def new_item(self, cls, person, **values):
        ref = self.call("make", cls, container=person, **(values or item_values(cls, self.suffix)))
        self.ids.add(ref)
        return {"object": person, "item": ref}

    def setup(self):
        try:
            self.create()
        except BaseException:
            self.cleanup()  # the robot only cleans up after a setup that succeeded
            raise

    def create(self):
        self.started = time.time()
        # One set of read and write objects per name suffix; reads and writes never share.
        self.readers, self.writers = {}, {}
        for self.suffix in NAMES:
            home = self.new_group("Lesen")
            person = self.new_person(home, **PERSON)
            self.call("set", "person", "birth date", object=person, value=BIRTHDAY)
            items = {cls: self.new_item(cls, person) for cls in ITEMS}
            self.readers[self.suffix] = {"group": home, "person": person, **items}
        self.created = time.time()
        for self.suffix in NAMES:
            writing = self.new_group("Schreiben")
            person = self.new_person(writing, first="Entwurf")
            items = {cls: self.new_item(cls, person) for cls in ITEMS}
            self.writers[self.suffix] = {"writing": writing, "person": person,
                                         "group": self.new_group("Entwurf"), **items}
        self.suffix = ""
        self.control_group = self.new_group("Kontrolle")
        self.control = self.new_person(self.control_group, first="Konrad", note="unberuehrt")
        self.control_item = self.new_item("email", self.control)
        self.save()
        self.settle()
        self.settled = time.time()

    @property
    def writing(self):
        """Group that receives what the current run creates."""
        return self.writers[self.suffix]["writing"]

    def settle(self, quiet=60, limit=300):
        """Account sync touches new cards once, some time after saving. Trials start only when
        the control entry has stayed the same for a while."""
        start = since = time.time()
        last = self.snapshot()
        while time.time() - since < quiet:
            if time.time() - start > limit:
                raise RuntimeError("Contacts test entries keep changing on their own")
            time.sleep(5)
            now = self.snapshot()
            if now != last:
                last, since = now, time.time()

    def cleanup(self):
        left = []
        # A make with an unclear outcome leaves a person only our own test groups know about.
        for group in list(self.groups):
            reply = self.send("list", {"object": [{"class": "group", "id": group}],
                                       "element": "person", "limit": 100})
            for entry in (reply["value"] or []) if reply["ok"] else []:
                ref = entry.get("id")
                if ref not in self.ids and self.tag in str(self.send(
                        "get", {"object": [{"class": "person", "id": ref}],
                                "property": "last name"})["value"]):
                    self.register("person", ref)
        for cls, refs in (("person", self.persons), ("group", self.groups)):
            for ref in refs:
                try:
                    if self.call("exists", cls, object=ref):
                        self.call("delete", cls, object=ref)
                except (RuntimeError, jxa.Blocked, jxa.Uncertain):
                    pass  # verified below
        self.save()
        for cls, refs in (("person", self.persons), ("group", self.groups)):
            for ref in refs:
                if self.call("exists", cls, object=ref):
                    left.append(f"{cls} {ref}")
        if left:
            raise RuntimeError(f"Contacts test entries left behind ({self.tag}): {left}")

    def snapshot(self):
        """The control person's vCard carries every field and detail in one call."""
        member = self.send("exists", {"object": [
            {"class": "group", "id": self.control_group},
            {"class": "person", "id": self.control}]})["value"]
        return (self.get("person", "vcard", self.control),
                self.get("person", "modification date", self.control),
                self.get("group", "name", self.control_group), member)

    def fresh(self, cls):
        found = self.readers[self.suffix][cls]
        return dict(found) if cls in ITEMS else found

    def scratch(self, cls):
        found = self.writers[self.suffix][cls]
        return dict(found) if cls in ITEMS else found

    def missing(self, cls):
        suffix = ":ABPerson" if cls == "person" else ":ABGroup"
        ref = str(uuid.uuid4()).upper() + suffix
        self.fakes.add(ref)
        return ref

    def between(self, value, end):
        """Set while the harness created the entry."""
        try:
            seconds = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except (AttributeError, ValueError):
            return False
        return self.started - 2 <= seconds <= end + 2

    def expected(self, cls, prop, ref):
        if cls in ITEMS:
            wanted = item_values(cls, self.suffix)
            if prop == "id":
                return is_(ref["item"]), "fixture"
            if (cls, prop) in DATE_PROPERTIES:
                return (lambda v: day(v) == day(wanted[prop])), "fixture"
            if prop == "formatted address":
                return (lambda v: all(wanted[k] in str(v) for k in
                                      ("street", "zip", "city", "country"))), "fixture"
            return (is_(wanted[prop]), "fixture") if prop in wanted else None
        if prop == "id":
            return is_(ref), "fixture"
        if prop == "creation date":
            return (lambda v: self.between(v, self.created)), "fixture"
        if prop == "modification date":  # sync may move it until setup ends
            return (lambda v: self.between(v, self.settled)), "fixture"
        if cls == "group":
            return (is_(f"{self.tag}-Lesen{self.suffix}"), "fixture") if prop == "name" else None
        table = {
            **{key: is_(value) for key, value in PERSON.items()},
            "first name": is_("Quirin" + self.suffix), "last name": is_(self.tag), "company": is_(False),
            "name": lambda v: "Quirin" in str(v) and self.tag in str(v),
            "vcard": lambda v: str(v).startswith("BEGIN:VCARD") and self.tag in str(v),
            "birth date": lambda v: day(v) == day(BIRTHDAY),
        }
        return (table[prop], "fixture") if prop in table else None

    def change(self, cls, prop, ref, number):
        marker = f"Atlas-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"
        plain = marker.split()[0]  # addresses and URLs take no spaces
        if cls == "person" and prop == "company":
            value = not self.get("person", prop, ref)
            return value, lambda: self.get("person", prop, ref) is value
        if cls == "group" and prop == "name":
            value = f"{self.tag}-{marker}"
            return value, lambda: self.get("group", prop, ref) == value
        if cls == "person" and prop == "birth date":
            value = BIRTHDAY_NEW if number % 2 else "1972-06-15T12:00:00Z"
        elif cls == "custom date" and prop == "value":
            value = f"2010-05-{1 + number % 27:02d}T12:00:00Z"
        elif cls == "person" and prop in (*PERSON, "first name", "last name"):
            value = (f"https://example.invalid/{plain}" if prop == "home page"
                     # The tag stays in the last name so that the person remains recognisable.
                     else f"{self.tag}-{marker}" if prop == "last name" else marker)
        elif cls in ITEMS and prop in ITEM_VALUES[cls]:
            value = marker
            if prop == "country code":
                value = ("fr", "us")[number % 2]  # Contacts takes exactly two letters
            elif prop == "url" or (cls, prop) == ("url", "value"):
                value = f"https://example.invalid/{plain}"
            elif (cls, prop) == ("email", "value"):
                value = f"{plain.lower()}@example.invalid"
            elif (cls, prop) == ("phone", "value"):
                value = f"+00 000 {number:07d}"
        else:
            return None
        if (cls, prop) in DATE_PROPERTIES:
            return value, lambda: day(self.get(cls, prop, ref)) == day(value)
        return value, lambda: self.get(cls, prop, ref) == value

    def scenarios(self):
        obj, text = {"type": "app_object"}, {"type": "text"}
        plans = []

        def add(identifier, command, cls, params, prepare, effect="write",
                oracle="app_readback", prop=None):
            route = {"command": command, "class": cls}
            if prop:
                route["property"] = prop
            plans.append((identifier, route, params, prepare, effect, oracle))

        # Text and date properties are declared "or missing value", which the loop cannot type.
        typed = [("person", p) for p in (*PERSON, "first name", "last name", "birth date")]
        typed += [(cls, p) for cls in ITEMS for p in ITEM_VALUES[cls]]
        for cls, prop in typed:
            def write(number, cls=cls, prop=prop):
                ref = self.scratch(cls)
                value, holds = self.change(cls, prop, ref, number)
                if holds():
                    raise RuntimeError("expected state already holds before the call")
                values = dict(ref) if isinstance(ref, dict) else {"object": ref}
                return {**values, "value": value}, lambda reply: holds()
            params = {"object": obj, "value": text}
            if cls in ITEMS:
                params["item"] = text
            add(f"set.{slugged(cls)}.{slugged(prop)}", "set", cls, params, write, prop=prop)

        def make_person(number):
            first = f"Neu{number}{uuid.uuid4().hex[:4]}{self.suffix}"

            def check(reply):
                ref = self.register("person", reply["value"])
                return (self.get("person", "first name", ref) == first
                        and self.get("person", "last name", ref) == self.tag
                        and self.send("exists", {"object": [
                            {"class": "group", "id": self.writing},
                            {"class": "person", "id": ref}]})["value"] is True)
            return {"container": self.writing, "first_name": first, "last_name": self.tag}, check

        def make_group(number):
            name = f"{self.tag}-Neu-{number}-{uuid.uuid4().hex[:4]}{self.suffix}"

            def check(reply):
                ref = self.register("group", reply["value"])
                return (self.get("group", "name", ref) == name
                        and self.send("exists", {"object": [
                            {"class": "group", "id": self.writing},
                            {"class": "group", "id": ref}]})["value"] is True)
            return {"container": self.writing, "name": name}, check

        add("script.make.person", "make", "person",
            {"container": obj, "first_name": text, "last_name": text}, make_person)
        add("script.make.group", "make", "group", {"container": obj, "name": text}, make_group)

        for cls in ITEMS:
            def make_item(number, cls=cls):
                person = self.new_person(self.writing, first=f"Neu{number}")
                values = item_values(cls, self.suffix)

                def check(reply):
                    ref = {"object": person, "item": reply["value"]}
                    self.ids.add(reply["value"])
                    for prop, wanted in values.items():
                        got = self.get(cls, prop, ref)
                        if (cls, prop) in DATE_PROPERTIES:
                            got, wanted = day(got), day(wanted)
                        if got != wanted:
                            return False
                    return True
                named = {parameter(k): v for k, v in values.items()}
                return {"container": person, **named}, check

            def exists(number, cls=cls):
                return self.fresh(cls), lambda reply: reply["value"] is True

            def delete(number, cls=cls):
                person = self.new_person(self.writing, first=f"Weg{number}")
                ref = self.new_item(cls, person)
                return ref, lambda _: (self.call("exists", cls, **ref) is False
                                       and self.call("exists", "person", object=person))

            add(f"script.make.{slugged(cls)}", "make", cls,
                {"container": obj, **dict.fromkeys(map(parameter, ITEM_VALUES[cls]), text)},
                make_item)
            both = {"object": obj, "item": text}
            add(f"script.exists.{slugged(cls)}", "exists", cls, both, exists, "read", "fixture")
            if cls not in UNDELETABLE:
                add(f"script.delete.{slugged(cls)}", "delete", cls, both, delete, "destructive")

        for cls in ("person", "group"):
            def exists(number, cls=cls):
                return {"object": self.fresh(cls)}, lambda reply: reply["value"] is True

            add(f"script.exists.{cls}", "exists", cls, {"object": obj}, exists, "read",
                "fixture")

        def delete_person(number):
            ref = self.new_person(self.writing, first=f"Weg{number}")
            return {"object": ref}, lambda _: not self.call("exists", "person", object=ref)

        def delete_group(number):
            ref = self.new_group(f"Weg-{number}")
            return {"object": ref}, lambda _: not self.call("exists", "group", object=ref)

        add("script.delete.person", "delete", "person", {"object": obj}, delete_person,
            "destructive")
        add("script.delete.group", "delete", "group", {"object": obj}, delete_group,
            "destructive")

        def membership(person, group):
            return self.send("exists", {"object": [{"class": "group", "id": group},
                                                   {"class": "person", "id": person}]})["value"]

        def add_member(number):
            person = self.new_person(self.writing, first=f"Mit{number}")
            group = self.new_group(f"Ziel-{number}")
            if membership(person, group) is not False:
                raise RuntimeError("person is already a member")
            return ({"object": person, "container": group},
                    lambda _: membership(person, group) is True)

        def remove_member(number):
            group = self.new_group(f"Quelle-{number}")
            person = self.new_person(group, first=f"Raus{number}")
            if membership(person, group) is not True:
                raise RuntimeError("person is not a member before the call")
            return ({"object": person, "container": group},
                    lambda _: membership(person, group) is False
                    and self.call("exists", "person", object=person))

        both = {"object": obj, "container": obj}
        add("script.add.person", "add", "person", both, add_member)
        add("script.remove.person", "remove", "person", both, remove_member)
        return plans


PROVIDERS = (Contacts,)
TRANSLATORS = {Contacts.app_id: translate}
