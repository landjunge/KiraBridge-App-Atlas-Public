"""Music and TV playlists: translation, guard and name variants. No app is called."""

import unittest
from unittest import mock

from appatlas import jxa
from appatlas.apps.music import Music
from appatlas.apps.tv import TV


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, bundle, operation, params, timeout=None):
        self.calls.append((operation, params))
        return {"ok": True, "value": len(self.calls), "error": None}


class Translation(unittest.TestCase):
    def test_objects_are_addressed_by_id_and_made_inside_a_folder(self):
        for app in (Music.app_id, TV.app_id):
            _, params = jxa.translate(app, {"command": "make", "class": "user playlist"},
                                      {"container": "7", "name": "n"})
            self.assertEqual(params["at"], [{"class": "playlist", "id": 7}])
            self.assertEqual(params["properties"], {"name": "n"})
        _, params = jxa.translate(Music.app_id,
                                  {"command": "set", "class": "EQ preset", "property": "band 1"},
                                  {"object": 3, "value": 2})
        self.assertEqual(params, {"object": [{"class": "EQ preset", "id": 3}],
                                  "property": "band 1", "value": 2.0})

    def test_no_playback_and_nothing_added_to_the_library(self):
        for name in ("play", "playpause", "add", "convert", "download"):
            self.assertIn(name, Music.excluded)
        for cls in (Music, TV):
            self.assertFalse([c for c in cls.classes if "track" in c or "library" in c])


class Objects(unittest.TestCase):
    def provider(self, cls):
        provider = cls()
        provider.reset()
        return provider

    def test_foreign_objects_never_reach_the_app(self):
        provider = self.provider(Music)
        with mock.patch.object(jxa, "call") as called:
            for operation, params in (
                    ("delete", {"object": [{"class": "playlist", "id": 1}]}),
                    ("get", {"object": [{"class": "playlist", "name": "Privat"}]}),
                    ("make", {"class": "user playlist", "properties": {"name": "Privat"}}),
                    ("get", {"object": []})):
                with self.assertRaises(RuntimeError):
                    provider.call(operation, params)
            called.assert_not_called()
        with self.assertRaises(RuntimeError):
            provider.guard({"object": 1})

    def test_shared_and_ratings_are_never_set(self):
        provider = self.provider(Music)
        for prop in ("shared", "favorited", "disliked"):
            self.assertIsNone(provider.change("user playlist", prop, 1, 0))
        self.assertIsNone(provider.change("EQ preset", "update tracks", 1, 0))

    def test_every_name_variant_gets_its_own_objects_inside_a_folder(self):
        provider = self.provider(TV)
        fake = Fake()
        with mock.patch.object(jxa, "call", fake):
            provider.suffix = " mit Leerzeichen"
            objects = provider.reader()
            provider.reader()
        self.assertEqual(len(fake.calls), 2)
        for _, params in fake.calls:
            self.assertTrue(params["properties"]["name"].endswith(" mit Leerzeichen"))
        self.assertEqual(provider.parents[objects["user playlist"]], objects["folder playlist"])


if __name__ == "__main__":
    unittest.main()
