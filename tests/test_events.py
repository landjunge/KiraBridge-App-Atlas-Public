import plistlib
import tempfile
import sys
import unittest
from pathlib import Path

from appatlas import jxa, providers, robot


class Translation(unittest.TestCase):
    def operation(self, bundle, command, cls, values, prop=None):
        route = {"command": command, "class": cls}
        if prop:
            route["property"] = prop
        return jxa.translate(bundle, route, values)

    def test_system_events_addresses_by_path_and_name(self):
        _, params = self.operation(jxa.SYSTEM_EVENTS, "get", "XML attribute",
                                   {"object": "/t/x.xml", "element": "kind", "attribute": "nr"},
                                   "value")
        self.assertEqual([s.get("name", s.get("index")) for s in params["object"]],
                         ["/t/x.xml", 0, "kind", "nr"])
        _, params = self.operation(jxa.SYSTEM_EVENTS, "set", "file",
                                   {"object": "/t/a", "value": "2020-01-02T00:00:00Z"},
                                   "modification date")
        self.assertEqual(params["value"], {"$date": "2020-01-02T00:00:00Z"})
        _, params = self.operation(jxa.SYSTEM_EVENTS, "make", "property list item",
                                   {"container": "/t/p.plist", "name": "a", "value": "b"})
        self.assertEqual(params["at"], [{"class": "property list file", "name": "/t/p.plist"}])
        self.assertEqual(params["properties"], {"name": "a", "value": "b"})

    def test_relative_paths_are_blocked(self):
        with self.assertRaises(jxa.Blocked):
            self.operation(jxa.SYSTEM_EVENTS, "delete", "file", {"object": "a.txt"})

class Providers(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "uses macOS file attributes")
    def test_system_events_refuses_objects_it_did_not_create(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = providers.SystemEvents(Path(tmp).resolve() / "base")
            provider.setup()
            inside = provider.fresh("property list item")
            provider.guard(inside)
            provider.guard({"object": provider.missing("file")})
            for foreign in ("/etc/hosts", str(provider.root / "B" / "Kontrolle.txt"),
                            str(provider.root / "A" / ".." / "B")):
                with self.assertRaises(RuntimeError):
                    provider.guard({"object": foreign})
            self.assertEqual(plistlib.loads(Path(inside["object"]).read_bytes())["text"],
                             provider.TEXT)
            provider.cleanup()
            self.assertFalse(provider.base.exists())

    def test_only_test_file_classes_and_no_powerful_command(self):
        used = providers.SystemEvents.classes
        for cls in ("disk", "process", "login item", "UI element", "user", "domain"):
            self.assertNotIn(cls, used)
        for name in ("shut down", "keystroke", "key code", "click", "open"):
            self.assertIn(name, providers.SystemEvents.excluded)

    def test_named_parameters_for_nested_objects(self):
        self.assertEqual(robot.as_values("/a"), {"object": "/a"})
        self.assertEqual(robot.as_values({"object": "/a", "item": "b"}),
                         {"object": "/a", "item": "b"})


if __name__ == "__main__":
    unittest.main()
