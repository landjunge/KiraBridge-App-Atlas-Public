import json
import unittest
from pathlib import Path

from appatlas import package, search

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist/macos"


class SearchFileTests(unittest.TestCase):
    """The companion files KiraBridge searches: current, bound to the cards, complete."""

    def test_files_are_current(self):
        wanted = search.files(DIST, ROOT / "cards")
        found = {p.name: p.read_bytes() for p in (DIST / "search").glob("*.json")}
        self.assertEqual(wanted, found, "run: python -m appatlas.search")

    def test_every_action_is_named_bound_and_only_shows_proven_examples(self):
        titles = []
        for path in DIST.glob("*.kbcard"):
            item = package.read(path)
            entry = json.loads((DIST / "search" / f"{path.stem}.json").read_text("utf-8"))
            self.assertEqual(item["sha256"], entry["card"]["package_sha256"])
            receipts = {r["action"]: r for r in item["receipts"]}
            self.assertEqual(set(receipts), {a["id"] for a in entry["actions"]})
            for action in entry["actions"]:
                self.assertEqual(receipts[action["id"]]["digest"], action["digest"], action["id"])
                for language in ("de", "en"):
                    self.assertTrue(action["description"][language])
                    self.assertTrue(action["keywords"][language])
                    titles.append((language, action["title"][language]))
                for example in action["examples"]:
                    self.assertEqual(receipts[action["id"]]["plan_sha256"],
                                     example["plan_sha256"])
        self.assertEqual(len(titles), len(set(titles)))
        shown = {w for language, title in titles if language == "de" for w in title.split()}
        self.assertFalse(shown & set(search.UMLAUTS))
