"""TextEdit and System Settings: translation, oracles and guard. No app is called."""

import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from appatlas import jxa
from appatlas.apps.system_settings import PANES, SystemSettings, pane_names
from appatlas.apps.textedit import TextEdit
from appatlas.verify import NAMES

DONE = {"ok": True, "value": None, "error": None}


class Text(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.provider = TextEdit(base=folder.name)
        self.provider.setup()
        with mock.patch.object(jxa, "call", return_value={**DONE, "value": False}):
            self.name = self.provider.fresh("document")

    def test_documents_are_addressed_by_file_name(self):
        route = {"command": "set", "class": "document", "property": "text"}
        self.assertEqual(jxa.translate(TextEdit.app_id, route, {"object": "a.txt", "value": "v"}),
                         ("set", {"object": [{"class": "document", "name": "a.txt"}],
                                  "property": "text", "value": "v"}))

    def test_a_write_counts_only_once_it_is_in_the_file(self):
        plan = next(p for p in self.provider.scenarios() if p[0] == "set.document.text")
        with mock.patch.object(jxa, "call", return_value=DONE):
            values, check = plan[3](3)
            self.assertFalse(check({}))
            path = self.provider.folder / values["object"]
            path.write_text(values["value"], encoding="utf-8")
            self.assertTrue(check({}))

    def test_expectations_and_guard(self):
        match, oracle = self.provider.expected("document", "text", self.name)
        self.assertEqual(oracle, "filesystem")
        self.assertTrue(match("Nordlicht 1\nKuestenprobe"))
        self.assertFalse(match("Nordlicht 2\nKuestenprobe"))
        self.provider.guard({"object": self.name})
        with self.assertRaises(RuntimeError):
            self.provider.guard({"object": "Notizen.txt"})


class Settings(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for number, pane in enumerate(PANES):
            contents = self.folder / f"{number}.appex" / "Contents"
            (contents / "Resources").mkdir(parents=True)
            (contents / "Info.plist").write_bytes(
                plistlib.dumps({"CFBundleIdentifier": pane}))
            (contents / "Resources/InfoPlist.loctable").write_bytes(
                plistlib.dumps({"de": {"CFBundleDisplayName": f"Bereich {number}"}}))
        self.provider = SystemSettings(extensions=self.folder, language="de")
        self.provider.setup()

    def test_each_run_reads_another_pane(self):
        seen = []
        for suffix in NAMES:
            self.provider.suffix = suffix
            seen.append(self.provider.fresh("pane"))
        self.assertEqual(sorted(seen), sorted(PANES))

    def test_the_name_comes_from_the_extension(self):
        match, oracle = self.provider.expected("pane", "name", PANES[2])
        self.assertEqual(oracle, "filesystem")
        self.assertTrue(match("Bereich 2"))
        self.assertIsNone(self.provider.expected("pane", "id", PANES[2]))
        self.assertEqual(pane_names("fr", self.folder), {})

    def test_only_reading_listed_panes(self):
        self.provider.guard({"object": PANES[0]})
        self.provider.guard({"object": self.provider.missing("pane")})
        for values in ({"object": "com.apple.other"}, {"object": PANES[0], "value": "x"}):
            with self.assertRaises(RuntimeError):
                self.provider.guard(values)
        for name in ("reveal", "authorize"):
            self.assertIn(name, SystemSettings.excluded)


if __name__ == "__main__":
    unittest.main()
