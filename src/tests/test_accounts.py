#!/usr/bin/env python3
"""Tests for accounts.py: classification, labels, balances."""

import unittest

from src.accounts import acct_balance, acct_label, acct_tail, is_cash, is_credit
from src.tests.support import SAMPLE_ACCT


class TestLabels(unittest.TestCase):
    def test_acct_label(self):
        self.assertEqual(acct_label(SAMPLE_ACCT), "Mercury Checking")
        care = dict(SAMPLE_ACCT, nickname="Care • 0000")
        self.assertEqual(acct_label(care), "Mercury Care")

    def test_acct_label_falls_back_to_name(self):
        self.assertEqual(acct_label({"name": "Savings"}), "Mercury Savings")

    def test_acct_label_renames_show_verbatim(self):
        renamed = dict(SAMPLE_ACCT, display_name="Chase Card")
        self.assertEqual(acct_label(renamed), "Chase Card")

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
