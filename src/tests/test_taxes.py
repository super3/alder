#!/usr/bin/env python3
"""Tests for taxes.py: the 2026 rates, the local config, and the estimate."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import taxes


def tmp_config(testcase, **fields):
    """Point taxes.CONFIG_FILE at a temp file holding `fields`.

    With no fields the file simply does not exist: the soft-default
    path. Tests stay hermetic whether or not the developer has a real
    .taxes.json.
    """
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / ".taxes.json"
    if fields:
        path.write_text(json.dumps(fields))
    patcher = mock.patch.object(taxes, "CONFIG_FILE", path)
    patcher.start()
    testcase.addCleanup(patcher.stop)
    return path


class TestFederalTax(unittest.TestCase):
    """Bracket math pinned against Rev. Proc. 2025-32's own figures:
    each bracket boundary lands exactly on the table's base amounts."""

    def setUp(self):
        tmp_config(self)

    def test_single_bracket_boundaries(self):
        self.assertAlmostEqual(taxes.federal_tax(12400, "single"), 1240.0)
        self.assertAlmostEqual(taxes.federal_tax(50400, "single"), 5800.0)
        self.assertAlmostEqual(taxes.federal_tax(105700, "single"), 17966.0)
        # mid-bracket: 24% of the excess over 105,700
        self.assertAlmostEqual(taxes.federal_tax(201775, "single"),
                               17966.0 + 0.24 * (201775 - 105700))

    def test_married_filing_jointly_boundaries(self):
        self.assertAlmostEqual(taxes.federal_tax(24800,
                                                 "married_filing_jointly"),
                               2480.0)
        self.assertAlmostEqual(taxes.federal_tax(100800,
                                                 "married_filing_jointly"),
                               11600.0)

    def test_head_of_household_boundaries(self):
        self.assertAlmostEqual(taxes.federal_tax(17700,
                                                 "head_of_household"),
                               1770.0)
        self.assertAlmostEqual(taxes.federal_tax(67450,
                                                 "head_of_household"),
                               7740.0)

    def test_married_filing_separately_top_bracket(self):
        # MFS shares single's lower brackets but tops out earlier
        self.assertAlmostEqual(
            taxes.federal_tax(384350, "married_filing_separately"),
            58448.0 + 0.35 * (384350 - 256225))

    def test_zero_and_negative_are_zero(self):
        self.assertEqual(taxes.federal_tax(0), 0.0)
        self.assertEqual(taxes.federal_tax(-5000), 0.0)

    def test_top_bracket_reaches_the_final_rate(self):
        self.assertAlmostEqual(taxes.federal_tax(1000000, "single"),
                               192979.25 + 0.37 * (1000000 - 640600))


class TestStandardDeductions(unittest.TestCase):
    def test_2026_amounts(self):
        self.assertEqual(taxes.STANDARD_DEDUCTIONS["single"], 16100)
        self.assertEqual(taxes.STANDARD_DEDUCTIONS["married_filing_jointly"],
                         32200)
        self.assertEqual(taxes.STANDARD_DEDUCTIONS["head_of_household"],
                         24150)
        self.assertEqual(
            taxes.STANDARD_DEDUCTIONS["married_filing_separately"], 16100)


class TestConfig(unittest.TestCase):
    def test_missing_file_defaults_to_single_and_no_other_income(self):
        tmp_config(self)
        self.assertEqual(taxes.filing_status(), "single")
        self.assertEqual(taxes.other_income(), 0.0)

    def test_config_file_is_read(self):
        tmp_config(self, filing_status="married_filing_jointly",
                   other_income=65000)
        self.assertEqual(taxes.filing_status(), "married_filing_jointly")
        self.assertEqual(taxes.other_income(), 65000.0)

    def test_invalid_values_fall_back(self):
        tmp_config(self, filing_status="joint", other_income=-5)
        self.assertEqual(taxes.filing_status(), "single")
        self.assertEqual(taxes.other_income(), 0.0)

    def test_non_numeric_other_income_falls_back(self):
        tmp_config(self, other_income="lots")
        self.assertEqual(taxes.other_income(), 0.0)


class TestEstimate(unittest.TestCase):
    def test_income_below_deductions_is_tax_free(self):
        tmp_config(self)
        est = taxes.estimate(10000.0)
        self.assertEqual(est["taxable"], 0.0)
        self.assertEqual(est["federal"], 0.0)
        self.assertEqual(est["georgia"], 0.0)
        self.assertEqual(est["total"], 0.0)

    def test_math_uses_both_standard_deductions(self):
        tmp_config(self)
        income = 66500.0
        est = taxes.estimate(income)
        self.assertEqual(est["taxable"],
                         income - taxes.STANDARD_DEDUCTIONS["single"])
        expected_fed = taxes.federal_tax(est["taxable"], "single")
        expected_ga = (income - taxes.GEORGIA_STANDARD_DEDUCTION) \
            * taxes.GEORGIA_FLAT_RATE
        self.assertAlmostEqual(est["federal"], expected_fed)
        self.assertAlmostEqual(est["georgia"], expected_ga)
        self.assertAlmostEqual(est["total"], expected_fed + expected_ga)

    def test_other_income_joins_the_estimate_base(self):
        # the declared non-rental income lands on top of the rental net
        tmp_config(self, other_income=50000.0)
        est = taxes.estimate(10000.0)
        self.assertEqual(est["income"], 60000.0)
        taxable = 60000.0 - taxes.STANDARD_DEDUCTIONS["single"]
        self.assertAlmostEqual(est["federal"],
                               taxes.federal_tax(taxable, "single"))

    def test_configured_filing_status_changes_the_math(self):
        tmp_config(self, filing_status="married_filing_jointly")
        est = taxes.estimate(60000.0)
        self.assertEqual(est["taxable"],
                         60000.0 - taxes.STANDARD_DEDUCTIONS[
                             "married_filing_jointly"])


if __name__ == "__main__":
    unittest.main()