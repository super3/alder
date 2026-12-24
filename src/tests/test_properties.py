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


    def test_transition_month_cost_counts_under_its_category(self):
        # the dashboard figure is the steady-state net — the same
        # per-category rates the breakdown shows: the transition month's
        # one-off utility counts under OTHER, averaged over the months
        # the utility was active in, without diluting the rent rate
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
        # RENT 2799/mo; OTHER (60.53 + 300 + 300) over its 3 active months
        self.assertAlmostEqual(
            properties.monthly_balance(prop, data),
            2799.0 - 660.53 / 3, places=2)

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


class TestCategoryBreakdown(unittest.TestCase):
    PROP = {"address": "1 Sample St", "label": "Rental Property",
            "patterns": [{"match": "Sample Rent", "category": "Rent income"},
                         {"match": "Sample Heights HOA", "category": "HOA fee"},
                         {"match": "Sample Tax", "category": "Property tax",
                          "period": "annual"},
                         {"match": "Sample Insure",
                          "category": "Landlord insurance"},
                         {"match": "Sample Repair",
                          "category": "Maintenance"},
                         {"match": "Sample Power", "category": "Utilities"},
                         "Sample Misc"]}

    def _data(self, rows):
        # an unmatched row on the 1st anchors coverage so no month is
        # treated as partial
        return [({"id": "a"},
                 [{"postedAt": "2026-09-01", "amount": -12.0,
                   "bankDescription": "Sample Store"}]
                 + [dict(postedAt=m, amount=a, bankDescription=d)
                    for m, a, d in rows])]

    def test_buckets_by_keyword(self):
        data = self._data([
            ("2026-11-05", 2799.0, "Sample Rent"),
            ("2026-11-06", -300.0, "Sample Heights HOA"),
            ("2026-11-07", -3600.0, "Sample Tax"),
            ("2026-11-08", -600.0, "Sample Insure"),
            ("2026-11-09", -450.0, "Sample Repair"),
            ("2026-11-10", -60.53, "Sample Power"),
            ("2026-11-11", -25.0, "Sample Misc"),
        ])
        out = {name: (rate, ytd, annual)
               for name, rate, ytd, annual
               in properties.category_breakdown(self.PROP, data, year=2026)}
        self.assertEqual(out["RENT"], (2799.0, 2799.0, False))
        self.assertEqual(out["HOA FEES"], (-300.0, -300.0, False))
        # annual: one 3600 payment reads as a 300/mo accrual, still an
        # outflow; the yearly figure is the actual amount paid
        self.assertEqual(out["PROPERTY TAX"], (-300.0, -3600.0, True))
        self.assertEqual(out["LANDLORD INSURANCE"], (-600.0, -600.0, False))
        self.assertEqual(out["MAINTENANCE"], (-450.0, -450.0, False))
        # utilities and the uncategorized match land in OTHER
        self.assertEqual(out["OTHER"], (-85.53, -85.53, False))

    def test_monthly_rate_averages_over_active_months(self):
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent", "category": "Rent"}]}
        data = self._data([("2026-10-05", 2799.0, "Sample Rent"),
                           ("2026-11-05", 2601.0, "Sample Rent")])
        out = {name: rate for name, rate, _y, _a
               in properties.category_breakdown(prop, data, year=2026)}
        self.assertEqual(out["RENT"], 2700.0)

    def test_annual_rate_is_the_years_total_over_12(self):
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Tax",
                              "category": "Property tax",
                              "period": "annual"}]}
        data = self._data([("2026-06-01", -3600.0, "Sample Tax")])
        out = {name: (rate, ytd) for name, rate, ytd, _a
               in properties.category_breakdown(prop, data, year=2026)}
        self.assertEqual(out["PROPERTY TAX"], (-300.0, -3600.0))

    def test_year_parameter_pins_the_year(self):
        # figures cover one calendar year: a 2025 bill never enters the
        # 2026 figures
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Tax",
                              "category": "Property tax",
                              "period": "annual"}]}
        data = self._data([("2025-06-01", -3600.0, "Sample Tax"),
                           ("2026-06-01", -2400.0, "Sample Tax")])
        out = {name: (rate, ytd) for name, rate, ytd, _a
               in properties.category_breakdown(prop, data, year=2026)}
        self.assertEqual(out["PROPERTY TAX"], (-200.0, -2400.0))  # 2400/12

    def test_annual_rate_zero_when_only_current_month(self):
        # an annual bill landing only in the in-flight month has no
        # complete cycle yet: no rate rather than a misleading one
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Tax",
                              "category": "Property tax",
                              "period": "annual"}]}
        data = self._data([(date.today().isoformat(), -3600.0, "Sample Tax")])
        out = {name: (rate, ytd) for name, rate, ytd, _a
               in properties.category_breakdown(prop, data,
                                                year=date.today().year)}
        # no complete month -> no rate; the in-flight month still counts
        # toward the year-to-date total
        self.assertEqual(out["PROPERTY TAX"], (0.0, -3600.0))

    def test_current_month_match_does_not_inflate_the_rate(self):
        # a bill landing in the in-flight month counts toward neither
        # the total nor the denominator. Two distinct months, whichever
        # one happens to be in flight at run time: the rate stays the
        # same month's rent, never a doubled total
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent", "category": "Rent"}]}
        data = self._data([("2026-11-05", 2799.0, "Sample Rent"),
                           ("2026-12-05", 2799.0, "Sample Rent")])
        out = {name: (rate, ytd) for name, rate, ytd, _a
               in properties.category_breakdown(prop, data, year=2026)}
        # the in-flight month is excluded from the rate but still counts
        # toward the year-to-date total
        self.assertEqual(out["RENT"], (2799.0, 5598.0))  # rate, not 5598

    def test_transition_month_cost_visible_under_its_category(self):
        # per-category rates divide by the months that category was
        # active in, so a transition month's one-off cost is visible
        # under its own category without diluting the other rates
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             {"match": "Sample Power",
                              "category": "Utilities"}]}
        data = self._data([
            ("2026-09-20", -100.0, "Sample Power"),   # transition month
            ("2026-10-05", 2799.0, "Sample Rent"),
            ("2026-10-06", -100.0, "Sample Power"),   # recurring
        ])
        out = {name: rate for name, rate, _y, _a
               in properties.category_breakdown(prop, data, year=2026)}
        self.assertEqual(out["RENT"], 2799.0)
        # both months were active for the utility: -200 / 2
        self.assertEqual(out["OTHER"], -100.0)
        ytd = {name: y for name, _r, y, _a
               in properties.category_breakdown(prop, data, year=2026)}
        self.assertEqual(ytd["OTHER"], -200.0)

    def test_rental_lists_all_categories_with_zeros(self):
        # a missing bill is visible at a glance: every canonical
        # category — OTHER included — appears even when nothing
        # matched it
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"}]}
        data = self._data([("2026-11-05", 2799.0, "Sample Rent")])
        names = [name for name, _r, _y, _a
                 in properties.category_breakdown(prop, data, year=2026)]
        self.assertEqual(names, ["RENT", "PROPERTY TAX", "LANDLORD INSURANCE",
                                 "HOA FEES", "MAINTENANCE", "OTHER"])

    def test_owner_occupied_uses_home_categories_with_zeros(self):
        # the home's breakdown lists its own categories — homeowner's
        # insurance, not landlord insurance — zeros included so an
        # untracked bill is visible
        prop = {"address": "1 Sample St", "label": "Primary home",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        data = self._data([("2026-11-05", -449.13, "Sample Heights HOA")])
        out = properties.category_breakdown(prop, data, year=2026)
        names = [name for name, _r, _y, _a in out]
        self.assertEqual(names, ["PROPERTY TAX", "HOMEOWNER'S INSURANCE",
                                 "HOA FEES", "MAINTENANCE", "OTHER"])
        rates = {name: rate for name, rate, _y, _a in out}
        self.assertEqual(rates["HOA FEES"], -449.13)
        self.assertEqual(rates["PROPERTY TAX"], 0.0)

    def test_malformed_patterns_list_is_tolerated(self):
        # patterns that is not a list: no annual categories, not a
        # rental, the home breakdown with zeros — never a crash
        prop = {"address": "1 Sample St", "patterns": "not a list"}
        out = properties.category_breakdown(prop, [])
        self.assertEqual([name for name, _r, _y, _a in out],
                         ["PROPERTY TAX", "HOMEOWNER'S INSURANCE",
                          "HOA FEES", "MAINTENANCE", "OTHER"])
        self.assertTrue(all(rate == 0.0 and ytd == 0.0
                            for _n, rate, ytd, _a in out))

    def test_breakdown_category_falls_back_to_other(self):
        self.assertEqual(properties.breakdown_category("Utilities", True),
                         "OTHER")
        self.assertEqual(properties.breakdown_category(None, True), "OTHER")
        self.assertEqual(properties.breakdown_category("Repairs", True),
                         "MAINTENANCE")
        self.assertEqual(properties.breakdown_category("Rent income", True),
                         "RENT")
        # insurance buckets into each type's own label
        self.assertEqual(
            properties.breakdown_category("Homeowner insurance", False),
            "HOMEOWNER'S INSURANCE")


class TestDeclaredCategories(unittest.TestCase):
    PROP = {"address": "1 Sample St", "label": "Rental Property",
            "categories": ["RENT",
                           {"name": "Sample Dues", "period": "annual"},
                           {"name": "SAMPLE COUNTY PROPERTY TAX",
                            "period": "annual"},
                           "MAINTENANCE", "OTHER"],
            "patterns": [
                {"match": "Sample Rent", "category": "Rent income"},
                {"match": "Sample Dues", "category": "Sample Dues"},
                {"match": "Sample County",
                 "category": "SAMPLE COUNTY PROPERTY TAX",
                 "period": "annual"}]}

    def _data(self, rows):
        return [({"id": "a"},
                 [{"postedAt": "2026-09-01", "amount": -12.0,
                   "bankDescription": "Sample Store"}]
                 + [dict(postedAt=m, amount=a, bankDescription=d)
                    for m, a, d in rows])]

    def test_declared_order_is_the_display_order(self):
        # the list is the row order: association dues sit where the
        # property puts them, maintenance above OTHER, and rows not
        # declared (here the generic PROPERTY TAX) never appear
        data = self._data([("2026-11-05", 2799.0, "Sample Rent")])
        names = [name for name, _r, _y, _a
                 in properties.category_breakdown(self.PROP, data, year=2026)]
        self.assertEqual(names, ["RENT", "Sample Dues",
                                 "SAMPLE COUNTY PROPERTY TAX", "MAINTENANCE",
                                 "OTHER"])

    def test_pattern_categories_match_declared_rows_exactly(self):
        data = self._data([
            ("2026-11-05", -480.0, "Sample Dues"),
            ("2026-11-06", -1200.0, "Sample County"),
        ])
        out = {name: (rate, ytd, annual) for name, rate, ytd, annual
               in properties.category_breakdown(self.PROP, data, year=2026)}
        # annual rows: the year's bill as a monthly accrual, the actual
        # amount paid as the yearly figure
        self.assertEqual(out["Sample Dues"], (-40.0, -480.0, True))
        self.assertEqual(out["SAMPLE COUNTY PROPERTY TAX"],
                         (-100.0, -1200.0, True))

    def test_declared_row_without_activity_is_zero(self):
        data = self._data([("2026-11-05", 2799.0, "Sample Rent")])
        out = {name: (rate, ytd) for name, rate, ytd, _a
               in properties.category_breakdown(self.PROP, data, year=2026)}
        self.assertEqual(out["Sample Dues"], (0.0, 0.0))

    def test_pattern_level_period_marks_a_declared_row_annual(self):
        # a pattern marked annual feeds its row even when the declared
        # entry carries no period
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "categories": ["SAMPLE DUES"],
                "patterns": [{"match": "Sample Dues",
                              "category": "SAMPLE DUES",
                              "period": "annual"}]}
        data = self._data([("2026-11-05", -480.0, "Sample Dues")])
        out = {name: (rate, ytd, annual) for name, rate, ytd, annual
               in properties.category_breakdown(prop, data, year=2026)}
        self.assertEqual(out["SAMPLE DUES"], (-40.0, -480.0, True))

    def test_undclared_bucket_with_money_is_appended(self):
        # a pattern whose category buckets to a row the property did not
        # declare still shows its money rather than vanishing
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "categories": ["RENT"],
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             {"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        data = self._data([("2026-11-05", -300.0, "Sample Heights HOA")])
        names = [name for name, _r, _y, _a
                 in properties.category_breakdown(prop, data, year=2026)]
        self.assertEqual(names, ["RENT", "HOA FEES", "OTHER"])

    def test_malformed_declaration_falls_back_to_canonical(self):
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "categories": "not a list",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"}]}
        out = properties.category_breakdown(prop, [], year=2026)
        names = [name for name, _r, _y, _a in out]
        self.assertEqual(names, ["RENT", "PROPERTY TAX", "LANDLORD INSURANCE",
                                 "HOA FEES", "MAINTENANCE", "OTHER"])

    def test_malformed_entries_are_skipped(self):
        prop = {"address": "1 Sample St", "label": "Rental Property",
                "categories": [42, {"name": "  "}, "OK ROW"],
                "patterns": []}
        out = properties.category_breakdown(prop, [], year=2026)
        names = [name for name, _r, _y, _a in out]
        self.assertEqual(names, ["OK ROW", "OTHER"])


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