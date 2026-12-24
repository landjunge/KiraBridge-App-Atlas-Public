"""Image Events and QuickTime Player: translation, oracles and guard. No app is called."""

import tempfile
import unittest
from unittest import mock

from appatlas import jxa
from appatlas.apps.image_events import ImageEvents
from appatlas.apps.quicktime import QuickTime

DONE = {"ok": True, "value": False, "error": None}


class Translation(unittest.TestCase):
    def test_objects_are_addressed_by_file_name(self):
        for provider, cls in ((ImageEvents, "image"), (QuickTime, "document")):
            route = {"command": "get", "class": cls, "property": "name"}
            self.assertEqual(jxa.translate(provider.app_id, route, {"object": "a b.x"}),
                             ("get", {"object": [{"class": cls, "name": "a b.x"}],
                                      "property": "name"}))
            route = {"command": "exists", "class": cls}
            self.assertEqual(jxa.translate(provider.app_id, route, {"object": "n"}),
                             ("exists", {"object": [{"class": cls, "name": "n"}]}))

    def test_commands_are_not_translated(self):
        for command in ("open", "close", "save", "delete"):
            with self.assertRaises(jxa.Blocked):
                jxa.translate(ImageEvents.app_id, {"command": command, "class": "image"},
                              {"object": "n"})


class Provider(unittest.TestCase):
    def provider(self, cls):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        provider = cls(base=folder.name)
        provider.setup()
        provider.suffix = " Ü & x"
        return provider

    def fresh(self, provider):
        with mock.patch.object(jxa, "call", return_value=DONE):
            return provider.fresh(provider.cls)

    def test_names_are_unique_and_carry_the_suffix(self):
        for cls in (ImageEvents, QuickTime):
            provider = self.provider(cls)
            first, second = self.fresh(provider), self.fresh(provider)
            self.assertNotEqual(first, second)
            self.assertIn(" Ü & x", first)

    def test_expectations_come_from_the_file(self):
        provider = self.provider(ImageEvents)
        name = self.fresh(provider)
        match, oracle = provider.expected("image", "dimensions", name)
        self.assertEqual(oracle, "filesystem")
        self.assertTrue(match([12, 6]))
        self.assertFalse(match([6, 12]))
        self.assertTrue(provider.expected("image", "color space", name)[0]("Gray"))
        self.assertTrue(provider.expected("image", "resolution", name)[0]([71.99, 71.99]))
        self.assertIsNone(provider.expected("image", "embedded profile", name))
        provider = self.provider(QuickTime)
        name = self.fresh(provider)
        self.assertTrue(provider.expected("document", "duration", name)[0](2))
        self.assertFalse(provider.expected("document", "duration", name)[0](3))
        self.assertIsNone(provider.expected("document", "muted", name))

    def test_only_objects_of_this_run_pass_the_guard(self):
        provider = self.provider(QuickTime)
        provider.guard({"object": self.fresh(provider)})
        provider.guard({"object": provider.missing("document")})
        for key in ("object", "container"):
            with self.assertRaises(RuntimeError):
                provider.guard({key: "Urlaub.wav"})

    def test_a_playing_document_stops_the_run(self):
        provider = self.provider(QuickTime)
        playing = {"ok": True, "value": True, "error": None}
        with mock.patch.object(jxa, "call", return_value=playing):
            with self.assertRaises(RuntimeError):
                provider.fresh("document")

    def test_nothing_plays_or_records(self):
        for name in ("play", "start", "present", "new audio recording", "new screen recording"):
            self.assertIn(name, QuickTime.excluded)


if __name__ == "__main__":
    unittest.main()
