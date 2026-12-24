import json
import unittest
from pathlib import Path

from appatlas import photokit, schema

CARD = json.loads((Path(__file__).resolve().parents[1] / "cards/drafts/photos-photokit/card.json")
                  .read_text("utf-8"))


def action(name):
    return next(a for a in CARD["actions"] if a["id"] == name)


class PhotoKitTests(unittest.TestCase):
    def test_the_draft_card_is_valid_and_offers_no_permission_request(self):
        schema.validate(CARD)
        operations = {a["routes"][0]["operation"] for a in CARD["actions"]}
        self.assertNotIn("request_access", operations)

    def test_a_card_cannot_name_an_asset_or_hide_a_deletion(self):
        for change in ({"params": {"ids": "ABC/L0/001"}}, {"operation": "request_access"}):
            card = json.loads(json.dumps(CARD))
            route = next(a for a in card["actions"] if a["id"] == "delete-assets")["routes"][0]
            route.update(change)
            with self.assertRaises(schema.CardError):
                schema.validate(card)
        card = json.loads(json.dumps(CARD))
        next(a for a in card["actions"] if a["id"] == "delete-assets")["effect"] = "read"
        with self.assertRaises(schema.CardError):
            schema.validate(card)

    def test_values_are_typed_and_single_ids_become_lists(self):
        route = action("delete-assets")["routes"][0]
        self.assertEqual({"ids": ["a"]}, photokit.arguments(route, {"ids": "a"}))
        route = action("set-favorite")["routes"][0]
        self.assertEqual({"id": "a", "favorite": False},
                         photokit.arguments(route, {"id": "a", "favorite": "false"}))
