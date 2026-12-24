"""Calendar and Reminders: translation and guard. No app is called."""

import unittest
from unittest import mock

from appatlas import jxa, robot
from appatlas.apps.calendar import Calendar
from appatlas.apps.reminders import Reminders

CAL, REM = Calendar.app_id, Reminders.app_id


class Translation(unittest.TestCase):
    def test_event_is_addressed_by_calendar_name_and_uid(self):
        route = {"command": "set", "class": "event", "property": "start date"}
        _, params = jxa.translate(CAL, route, {"object": "u1", "calendar": "K",
                                               "value": "2099-01-01T00:00:00Z"})
        self.assertEqual(params["object"], [{"class": "calendar", "name": "K"},
                                            {"class": "event", "id": "u1"}])
        self.assertEqual(params["value"], {"$date": "2099-01-01T00:00:00Z"})

    def test_events_get_no_alarm_or_attendee(self):
        _, params = jxa.translate(CAL, {"command": "make", "class": "event"},
                                  {"container": "K", "summary": "s", "start": "a", "end": "b"})
        self.assertEqual(set(params["properties"]), {"summary", "start date", "end date"})

    def test_calendars_are_not_made_through_a_card(self):
        with self.assertRaises(jxa.Blocked):
            jxa.translate(CAL, {"command": "make", "class": "calendar"}, {"container": "K"})

    def test_containers_of_reminders_and_lists(self):
        make = {"command": "make", "class": "reminder"}
        _, params = jxa.translate(REM, make, {"container": "L", "name": "n", "body": "b",
                                              "due": "2099-01-01T00:00:00Z"})
        self.assertEqual(params["at"], [{"class": "list", "id": "L"}])
        self.assertEqual(params["properties"]["due date"], {"$date": "2099-01-01T00:00:00Z"})
        _, params = jxa.translate(REM, {"command": "make", "class": "list"},
                                  {"container": "A", "name": "n"})
        self.assertEqual(params["at"], [{"class": "account", "id": "A"}])


class Guard(unittest.TestCase):
    def provider(self, cls):
        provider = cls()
        provider.reset()
        return provider

    def refused(self, provider, operation, params):
        with mock.patch.object(jxa, "call") as called:
            with self.assertRaises(RuntimeError):
                provider.call(operation, params)
            called.assert_not_called()

    def test_foreign_objects_never_reach_the_app(self):
        for cls in (Calendar, Reminders):
            provider = self.provider(cls)
            own = provider.new_name()
            self.refused(provider, "get", {"object": [{"class": "list", "name": "Privat"}]})
            self.refused(provider, "delete", {"object": [{"class": "list", "name": own},
                                                         {"class": "reminder", "id": "x"}]})
            self.refused(provider, "move", {"object": [{"class": "list", "name": own}],
                                            "to": [{"class": "list", "id": "x"}]})
            self.refused(provider, "list", {"object": []})
            self.refused(provider, "make", {"class": "list", "properties": {"name": "Privat"}})
            for key in ("object", "container"):
                with self.assertRaises(RuntimeError):
                    provider.guard({key: "Privat"})
            provider.guard({"object": own, "container": provider.absent})

    def test_the_account_is_only_a_place_for_new_lists(self):
        provider = self.provider(Reminders)
        provider.account = "A"
        provider.own.add("A")
        provider.guard({"container": "A"})
        with self.assertRaises(RuntimeError):
            provider.guard({"object": "A"})

    def test_nothing_that_notifies_or_reaches_out(self):
        for name in ("GetURL", "reload calendars", "create calendar", "move"):
            self.assertIn(name, Calendar.excluded)
        for cls in ("display alarm", "mail alarm", "sound alarm", "attendee"):
            self.assertNotIn(cls, Calendar.classes)


class Preparation(unittest.TestCase):
    def test_every_name_variant_gets_its_own_objects(self):
        made = []

        def call(bundle, operation, params, timeout=None):
            made.append(params["properties"])
            return {"ok": True, "value": f"id{len(made)}", "error": None}

        for cls, key in ((Calendar, "summary"), (Reminders, "name")):
            provider = cls()
            provider.reset()
            provider.lists, provider.account, provider.titles = [], "A", {}
            provider.readers, provider.writers = {}, {}
            provider.started = provider.created = 0
            with mock.patch.object(jxa, "call", call):
                made.clear()
                provider.suffix = " mit Leerzeichen"
                provider.writer()
                provider.reader()
                provider.reader()
            self.assertEqual(len(made), 4)  # two containers, two items, each made once
            for properties in made:
                name = properties.get(key, properties.get("name"))
                self.assertTrue(name.endswith(" mit Leerzeichen"), name)

    def test_a_failing_preparation_skips_one_property_only(self):
        class Slow:
            classes, write_oracle, excluded = ("list",), "app_readback", {}

            def fresh(self, cls):
                return "x"

            def expected(self, cls, prop, ref):
                if prop == "color":
                    raise jxa.Uncertain("timeout")
                return (lambda value: True), "fixture"

            def scenarios(self):
                return []

        dictionary = {"classes": {"list": {}}, "commands": {}}
        spec = {"type": "text", "writable": False}
        with mock.patch.object(jxa, "properties",
                               return_value={"color": spec, "name": spec}):
            plans, skipped = robot.candidates(Slow(), dictionary)
        self.assertEqual([action["id"] for action, _, _ in plans], ["get.list.name"])
        self.assertIn("test preparation failed", skipped["get.list.color"])


if __name__ == "__main__":
    unittest.main()
