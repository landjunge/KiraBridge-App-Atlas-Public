import copy
import json
import unittest
from pathlib import Path

from appatlas import schema

CARD = json.loads((Path(__file__).resolve().parents[1] / "cards/macos/uniq/card.json")
                  .read_text("utf-8"))


class UniqGuardTests(unittest.TestCase):
    def test_a_card_cannot_give_uniq_a_second_file_to_write_to(self):
        card = copy.deepcopy(CARD)
        action = card["actions"][0]
        action["params"]["second"] = {"type": "input_file", "kind": "file"}
        action["routes"][0]["args"].append("{second}")
        schema.validate(CARD)
        with self.assertRaisesRegex(schema.CardError, "one file operand"):
            schema.validate(card)
