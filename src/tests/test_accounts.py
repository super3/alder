#!/usr/bin/env python3
"""Tests for accounts.py: classification, labels, balances, ordering."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import src.accounts as accounts
from src.accounts import (acct_balance, acct_label, acct_tail, apply_order,
                          is_cash, is_credit, load_order)
from src.tests.support import SAMPLE_ACCT


class TestLabels(unittest.TestCase):
    def test_acct_label(self):
        self.assertEqual(acct_label(SAMPLE_ACCT), "Mercury Checking")
        care = dict(SAMPLE_ACCT, nickname="Care • 0000")
        self.assertEqual(acct_label(care), "Mercury Care")

    def test_acct_label_falls_back_to_name(self):
        self.assertEqual(acct_label({"name": "Savings"}), "Mercury Savings")

    def test_acct_label_renames_show_verbatim(self):
        renamed = dict(SAMPLE_ACCT, display_name="Sample Card")
        self.assertEqual(acct_label(renamed), "Sample Card")

    def test_acct_tail(self):
        self.assertEqual(acct_tail(SAMPLE_ACCT), "••0000")
        self.assertEqual(acct_tail({}), "")


class TestBalance(unittest.TestCase):
    def test_acct_balance(self):
        credit = {"kind": "credit", "currentBalance": -600.33,
                  "availableBalance": 19600.33}
        self.assertEqual(acct_balance(credit), -600.33)
        no_cur = {"kind": "credit", "currentBalance": None,
                  "availableBalance": 500.0}
        self.assertEqual(acct_balance(no_cur), 500.0)
        cash = {"kind": "checking", "availableBalance": 100.0,
                "currentBalance": 200.0}
        self.assertEqual(acct_balance(cash), 100.0)
        no_avail = {"kind": "checking", "availableBalance": None,
                    "currentBalance": 200.0}
        self.assertEqual(acct_balance(no_avail), 200.0)


class TestOrder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.order_file = Path(self.tmp.name) / ".account_order.json"
        patcher = mock.patch.object(accounts, "ORDER_FILE", self.order_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_file_is_empty_order(self):
        self.assertEqual(load_order(), [])
        self.assertEqual(apply_order([]), [])

    def test_invalid_json_is_empty_order(self):
        self.order_file.write_text("not json")
        self.assertEqual(load_order(), [])

    def test_non_list_is_empty_order(self):
        self.order_file.write_text(json.dumps({"a": 1}))
        self.assertEqual(load_order(), [])

    def test_non_string_entries_are_dropped(self):
        self.order_file.write_text(json.dumps(["a", 3, None, "", "b"]))
        self.assertEqual(load_order(), ["a", "b"])

    def test_listed_accounts_come_first_in_file_order(self):
        a = (dict(SAMPLE_ACCT, id="a"), [])
        b = (dict(SAMPLE_ACCT, id="b"), [])
        c = (dict(SAMPLE_ACCT, id="c"), [])
        self.order_file.write_text(json.dumps(["c", "a"]))
        out = apply_order([a, b, c])
        self.assertEqual([acct["id"] for acct, _ in out], ["c", "a", "b"])

    def test_unlisted_keep_fetch_order(self):
        a = (dict(SAMPLE_ACCT, id="a"), [])
        b = (dict(SAMPLE_ACCT, id="b"), [])
        c = (dict(SAMPLE_ACCT, id="c"), [])
        self.order_file.write_text(json.dumps(["b"]))
        out = apply_order([a, b, c])
        self.assertEqual([acct["id"] for acct, _ in out], ["b", "a", "c"])

    def test_empty_order_file_returns_items_unchanged(self):
        a = (dict(SAMPLE_ACCT, id="a"), [])
        b = (dict(SAMPLE_ACCT, id="b"), [])
        self.order_file.write_text("[]")
        self.assertEqual(apply_order([a, b]), [a, b])

    def test_unknown_id_in_order_is_harmless(self):
        a = (dict(SAMPLE_ACCT, id="a"), [])
        self.order_file.write_text(json.dumps(["nope"]))
        self.assertEqual(apply_order([a]), [a])


class TestClassification(unittest.TestCase):
    def test_is_cash(self):
        self.assertTrue(is_cash({"kind": "checking"}))
        self.assertTrue(is_cash({"kind": "depository"}))
        self.assertTrue(is_cash({"kind": "savings"}))
        self.assertFalse(is_cash({"kind": "loan"}))
        self.assertFalse(is_cash({"kind": "investment"}))
        self.assertFalse(is_cash({"kind": "credit"}))

    def test_is_credit(self):
        self.assertTrue(is_credit({"kind": "credit"}))
        self.assertTrue(is_credit({"type": "credit card"}))
        self.assertFalse(is_credit({"kind": "checking"}))


if __name__ == "__main__":
    unittest.main()
