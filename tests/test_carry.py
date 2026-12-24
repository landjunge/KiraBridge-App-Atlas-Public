import unittest
from unittest import mock

from appatlas import execpath, status


class CarryTests(unittest.TestCase):
    def test_a_receipt_counts_for_the_code_it_was_carried_to_and_no_other(self):
        receipt = {"path": "old", "carried": {"path": "new"}}
        self.assertTrue(status.covers(receipt, "path", "old"))
        self.assertTrue(status.covers(receipt, "path", "new"))
        self.assertFalse(status.covers(receipt, "path", "other"))

    def test_another_apps_module_does_not_change_the_fingerprint(self):
        execpath.fingerprint.cache_clear()
        with mock.patch.object(execpath, "app_files", return_value=[]):
            plain = execpath.fingerprint("apple_event", "com.apple.finder")
        execpath.fingerprint.cache_clear()
        self.assertEqual(plain, execpath.fingerprint("apple_event", "com.apple.finder"))
