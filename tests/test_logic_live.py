"""The live Logic adapter without Logic: preview first, one write, unknown stays unknown."""

import unittest
from unittest import mock

from appatlas import logic_adapter, logic_live
from appatlas.jxa import Blocked

ROUTE = {"adapter": logic_adapter.ADAPTER, "operation": "set_strip",
         "params": dict.fromkeys(("project", "strip", "name", "control", "value"))}
VALUES = {"project": "p", "strip": 1, "name": "n", "control": "mute", "value": 1}


class LiveAdapter(unittest.TestCase):
    def run_with(self, effect):
        with mock.patch.object(logic_adapter.logic_write, "strip", side_effect=effect) as call:
            return call, logic_adapter.run(ROUTE, VALUES)

    def test_refused_preview_writes_nothing(self):
        call, reply = self.run_with(logic_live.LogicError("strip_does_not_match"))
        self.assertEqual((call.call_count, reply["error"]), (1, "strip_does_not_match"))

    def test_value_not_reached_is_not_accepted(self):
        call, reply = self.run_with([{}, {"reached": False}])
        self.assertEqual((call.call_count, reply["accepted"], reply["error"]),
                         (2, False, "value_not_reached"))

    def test_error_after_writing_stays_unknown(self):
        with self.assertRaises(logic_adapter.Uncertain):
            self.run_with([{}, logic_live.LogicError("mixer_not_open")])

    def test_muted_and_soloed_headers_are_tracks(self):
        for text, name in (("Spur 10 „Studio Trumpet 1“, stumm", "Studio Trumpet 1"),
                           ("Spur 2 „A“, B“, stumm, Solo", "A“, B"),
                           ("Spur 3 „Kick“", "Kick")):
            self.assertEqual(logic_live.HEADER.fullmatch(text).group(2), name)

    def test_other_parameters_are_refused(self):
        with self.assertRaises(Blocked):
            logic_adapter.run({**ROUTE, "params": {"project": None}}, VALUES)


if __name__ == "__main__":
    unittest.main()
