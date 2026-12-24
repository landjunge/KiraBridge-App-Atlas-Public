import copy
import json
import tempfile
import unittest
from pathlib import Path

from appatlas import runners, schema

ROOT = Path(__file__).resolve().parents[1]


def card(name):
    return json.loads((ROOT / "cards/macos" / name / "card.json").read_text(encoding="utf-8"))


class GuardTests(unittest.TestCase):
    def rejected(self, name, args):
        changed = copy.deepcopy(card(name))
        changed["actions"][0]["routes"][0]["args"] = args
        with self.assertRaises(schema.CardError):
            schema.validate(changed)

    def test_unreviewed_and_missing_switches_are_rejected(self):
        for args in (["-j", "x"], ["--js", "x"]):
            self.rejected("sips", args)
        self.rejected("say", ["-n", "host", "-o", "x"])
        self.rejected("say", ["hallo"])

    def test_values_cannot_become_switches(self):
        route = {"kind": "cli", "tool": "say", "args": ["-o", "{target}", "{text}"]}
        with self.assertRaises(runners.Blocked):
            runners.check_values({"actions": []}, route, {"target": "/x", "text": "-f/etc/hosts"})

    @unittest.skipIf(__import__("sys").platform == "win32", "needs symlinks")
    def test_target_with_symlink_is_refused(self):
        route = {"kind": "cli", "tool": "ditto", "args": ["{target}"]}
        owner = {"actions": [{"routes": [route], "params": {"target": {"type": "output_file"}}}]}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "out").symlink_to(Path(folder).parent)
            with self.assertRaises(runners.Blocked):
                runners.check_values(owner, route, {"target": folder})
