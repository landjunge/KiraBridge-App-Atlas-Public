import json
import tempfile
import unittest
from pathlib import Path

from appatlas import robot, schema
from appatlas.apps import PROVIDERS, TRANSLATORS
from appatlas.apps.contacts import ITEM_VALUES, ITEMS, Contacts, translate
from appatlas.apps.photos import MAX_IMPORTS, Photos, image_size, record
from appatlas.apps.photos import translate as photos_translate
from appatlas.verify import NAMES


class FakeContacts(Contacts):
    """Keeps entries in memory; `stubborn` ones survive delete."""

    def __init__(self, stubborn=()):
        super().__init__()
        self.alive, self.sent, self.stubborn = set(), [], stubborn

    def send(self, operation, params):
        self.sent.append(operation)
        value = None
        if operation == "exists":
            value = params["object"][-1]["id"] in self.alive
        elif operation == "delete" and params["object"][-1]["id"] not in self.stubborn:
            self.alive.discard(params["object"][-1]["id"])
        elif operation == "list":
            value = []
        return {"ok": True, "value": value, "error": None}


class Guards(unittest.TestCase):
    def test_registered(self):
        self.assertIs(PROVIDERS["com.apple.AddressBook"], Contacts)
        self.assertIs(PROVIDERS["com.apple.Photos"], Photos)
        self.assertIs(TRANSLATORS["com.apple.AddressBook"], translate)

    def test_foreign_objects_are_refused_before_any_call(self):
        provider = FakeContacts()
        for values in ({"object": "x:ABPerson"}, {"container": "x:ABGroup"}, {"item": "x"}):
            with self.assertRaises(RuntimeError):
                provider.call("delete", "person", **values)
        self.assertEqual(provider.sent, [])
        provider.guard({"object": provider.missing("person")})
        photos = Photos()
        with self.assertRaises(RuntimeError):
            photos.chain("album", "user-album/L0/040")

    def test_only_own_containers_and_no_import(self):
        self.assertEqual(Photos.classes, ("album", "folder"))
        for name in ("duplicate", "search", "open"):
            self.assertIn(name, Photos.excluded)
        for cls in ("application", "entry"):
            self.assertNotIn(cls, Contacts.classes)

    def test_cleanup_deletes_own_entries_and_reports_what_stays(self):
        provider = FakeContacts()
        for ref in ("p1:ABPerson", "g1:ABGroup"):
            provider.register("person" if "Person" in ref else "group", ref)
            provider.alive.add(ref)
        provider.cleanup()
        self.assertEqual(provider.alive, set())
        self.assertEqual(provider.sent[-3:], ["command.save", "exists", "exists"])
        stuck = FakeContacts(stubborn=("p2:ABPerson",))
        stuck.register("person", "p2:ABPerson")
        stuck.alive.add("p2:ABPerson")
        with self.assertRaises(RuntimeError):
            stuck.cleanup()


class FakePhotos(Photos):
    """A folder takes its contents with it; nested folders cannot be deleted directly."""

    def __init__(self, keeps_children=False):
        super().__init__(media=False, base="/nonexistent")
        self.parents, self.deleted, self.keeps_children = {}, [], keeps_children

    def send(self, operation, params):
        ref = params["object"][-1]["id"]
        if operation == "delete":
            self.deleted.append(ref)
            gone = [ref] if self.keeps_children else [
                ref, *(k for k, v in self.parents.items() if v == ref)]
            for key in gone:
                self.parents.pop(key, None)
        return {"ok": ref in self.parents or operation == "delete", "value": ref, "error": None}


class PhotosCleanup(unittest.TestCase):
    def test_nested_folders_go_with_their_parent_and_are_checked(self):
        for keeps_children in (False, True):
            provider = FakePhotos(keeps_children)
            top = provider.register("folder", "a/L0/020")
            child = provider.register("folder", "b/L0/020", top)
            provider.parents = {top: None, child: top}
            if keeps_children:
                with self.assertRaises(RuntimeError):
                    provider.cleanup()
            else:
                provider.cleanup()
            self.assertEqual(provider.deleted, [top])


class NameSuffixes(unittest.TestCase):
    def test_new_objects_carry_the_suffix_of_the_run(self):
        provider = FakeContacts()
        provider.suffix = " (Kopie) 'x' & y"
        sent = []
        provider.send = lambda operation, params: (
            sent.append(params) or {"ok": True, "value": "g:ABGroup", "error": None})
        group = provider.new_group("Lesen")
        self.assertTrue(sent[-1]["properties"]["name"].endswith(provider.suffix))
        provider.new_person(group)
        self.assertEqual(sent[-1]["properties"]["first name"], "Quirin" + provider.suffix)


