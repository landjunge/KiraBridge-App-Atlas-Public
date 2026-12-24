import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

from appatlas import execpath, migrate, runners, schema, status, verify

ROOT = Path(__file__).resolve().parents[1]


def cp():
    folder = ROOT / "cards/macos/cp"
    card = json.loads((folder / "card.json").read_text(encoding="utf-8"))
    plans = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    if card["format"] == schema.FORMAT:
        card = {**card, "format": schema.FORMAT_2,
                "actions": [migrate.action_2("cp", a, plans[a["id"]]) for a in card["actions"]]}
    return schema.validate(card), plans


class StandardTests(unittest.TestCase):
    def test_overwriting_must_be_declared(self):
        card, _ = cp()
        rules = {a["id"]: a["on_existing"] for a in card["actions"]}
        self.assertEqual(("fail", "replace"), (rules["copy-file"], rules["overwrite-file"]))
        action = card["actions"][0]
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "old"
            old.write_text("keep")
            with self.assertRaises(runners.Blocked):
                runners.check_values(card, action["routes"][0],
                                     {"source": str(old), "target": str(old)})

    def test_cases_differ_between_runs(self):
        card, plans = cp()
        action = card["actions"][0]
        cases = [verify.renamed(action, plans[action["id"]]["positive"], n) for n in range(5)]
        self.assertEqual(5, len({schema.digest(c) for c in cases}))
        self.assertTrue(all(c["values"]["source"] in c["files"] for c in cases))

    def test_receipt_is_void_when_the_execution_path_changes(self):
        card, _ = cp()
        action = card["actions"][0]
        route = action["routes"][0]
        host = {"build": "b", "arch": "x86_64", "locale": "de"}
        proof = {"format": "kb-receipt/1", "mode": "native", "host": host, "runs": 5, "passed": 5,
                 "digest": schema.action_digest(card, action, route), "variants": 5,
                 "cases": dict.fromkeys(status.REQUIRED, "pass"),
                 "path": execpath.fingerprint("cli")}
        self.assertTrue(status.passes(proof, card, action, route, host, "native"))
        for change in ({"path": "0" * 64}, {"variants": 1}):
            self.assertFalse(status.passes({**proof, **change}, card, action, route, host,
                                           "native"))

    def test_ranges_need_integers_and_kinds_need_files(self):
        card, _ = cp()
        broken = copy.deepcopy(card)
        del broken["actions"][0]["params"]["source"]["kind"]
        with self.assertRaises(schema.CardError):
            schema.validate(broken)


if __name__ == "__main__":
    sys.exit(unittest.main())
