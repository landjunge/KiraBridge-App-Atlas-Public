import json
import os
import tempfile
import unittest
from pathlib import Path

from appatlas import schema
from appatlas.flags import STRICT
from appatlas.oracles import ORACLES
from appatlas.tools import inspect as registry

CARDS = Path(__file__).resolve().parents[1] / "cards" / "macos"


def load(tool, name):
    return json.loads((CARDS / tool / f"{name}.json").read_text(encoding="utf-8"))


class InspectCards(unittest.TestCase):
    def test_cards_are_valid_and_every_action_has_both_cases(self):
        for tool in registry.TOOLS["macos"]:
            with self.subTest(tool):
                card, plans = schema.validate(load(tool, "card")), load(tool, "plan")
                self.assertEqual({a["id"] for a in card["actions"]}, set(plans))
                self.assertIn(tool, STRICT)
                for action in card["actions"]:
                    self.assertEqual({r["tool"] for r in action["routes"]}, {tool})
                    self.assertTrue(plans[action["id"]]["negative"]["refused"])

    def test_unreviewed_switches_and_missing_guards_are_refused(self):
        for tool, args in (("sort", ["-o", "{source}"]), ("tail", ["-f", "{source}"]),
                           ("grep", ["-i", "{source}"]), ("xmllint", ["--format", "{source}"]),
                           ("xmllint", ["--nonet", "--c14n", "{source}"])):
            with self.subTest(tool=tool, args=args):
                card = load(tool, "card")
                card["actions"] = card["actions"][:1]
                action = card["actions"][0]
                action["params"] = {n: action["params"][n] for n in ("source", "target")}
                action["routes"][0]["args"] = args
                with self.assertRaises(schema.CardError):
                    schema.validate(card)

    @unittest.skipUnless(hasattr(os.stat_result, "st_blocks"), "needs allocated block counts")
    def test_disk_usage_oracle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "d").mkdir()
            (root / "d" / "a").write_bytes(b"x" * 9000)
            blocks = sum(os.lstat(p).st_blocks for p in (root / "d", root / "d" / "a"))
            expect = {"is": "du_of", "source": "d", "unit": 512}
            out = root / "out"
            out.write_text(f"{blocks}\t{root / 'd'}\n", newline="\n")
            self.assertTrue(ORACLES["du_of"](out, expect, root))
            out.write_text(f"{blocks + 1}\t{root / 'd'}\n", newline="\n")
            self.assertFalse(ORACLES["du_of"](out, expect, root))


if __name__ == "__main__":
    unittest.main()