class PhotosMedia(unittest.TestCase):
    def test_nothing_is_imported_unless_asked_for(self):
        for media in (False, True):
            provider = Photos(media=media)
            provider.read = {"": {}}
            identifiers = [s[0] for s in provider.scenarios()]
            self.assertEqual("script.import.media-item" in identifiers, media)
        plain = Photos(media=False)
        sent = []
        plain.send = lambda operation, params: (sent.append(operation) or {
            "ok": True, "error": None,
            "value": f"{len(sent)}/L0/0{'4' if params.get('class') == 'album' else '2'}0"})
        plain.setup()
        self.assertEqual({o for o in sent}, {"make", "set"})
        with self.assertRaises(RuntimeError):
            plain.guard({"object": "/tmp/x.png"})

    def test_every_import_is_recorded_and_earlier_entries_stay(self):
        with tempfile.TemporaryDirectory() as tmp:
            assets = Path(tmp) / "assets.json"
            record(assets, {"id": "earlier"})
            provider = Photos(media=True, base=tmp, assets=assets)
            provider.send = lambda operation, params: {
                "ok": True, "error": None, "value": [{"id": "m/L0/001"}]}
            provider.import_picture(Path(tmp) / "a.png", provider.register("album", "a/L0/040"))
            self.assertEqual([e["id"] for e in json.loads(assets.read_text())],
                             ["earlier", "m/L0/001"])
            provider.root = Path(tmp) / "run"
            absent = provider.missing("media item")
            provider.guard({"object": absent})
            provider.guard({"object": str(provider.root / "1" / "a.png")})
            with self.assertRaises(RuntimeError):
                provider.guard({"object": "/etc/hosts"})

    def test_imports_are_capped(self):
        provider = Photos(media=True, images="/nonexistent")
        provider.imports = MAX_IMPORTS
        provider.images = Path(tempfile.mkdtemp())
        (provider.images / "manifest.json").write_text('[{"file": "a.png", "sha256": "x"}]')
        with self.assertRaises(RuntimeError):
            provider.picture(0)

    def test_media_commands_and_image_headers(self):
        operation, params = photos_translate({"command": "export", "class": "media item"},
                                             {"object": "m", "folder": "/t/e",
                                              "originals": "False"})
        self.assertEqual(operation, "command.export")
        self.assertIs(params["arguments"]["using originals"], False)
        operation, params = photos_translate({"command": "import", "class": "media item"},
                                             {"object": "/t/a.png", "container": "a"})
        self.assertEqual(params["direct"], [{"$path": "/t/a.png"}])
        png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (960).to_bytes(4, "big") * 2
        self.assertEqual(image_size(png), (960, 960))
        jpeg = b"\xff\xd8\xff\xc0\x00\x11\x08\x02\x80\x03\xc0\x03"
        self.assertEqual(image_size(jpeg), (960, 640))
        self.assertIsNone(image_size(b"nothing"))


class Store(Contacts):
    """An in-memory Contacts that answers the driver operations the provider uses."""

    def __init__(self):
        super().__init__()
        self.objects, self.members, self.number = {}, set(), 0

    def settle(self, quiet=0, limit=0):
        pass

    def found(self, chain):
        for index, step in enumerate(chain):
            entry = self.objects.get(step["id"])
            if not entry or entry["class"] != step["class"]:
                return None
            if index:
                owner = chain[index - 1]["id"]
                if entry["owner"] != owner and (owner, step["id"]) not in self.members:
                    return None
        return self.objects[chain[-1]["id"]]

    def send(self, operation, params):
        def reply(value=None, ok=True):
            return {"ok": ok, "value": value, "error": None if ok else "no such object"}

        if operation == "command.save":
            return reply()
        if operation == "make":
            owner = params["at"][-1]["id"] if "at" in params else None
            if owner and owner not in self.objects:
                return reply(ok=False)
            self.number += 1
            ref, cls = f"id{self.number}", params["class"]
            values = {k: v["$date"] if isinstance(v, dict) else v
                      for k, v in params["properties"].items()}
            self.objects[ref] = {"class": cls, "owner": owner if cls in ITEMS else None,
                                 "values": values}
            if owner and cls not in ITEMS:
                self.members.add((owner, ref))
            return reply(ref)
        if operation.startswith("command."):
            person = params["direct"]["$object"][0]["id"]
            key = "to" if operation == "command.add" else "from"
            group = params["arguments"][key]["$object"][0]["id"]
            if not {person, group} <= set(self.objects):
                return reply(ok=False)
            getattr(self.members, "add" if key == "to" else "discard")((group, person))
            return reply()
        entry = self.found(params["object"])
        if operation == "exists":
            return reply(entry is not None)
        if operation == "list":
            return reply([])
        if not entry:
            return reply(ok=False)
        ref, values = params["object"][-1]["id"], entry["values"]
        if operation == "delete":
            del self.objects[ref]
            return reply()
        if operation == "set":
            value = params["value"]
            values[params["property"]] = value["$date"] if isinstance(value, dict) else value
            return reply()
        prop = params["property"]
        computed = {"id": ref, "company": values.get("company", False),
                    "vcard": f"BEGIN:VCARD {self.tag} {sorted(values.items())}",
                    "name": f"{values.get('first name')} {values.get('last name')}"
                    if entry["class"] == "person" else values.get("name"),
                    "formatted address": " ".join(map(str, values.values()))}
        return reply(computed.get(prop, values.get(prop)))


