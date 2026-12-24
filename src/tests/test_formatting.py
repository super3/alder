#!/usr/bin/env python3
"""Tests for formatting.py: money and date rendering."""

import unittest

from src.formatting import date_str, fmt_bal, fmt_signed, parse_dt
from src.tests.support import datetime_year


class TestFmtBal(unittest.TestCase):
    def test_sign_before_dollar(self):
        self.assertEqual(fmt_bal(-600.33), "-$600.33")
        self.assertEqual(fmt_bal(9752.81), "$9,752.81")
        self.assertEqual(fmt_bal(0), "$0.00")


class TestFmtSigned(unittest.TestCase):
    def test_always_signed_no_currency_mark(self):
        self.assertEqual(fmt_signed(-580.72), "-580.72")
        self.assertEqual(fmt_signed(10000.0), "+10,000.00")
        self.assertEqual(fmt_signed(0), "+0.00")


class TestDates(unittest.TestCase):
    def test_parse_dt(self):
        self.assertIsNotNone(parse_dt("2026-12-01T12:00:00Z"))
        self.assertIsNone(parse_dt("garbage"))
        self.assertIsNone(parse_dt(None))

    def test_date_str_includes_year(self):
        iso = f"{datetime_year()}-03-15T10:00:00Z"
        self.assertEqual(date_str(iso), f"Mar 15, {datetime_year()}")

    def test_date_str_other_year(self):
        self.assertEqual(date_str("2020-03-15T10:00:00Z"),
                         "Mar 15, 2020")

    def test_date_str_invalid(self):
        self.assertEqual(date_str("nope"), "?")


if __name__ == "__main__":
    unittest.main()
