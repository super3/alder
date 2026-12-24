#!/usr/bin/env python3
"""Tests for properties.py: the hand-entered real-estate list."""

import contextlib
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from src import properties


class TestProperties(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / ".properties.json"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(properties,
                                                   "PROPERTIES_FILE",
                                                   self.file))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_missing_file_returns_empty(self):
        self.assertEqual(properties.load(), [])

    def test_corrupt_file_returns_empty(self):
        self.file.write_text("{oops")
        self.assertEqual(properties.load(), [])

    def test_non_list_returns_empty(self):
        self.file.write_text('{"address": "1 Main St"}')
        self.assertEqual(properties.load(), [])

    def test_loads_entries_and_skips_addressless(self):
        self.file.write_text('[{"address": "1 Main St"},'
                             ' {"address": ""}, {"note": "no address"},'
                             ' "not even a dict"]')
        self.assertEqual(properties.load(), [{"address": "1 Main St"}])

    def test_patterns_survive_load(self):
        self.file.write_text('[{"address": "1 Main St",'
                             ' "patterns": ["Sample Heights HOA"]}]')
        self.assertEqual(
            properties.load(),
            [{"address": "1 Main St", "patterns": ["Sample Heights HOA"]}])


class TestMatchProperty(unittest.TestCase):
    PROP = {"address": "1 Sample St",
            "patterns": ["Sample Heights HOA", r"HOA \d+"]}

    def test_matches_case_insensitively(self):
        self.assertTrue(properties.match_property(
            "SAMPLE HEIGHTS HOA S L1549143 261222", self.PROP))

    def test_matches_any_pattern(self):
        self.assertTrue(properties.match_property("HOA 1234", self.PROP))

    def test_no_match(self):
        self.assertFalse(properties.match_property("Sample Store", self.PROP))

    def test_property_without_patterns_never_matches(self):
        self.assertFalse(properties.match_property("Sample Heights HOA",
                                                   {"address": "1 Sample St"}))

    def test_invalid_pattern_is_skipped(self):
        prop = {"address": "1 Sample St", "patterns": ["([unclosed", "Sample Store"]}
        self.assertTrue(properties.match_property("SAMPLE STORE", prop))

    def test_non_string_patterns_ignored(self):
        prop = {"address": "1 Sample St", "patterns": [None, 42, "Sample Pay"]}
        self.assertTrue(properties.match_property("SAMPLE PAY TO SAMPLE PERSON", prop))

    def test_empty_or_missing_description(self):
        self.assertFalse(properties.match_property("", self.PROP))
        self.assertFalse(properties.match_property(None, self.PROP))