class Scenarios(unittest.TestCase):
    def test_every_contacts_scenario_under_every_name(self):
        provider = Store()
        provider.setup()
        number = 0
        for provider.suffix in NAMES:
            for identifier, route, _, prepare, _, _ in provider.scenarios():
                with self.subTest(identifier, suffix=provider.suffix):
                    number += 1
                    values, check = prepare(number)
                    provider.guard(values)
                    reply = provider.send(*translate(route, values))
                    self.assertTrue(reply["ok"] and check(reply))
            for cls in ("person", "group", *ITEMS):
                for prop in ("id", "label", "name", "vcard", *ITEM_VALUES.get(cls, ())):
                    ref = provider.fresh(cls)
                    found = provider.expected(cls, prop, ref)
                    if found:
                        with self.subTest(cls, prop=prop, suffix=provider.suffix):
                            self.assertTrue(found[0](provider.get(cls, prop, ref)))
        provider.cleanup()
        self.assertEqual([o for o in provider.objects.values()
                          if o["class"] in ("person", "group")], [])

    def test_every_action_fits_the_card_schema(self):
        contacts, photos = Store(), Photos(media=True)
        contacts.setup()
        photos.read = {"": {}}
        for provider in (contacts, photos):
            for identifier, route, params, _, effect, _ in provider.scenarios():
                with self.subTest(identifier):
                    action = robot.action_for(identifier, route, params, effect)
                    schema.validate_action(action, set(), True)

    def test_a_failed_setup_leaves_nothing(self):
        class Broken(Store):
            def new_item(self, cls, person, **values):
                raise KeyError(cls)

        provider = Broken()
        with self.assertRaises(KeyError):
            provider.setup()
        self.assertEqual(provider.objects, {})


class Translation(unittest.TestCase):
    def operation(self, command, cls, values, prop=None):
        route = {"command": command, "class": cls}
        if prop:
            route["property"] = prop
        return translate(route, values)

    def test_details_are_addressed_below_their_person(self):
        _, params = self.operation("get", "email", {"object": "p", "item": "e"}, "value")
        self.assertEqual(params["object"], [{"class": "person", "id": "p"},
                                            {"class": "email", "id": "e"}])
        _, params = self.operation("make", "custom date",
                                   {"container": "p", "label": "a", "value": "2001-02-03"})
        self.assertEqual(params["at"], [{"class": "person", "id": "p"}])
        self.assertEqual(params["properties"]["value"], {"$date": "2001-02-03"})

    def test_membership_and_dates(self):
        operation, params = self.operation("remove", "person", {"object": "p", "container": "g"})
        self.assertEqual(operation, "command.remove")
        self.assertEqual(params["arguments"],
                         {"from": {"$object": [{"class": "group", "id": "g"}]}})
        _, params = self.operation("set", "person", {"object": "p", "value": "1990-04-07"},
                                   "birth date")
        self.assertEqual(params["value"], {"$date": "1990-04-07"})
        _, params = self.operation("make", "person", {"container": "g", "first_name": "a"})
        self.assertEqual(params["at"], [{"class": "group", "id": "g"}])
        self.assertEqual(params["properties"], {"first name": "a"})


if __name__ == "__main__":
    unittest.main()
