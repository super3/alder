#!/usr/bin/env python3
"""Tests for transactions.py: rows, categories, tax matching."""

import unittest

from alder.terminal import strip
from tests.support import SAMPLE_TXN
from alder.transactions import is_tax_related, txn_category, txn_header, txn_line


class TestTaxMatching(unittest.TestCase):
    def test_matches_category_counterparty_and_note(self):
        self.assertTrue(is_tax_related({"categoryData": {"name": "Taxes"}}))
        self.assertTrue(is_tax_related({"counterpartyName": "IRS"}))
        self.assertTrue(is_tax_related({"note": "estimated tax payment"}))

    def test_non_tax_transactions_do_not_match(self):
        self.assertFalse(is_tax_related(
            {"categoryData": {"name": "Transfer"},
             "counterpartyName": "Wells Fargo"}))


class TestToFromColumn(unittest.TestCase):
    def test_outgoing_shows_to_arrow(self):
        t = {"amount": -580.72,
             "counterpartyName": "Rehab4U Physiotherapy Clinic",
             "counterpartyNickname": "Aunt Vicky's Physiotherapy"}
        line = strip(txn_line(t, desc_w=40))
        self.assertIn("→ Aunt Vicky's Physiotherapy", line)

    def test_incoming_shows_from_arrow(self):
        t = {"amount": 10000.0, "counterpartyName": "SHAWN M WILKINSON"}
        line = strip(txn_line(t, desc_w=40))
        self.assertIn("← SHAWN M WILKINSON", line)

    def test_name_fallback_chain(self):
        # no nickname -> official name; no counterparty -> bank description
        t1 = {"amount": -5.0, "counterpartyName": "Paul Kidd"}
        self.assertIn("→ Paul Kidd", strip(txn_line(t1, desc_w=40)))
        t2 = {"amount": 0.01, "bankDescription": "November interest payment"}
        self.assertIn("← November interest payment",
                      strip(txn_line(t2, desc_w=40)))

    def test_long_names_truncate_to_column(self):
        t = {"amount": -5.0,
             "counterpartyName": "A Very Long Counterparty Name That Goes On"}
        line = strip(txn_line(t, desc_w=20))
        self.assertNotIn("Goes On", line)  # cut at the column width

    def test_header_renamed(self):
        header = strip(txn_header())
        self.assertIn("TO / FROM", header)
        self.assertNotIn("DESCRIPTION", header)


class TestTransactionCategories(unittest.TestCase):
    def test_txn_category_from_category_data(self):
        t = {"categoryData": {"name": "Health & Fitness"}}
        self.assertEqual(txn_category(t), "Health & Fitness")

    def test_txn_category_falls_back(self):
        self.assertEqual(txn_category({"kind": "externalTransfer"}),
                         "externalTransfer")
        self.assertEqual(txn_category({}), "")

    def test_txn_line_includes_category(self):
        t = dict(SAMPLE_TXN, categoryData={"name": "Transfer"})
        line = strip(txn_line(t))
        self.assertIn("Transfer", line)


if __name__ == "__main__":
    unittest.main()