class TestMatchedTxns(unittest.TestCase):
    PROP = {"address": "1 Sample St", "patterns": ["Sample Heights HOA"]}

    def test_matches_across_accounts_newest_first(self):
        old_acct = {"id": "a1", "nickname": "Old"}
        new_acct = {"id": "a2", "nickname": "New"}
        data = [
            (old_acct, [{"postedAt": "2026-10-28", "amount": -400.0,
                         "bankDescription": "Sample Heights HOA S"}]),
            (new_acct, [
                {"postedAt": "2026-12-23", "amount": -5.0,
                 "bankDescription": "Sample Store"},
                {"postedAt": "2026-12-22", "amount": -449.13,
                 "description": "sample heights hoa south"},
            ]),
        ]
        out = properties.matched_txns(self.PROP, data)
        # newest first; the cleaned description matches too, Sample Store excluded
        self.assertEqual([t["postedAt"] for _, t, _ in out],
                         ["2026-12-22", "2026-10-28"])
        self.assertIs(out[0][0], new_acct)
        # bare string patterns carry no category
        self.assertEqual([c for _, _, c in out], [None, None])

    def test_no_matches_returns_empty(self):
        data = [({"id": "a"}, [{"postedAt": "2026-01-01",
                                "bankDescription": "Sample Store"}])]
        self.assertEqual(properties.matched_txns(self.PROP, data), [])

    def test_pattern_object_carries_category(self):
        prop = {"address": "1 Sample St",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        data = [({"id": "a"}, [{"postedAt": "2026-12-23", "amount": -449.13,
                                "bankDescription": "Sample Heights HOA S L154"}])]
        out = properties.matched_txns(prop, data)
        self.assertEqual(out[0][2], "HOA fee")

    def test_mixed_patterns_normalize(self):
        prop = {"address": "1 Sample St",
                "patterns": ["Sample Store",
                             {"match": "Sample Pay", "category": "Transfers"},
                             {"category": "orphan"},   # no match: skipped
                             42, None,                  # not patterns
                             {"match": 7}]}
        self.assertEqual(properties._patterns(prop),
                         [("Sample Store", None), ("Sample Pay", "Transfers")])


class TestMatchedCategory(unittest.TestCase):
    PROP = {"address": "1 Sample St",
            "patterns": [{"match": "Sample Heights HOA", "category": "HOA fee"},
                         {"match": "State Farm"}]}

    def test_returns_the_matching_patterns_category(self):
        self.assertEqual(
            properties.matched_category("SAMPLE HEIGHTS HOA S", self.PROP),
            "HOA fee")

    def test_uncategorized_pattern_returns_none(self):
        self.assertIsNone(
            properties.matched_category("STATE FARM INSURANCE", self.PROP))

    def test_no_match_returns_none(self):
        self.assertIsNone(properties.matched_category("Sample Store", self.PROP))


class TestMonthlyBalance(unittest.TestCase):
    PROP = {"address": "1 Sample St",
            "patterns": [{"match": "Sample Heights HOA", "category": "HOA fee"}]}

    def test_owner_occupied_reads_negative(self):
        # HOA paid monthly: the average nets out to the monthly cost.
        # The Sample Store row starts coverage on the 1st so no month is partial.
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-01", "amount": -12.0,
             "bankDescription": "Sample Store"},
            {"postedAt": "2026-10-05", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
            {"postedAt": "2026-11-05", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
            {"postedAt": "2026-12-05", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertAlmostEqual(properties.monthly_balance(self.PROP, data),
                               -449.13)

    def test_rental_reads_positive(self):
        prop = {"address": "1 Sample St",
                "patterns": [{"match": "Sample Rent", "category": "Rent"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-01", "amount": -12.0,
             "bankDescription": "Sample Store"},
            {"postedAt": "2026-11-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-12-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), 2799.0)

    def test_averages_over_months_with_activity(self):
        prop = {"address": "1 Sample St", "patterns": ["Sample Rent"]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-01", "amount": -12.0,
             "bankDescription": "Sample Store"},
            {"postedAt": "2026-10-05", "amount": 2000.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-11-05", "amount": 1000.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), 1500.0)

    def test_no_match_returns_none(self):
        data = [({"id": "a"}, [{"postedAt": "2026-10-05", "amount": 100.0,
                                "bankDescription": "Sample Store"}])]
        self.assertIsNone(properties.monthly_balance(self.PROP, data))

    def test_matched_but_undated_returns_none(self):
        # matches exist but carry no postedAt/createdAt: there is no month
        # to average over, so no figure is shown rather than a wrong one
        data = [({"id": "a"}, [
            {"amount": -449.13, "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertIsNone(properties.monthly_balance(self.PROP, data))

    def test_partial_first_month_is_excluded(self):
        # coverage starts Sep 28, mid-month: September is partial and its
        # bill must not dilute the average of the complete months
        prop = {"address": "1 Sample St",
                "patterns": [{"match": "Sample Power",
                              "category": "Utilities"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-09-28", "amount": -300.0,
             "bankDescription": "Sample Power"},
            {"postedAt": "2026-10-05", "amount": -100.0,
             "bankDescription": "Sample Power"},
            {"postedAt": "2026-11-05", "amount": -100.0,
             "bankDescription": "Sample Power"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), -100.0)

    def test_current_month_is_excluded(self):
        # the month in flight is not complete: only last month counts,
        # whatever this month's partial activity looks like so far
        today = date.today()
        prev_first = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        prop = {"address": "1 Sample St",
                "patterns": [{"match": "Sample Rent", "category": "Rent"}]}
        data = [({"id": "a"}, [
            {"postedAt": prev_first.isoformat(), "amount": -12.0,
             "bankDescription": "Sample Store"},   # coverage on the 1st
            {"postedAt": (prev_first + timedelta(days=3)).isoformat(),
             "amount": -100.0, "bankDescription": "Sample Rent"},
            {"postedAt": today.isoformat(), "amount": -999.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), -100.0)

    def test_only_incomplete_months_returns_none(self):
        # the single match sits in the partial first month: nothing
        # complete to average, so no figure rather than a wrong one
        prop = {"address": "1 Sample St", "patterns": ["Sample Rent"]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-09-15", "amount": 500.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertIsNone(properties.monthly_balance(prop, data))

    def test_coverage_on_the_first_keeps_that_month(self):
        # coverage beginning on the 1st means that month is complete
        prop = {"address": "1 Sample St", "patterns": ["Sample Rent"]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-01", "amount": -100.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-11-01", "amount": -200.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), -150.0)


    def test_transition_month_without_rent_is_excluded(self):
        # a rental's month with no rent earned (tenant transition: only
        # a stray utility bill) must not drag the average down — the
        # figure is the net of the months the property actually earned
        # rent in; costs inside an earning month still count
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             {"match": "Sample Power",
                              "category": "Utilities"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-09-01", "amount": -12.0,
             "bankDescription": "Sample Store"},
            {"postedAt": "2026-09-20", "amount": -60.53,
             "bankDescription": "Sample Power"},
            {"postedAt": "2026-10-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-10-05", "amount": -300.0,
             "bankDescription": "Sample Power"},
            {"postedAt": "2026-11-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-11-05", "amount": -300.0,
             "bankDescription": "Sample Power"},
        ])]
        # September earned no rent -> out; October/November net 2499 each
        self.assertEqual(properties.monthly_balance(prop, data), 2499.0)

    def test_rental_with_no_earning_month_returns_none(self):
        # costs only, no rent anywhere yet: no month represents the
        # property's monthly economics, so no figure rather than a
        # misleading cost-only one
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-05", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertIsNone(properties.monthly_balance(prop, data))

    def test_owner_occupied_average_ignores_the_rental_rule(self):
        # the home earns no rent, so it is not a rental: its cost-only
        # months still average (the negative figure is the point)
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-01", "amount": -12.0,
             "bankDescription": "Sample Store"},
            {"postedAt": "2026-10-05", "amount": -200.0,
             "bankDescription": "Sample Heights HOA"},
            {"postedAt": "2026-11-05", "amount": -200.0,
             "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertEqual(properties.monthly_balance(self.PROP, data), -200.0)


class TestRentalTaxTxns(unittest.TestCase):
    PROP = {"address": "1 Sample St", "label": "Rental Property",
            "patterns": [{"match": "Sample Rent",
                          "category": "Rent income"}]}

    def test_income_is_included_with_its_category(self):
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
        ])]
        out = properties.rental_tax_txns([self.PROP], data)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0], {"id": "a"})
        self.assertEqual(out[0][1]["amount"], 2799.0)
        self.assertEqual(out[0][2], "Rent income")

    def test_rental_expenses_are_included(self):
        # the deductible costs offset the rent: an HOA fee matched to a
        # rental shows in the taxes view beside the income, labelled
        # with its pattern's category
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             {"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-12-03", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
        ])]
        out = properties.rental_tax_txns([prop], data)
        by_desc = {t["bankDescription"]: (t["amount"], cat)
                   for _a, t, cat in out}
        self.assertEqual(by_desc["Sample Rent"], (2799.0, "Rent income"))
        self.assertEqual(by_desc["Sample Heights HOA"],
                         (-449.13, "HOA fee"))

    def test_owner_occupied_costs_never_contribute(self):
        # the home's HOA fee is a personal cost, not a deduction: with
        # no income category the property is not a rental
        prop = {"address": "1 Sample St", "label": "Primary home",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertEqual(properties.rental_tax_txns([prop], data), [])

    def test_uncategorized_match_is_excluded(self):
        # a bare pattern carries no category: it can be neither income
        # nor a deductible expense
        prop = {"address": "1 Sample St", "patterns": ["Sample Rent"]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.rental_tax_txns([prop], data), [])

    def test_uncategorized_expense_on_a_rental_is_excluded(self):
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             "Sample Heights HOA"]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-03", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertEqual(properties.rental_tax_txns([prop], data), [])

    def test_no_match_returns_empty(self):
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": 100.0,
             "bankDescription": "Sample Store"},
        ])]
        self.assertEqual(properties.rental_tax_txns([self.PROP], data), [])

    def test_income_word_alone_matches(self):
        # "rent" need not appear: a category that reads as income makes
        # the property a rental and the match taxable
        prop = {"address": "1 Sample St",
                "patterns": [{"match": "Sample Deposit",
                              "category": "Income"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": 500.0,
             "bankDescription": "Sample Deposit"},
        ])]
        self.assertEqual(len(properties.rental_tax_txns([prop], data)), 1)

    def test_current_category_is_not_income(self):
        # word boundary: "Current" holds the letters "rent" but is no
        # income, so the property is not a rental and contributes nothing
        prop = {"address": "1 Sample St",
                "patterns": [{"match": "Sample Transfer",
                              "category": "Current"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": 100.0,
             "bankDescription": "Sample Transfer"},
        ])]
        self.assertEqual(properties.rental_tax_txns([prop], data), [])

    def test_rental_fee_is_not_income(self):
        # the right-hand word boundary too: "Rental fee" is a cost, not
        # rent money coming in
        prop = {"address": "1 Sample St", "label": "Primary home",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "Rental fee"}]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-12-05", "amount": -449.13,
             "bankDescription": "Sample Heights HOA"},
        ])]
        self.assertEqual(properties.rental_tax_txns([prop], data), [])


if __name__ == "__main__":
    unittest.main()