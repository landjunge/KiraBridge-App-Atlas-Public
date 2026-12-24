import json
import tempfile
import unittest
from pathlib import Path

from appatlas import robot, status


class OnceTests(unittest.TestCase):
    def test_one_run_ranks_below_five_and_above_none(self):
        order = status.ORDER.index
        self.assertLess(order("unverified"), order("tested_once"))
        self.assertLess(order("tested_once"), order("reported"))

    def test_checkpoint_keeps_the_evidence_on_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            robot.checkpoint(Path(folder), {"id": "c"}, [{"action": "a"}])
            kept = json.loads((Path(folder) / "partial.json").read_text("utf-8"))
        self.assertEqual([{"action": "a"}], kept["receipts"])
