"""Xcode: translation, oracle and guard. No app is started or called."""

import tempfile
import unittest
from unittest import mock

from appatlas import jxa
from appatlas.apps import xcode
from appatlas.apps.xcode import Xcode

DONE = {"ok": True, "value": True, "error": None}


class Sources(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.provider = Xcode(base=folder.name, start=False)
        self.provider.setup()

    def fresh(self):
        with mock.patch.object(jxa, "call", return_value=DONE):
            return self.provider.fresh("source document")

    def test_documents_are_addressed_by_file_name(self):
        route = {"command": "get", "class": "source document", "property": "text"}
        self.assertEqual(jxa.translate(Xcode.app_id, route, {"object": "a.txt"}),
                         ("get", {"object": [{"class": "source document", "name": "a.txt"}],
                                  "property": "text"}))
        with self.assertRaises(jxa.Blocked):
            jxa.translate(Xcode.app_id, {"command": "make", "class": "source document"},
                          {"object": "a.txt"})

    def test_expectations_and_guard(self):
        name = self.fresh()
        self.assertTrue(self.provider.expected(None, "text", name)[0](
            "Nordlicht 1\nKuestenprobe\n"))
        with self.assertRaises(RuntimeError):
            self.provider.guard({"object": "main.swift"})
        self.assertNotIn("set.source-document.text", [p[0] for p in self.provider.scenarios()])

    def test_a_closed_xcode_is_not_started_again(self):
        self.provider.pid = 4
        with mock.patch.object(xcode.os, "kill", side_effect=ProcessLookupError), \
                mock.patch.object(jxa, "call") as called:
            with self.assertRaises(RuntimeError):
                self.provider.open(self.provider.control)
            called.assert_not_called()

    def test_a_running_xcode_is_left_alone(self):
        with mock.patch.object(xcode, "running", return_value=True), \
                mock.patch.object(xcode.subprocess, "run") as started:
            with self.assertRaises(RuntimeError):
                self.provider.start()
            started.assert_not_called()

    def test_nothing_is_executed(self):
        for name in ("build", "run", "test", "clean", "debug"):
            self.assertIn(name, Xcode.excluded)


if __name__ == "__main__":
    unittest.main()
