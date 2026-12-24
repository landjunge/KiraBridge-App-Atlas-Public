import bz2
import gzip
import io
import json
import plistlib
import tempfile
import unittest
import zipfile
from pathlib import Path

from appatlas import schema
from appatlas.oracles import ORACLES
from appatlas.tools import TOOLS
from appatlas.tools import files as registry

CARDS = Path(__file__).resolve().parents[1] / "cards" / "macos"


def zipped(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return out.getvalue()


class FileOracles(unittest.TestCase):
    def judge(self, data, expect):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out"
            path.write_bytes(data)
            return ORACLES[expect["is"]](path, expect, Path(tmp))

    def test_right_and_wrong_results(self):
        for expect, good, bad in [
            ({"is": "gzip_of", "text": "a"}, gzip.compress(b"a"), gzip.compress(b"b")),
            ({"is": "bzip2_of", "text": "a", "level": 9}, bz2.compress(b"a"),
             bz2.compress(b"a", 1)),
            ({"is": "zip_of", "members": {"x": "a"}}, zipped({"x": "a"}),
             zipped({"x": "a", "y": "b"})),
            ({"is": "base64_of", "text": "abc"}, b"YWJj\n", b"YWJk\n"),
            ({"is": "plist_of", "format": "xml", "value": {"n": 1}},
             plistlib.dumps({"n": 1}), plistlib.dumps({"n": True})),
            ({"is": "bytes", "text": "ü", "encoding": "latin-1"}, b"\xfc", "ü".encode()),
        ]:
            with self.subTest(expect["is"]):
                self.assertTrue(self.judge(good, expect))
                self.assertFalse(self.judge(bad, expect))

    def test_unreadable_output_fails_instead_of_raising(self):
        for expect in [{"is": "gzip_of", "text": "a"}, {"is": "zip_of", "members": {}},
                       {"is": "cpio_of", "members": {}},
                       {"is": "plist_of", "format": "xml", "value": {}},
                       {"is": "plist_of", "format": "json", "value": {}}]:
            with self.subTest(expect["is"]):
                self.assertFalse(self.judge(b"<?xml <", expect))


class FileCards(unittest.TestCase):
    def test_tools_that_run_programs_are_not_registered(self):
        self.assertFalse({"zip", "tar", "xattr"} & set(TOOLS["macos"]))

    def test_cards_are_valid_and_every_action_has_both_cases(self):
        for tool in registry.TOOLS["macos"]:
            with self.subTest(tool):
                card = json.loads((CARDS / tool / "card.json").read_text(encoding="utf-8"))
                plans = json.loads((CARDS / tool / "plan.json").read_text(encoding="utf-8"))
                schema.validate(card)
                self.assertEqual({a["id"] for a in card["actions"]}, set(plans))
                for action in card["actions"]:
                    self.assertEqual({r["tool"] for r in action["routes"]}, {tool})
                    self.assertTrue(plans[action["id"]]["negative"]["refused"])


if __name__ == "__main__":
    unittest.main()
