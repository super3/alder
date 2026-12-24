#!/usr/bin/env python3
"""Tests for transactions.py: rows, categories, tax matching."""

import unittest

from src.terminal import strip
from src.tests.support import SAMPLE_TXN
from src.transactions import (desc_width, is_tax_related, txn_category,
                              txn_header, txn_line)


class TestTaxMatching(unittest.TestCase):
    def test_matches_category_counterparty_and_note(self):
        self.assertTrue(is_tax_related({"categoryData": {"name": "Taxes"}}))
        self.assertTrue(is_tax_related({"counterpartyName": "IRS"}))
        self.assertTrue(is_tax_related({"note": "estimated tax payment"}))

    def test_non_tax_transactions_do_not_match(self):
        self.assertFalse(is_tax_related(
            {"categoryData": {"name": "Transfer"},
             "counterpartyName": "Sample Bank"}))

    def test_substring_false_positives_do_not_match(self):
        # 'taxi' contains 'tax' but is not tax-related
        self.assertFalse(is_tax_related(
            {"counterpartyName": "Yellow Taxi Cab"}))
        # 'first' contains 'irs' but is not tax-related
        self.assertFalse(is_tax_related(
            {"counterpartyName": "FIRST NATIONAL BANK"}))

    def test_word_boundaries_still_match(self):
        self.assertTrue(is_tax_related(
            {"counterpartyName": "TAX COLLECTOR"}))
        self.assertTrue(is_tax_related(
            {"categoryData": {"name": "Taxes"}}))
        self.assertTrue(is_tax_related({"note": "sales tax"}))


class TestToFromColumn(unittest.TestCase):
    def test_outgoing_name_starts_at_column_start(self):
        # no arrow glyph: it pushed the name off the column start, out of
        # alignment with the TO / FROM header; direction is the amount sign
        t = {"amount": -580.72,
             "counterpartyName": "Sample Health Clinic",
             "counterpartyNickname": "Sample Physiotherapy"}
        line = strip(txn_line(t, desc_w=40))
        self.assertIn("Sample Physiotherapy", line)
        self.assertNotIn("→", line)
        self.assertIn("-580.72", line)  # direction lives in the amount

    def test_incoming_name_starts_at_column_start(self):
        t = {"amount": 10000.0, "counterpartyName": "Sample Person"}
        line = strip(txn_line(t, desc_w=40))
        self.assertIn("Sample Person", line)
        self.assertNotIn("←", line)
        self.assertIn("+10,000.00", line)

    def test_name_fallback_chain(self):
        # no nickname -> official name; no counterparty -> bank description
        t1 = {"amount": -5.0, "counterpartyName": "Sample Person"}
        self.assertIn("Sample Person", strip(txn_line(t1, desc_w=40)))
        t2 = {"amount": 0.01, "bankDescription": "November interest payment"}
        self.assertIn("November interest payment",
                      strip(txn_line(t2, desc_w=40)))

    def test_columns_never_touch(self):
        # a description that exactly fills its column still leaves the
        # separator before the category — fields must not merge
        t = {"amount": -5.0, "counterpartyName": "X" * 40}
        line = strip(txn_line(t, desc_w=20))
        self.assertIn("X" * 20 + " ", line)

    def test_linked_rows_carry_the_icon_after_the_name(self):
        # the icon sits just right of the name column and keeps the same
        # width whether set or not, so the columns never drift
        t = {"amount": -5.0, "counterpartyName": "Sample Person",
             "categoryData": {"name": "Testing"}}
        linked = strip(txn_line(t, desc_w=40, linked=True))
        plain = strip(txn_line(t, desc_w=40))
        self.assertIn("⚭", linked)
        self.assertNotIn("⚭", plain)
        # icon comes after the name, before the category
        self.assertLess(linked.index("Sample Person"), linked.index("⚭"))
        self.assertLess(linked.index("⚭"), linked.index("Testing"))
        self.assertEqual(len(linked), len(plain))

    def test_icon_keeps_header_aligned(self):
        t = {"amount": -5.0, "postedAt": "2026-12-01",
             "counterpartyName": "Sample Person",
             "categoryData": {"name": "Testing"}}
        header = strip(txn_header(desc_w=40))
        linked = strip(txn_line(t, desc_w=40, linked=True))
        self.assertEqual(header.index("DATE"), linked.index("Dec 01, 2026"))
        self.assertEqual(header.index("TO / FROM"),
                         linked.index("Sample Person"))
        self.assertEqual(header.index("CATEGORY"), linked.index("Testing"))

    def test_large_amount_stays_aligned(self):
        # a seven-figure wire renders as 13 chars; the amount column must
        # be wide enough that it and the status stay in line with the header
        t = {"amount": -1234567.89, "postedAt": "2026-12-01",
             "counterpartyName": "Sample Wire",
             "categoryData": {"name": "Wire"}, "status": "posted"}
        header = strip(txn_header(desc_w=40))
        row = strip(txn_line(t, desc_w=40))
        self.assertIn("-1,234,567.89", row)  # full amount, not clipped
        self.assertEqual(header.index("STATUS"), row.index("posted"))
        # the amount's right edge lines up with the AMOUNT header's
        self.assertEqual(header.index("AMOUNT") + len("AMOUNT"),
                         row.index("-1,234,567.89") + len("-1,234,567.89"))

    def test_header_and_rows_align(self):
        # every column starts at the same offset in the header and rows
        t = {"amount": -5.0, "postedAt": "2026-12-01",
             "counterpartyName": "Sample Person",
             "categoryData": {"name": "Medical"}}
        header = strip(txn_header(desc_w=40))
        row = strip(txn_line(t, desc_w=40))
        self.assertEqual(header.index("DATE"), row.index("Dec 01, 2026"))
        self.assertEqual(header.index("TO / FROM"), row.index("Sample Person"))
        self.assertEqual(header.index("CATEGORY"), row.index("Medical"))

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

    def test_txn_line_category_override(self):
        # the property view shows the matched pattern's label in place of
        # the transaction's own category
        t = dict(SAMPLE_TXN, categoryData={"name": "Transfer"})
        line = strip(txn_line(t, category="HOA fee"))
        self.assertIn("HOA fee", line)
        self.assertNotIn("Transfer", line)


class TestDescWidth(unittest.TestCase):
    def test_floors_at_sixteen(self):
        self.assertGreaterEqual(desc_width(20), 16)

    def test_widens_with_terminal_width(self):
        self.assertGreater(desc_width(200), desc_width(100))

    def test_leaves_room_for_every_other_column(self):
        # the description must never swallow the other columns: at a
        # realistic width it stays shorter than date+category+amount+status
        w = desc_width(100)
        self.assertLess(w, 100 - 4 - 13 - 22 - 14 - 8 - 2 - 3 - 2 + 1)


if __name__ == "__main__":
    unittest.main()
