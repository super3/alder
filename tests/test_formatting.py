#!/usr/bin/env python3
"""Tests for formatting.py: money and date rendering."""

import time
import unittest

from alder import terminal
from alder.formatting import age_color, age_secs, date_str, fmt_bal, parse_dt
from tests.support import datetime_year


class TestFmtBal(unittest.TestCase):
    def test_sign_before_dollar(self):
        self.assertEqual(fmt_bal(-600.33), "-$600.33")
        self.assertEqual(fmt_bal(9752.81), "$9,752.81")
        self.assertEqual(fmt_bal(0), "$0.00")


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

    def test_age_color_buckets(self):
        now = time.time()
        self.assertEqual(
            age_color(time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                    time.gmtime(now - 60))),
            terminal.GREEN)
        self.assertEqual(
            age_color(time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                    time.gmtime(now - 3 * 86400))),
            terminal.YELLOW)
        self.assertEqual(
            age_color(time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                    time.gmtime(now - 30 * 86400))),
            terminal.RED)

    def test_age_secs_invalid_returns_none(self):
        self.assertIsNone(age_secs("garbage"))

    def test_age_color_invalid_is_grey(self):
        self.assertEqual(age_color("garbage"), terminal.GREY)


if __name__ == "__main__":
    unittest.main()
