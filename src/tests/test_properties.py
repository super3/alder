#!/usr/bin/env python3
"""Tests for properties.py: the hand-entered real-estate list."""

import contextlib
import tempfile
import unittest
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
        self.assertFalse(properties.match_property("Publix", self.PROP))

    def test_property_without_patterns_never_matches(self):
        self.assertFalse(properties.match_property("Sample Heights HOA",
                                                   {"address": "1 Sample St"}))

    def test_invalid_pattern_is_skipped(self):
        prop = {"address": "1 Sample St", "patterns": ["([unclosed", "Publix"]}
        self.assertTrue(properties.match_property("PUBLIX", prop))

    def test_non_string_patterns_ignored(self):
        prop = {"address": "1 Sample St", "patterns": [None, 42, "Zelle"]}
        self.assertTrue(properties.match_property("ZELLE TO JOHN", prop))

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
                 "bankDescription": "Publix"},
                {"postedAt": "2026-12-22", "amount": -449.13,
                 "description": "sample heights hoa south"},
            ]),
        ]
        out = properties.matched_txns(self.PROP, data)
        # newest first; the cleaned description matches too, Publix excluded
        self.assertEqual([t["postedAt"] for _, t, _ in out],
                         ["2026-12-22", "2026-10-28"])
        self.assertIs(out[0][0], new_acct)
        # bare string patterns carry no category
        self.assertEqual([c for _, _, c in out], [None, None])

    def test_no_matches_returns_empty(self):
        data = [({"id": "a"}, [{"postedAt": "2026-01-01",
                                "bankDescription": "Publix"}])]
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
                "patterns": ["Publix",
                             {"match": "Zelle", "category": "Transfers"},
                             {"category": "orphan"},   # no match: skipped
                             42, None,                  # not patterns
                             {"match": 7}]}
        self.assertEqual(properties._patterns(prop),
                         [("Publix", None), ("Zelle", "Transfers")])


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
        self.assertIsNone(properties.matched_category("Publix", self.PROP))


class TestMonthlyBalance(unittest.TestCase):
    PROP = {"address": "1 Sample St",
            "patterns": [{"match": "Sample Heights HOA", "category": "HOA fee"}]}

    def test_owner_occupied_reads_negative(self):
        # HOA paid monthly: the average nets out to the monthly cost
        data = [({"id": "a"}, [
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
            {"postedAt": "2026-11-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-12-05", "amount": 2799.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), 2799.0)

    def test_averages_over_months_with_activity(self):
        prop = {"address": "1 Sample St", "patterns": ["Sample Rent"]}
        data = [({"id": "a"}, [
            {"postedAt": "2026-10-05", "amount": 2000.0,
             "bankDescription": "Sample Rent"},
            {"postedAt": "2026-11-05", "amount": 1000.0,
             "bankDescription": "Sample Rent"},
        ])]
        self.assertEqual(properties.monthly_balance(prop, data), 1500.0)

    def test_no_match_returns_none(self):
        data = [({"id": "a"}, [{"postedAt": "2026-10-05", "amount": 100.0,
                                "bankDescription": "Publix"}])]
        self.assertIsNone(properties.monthly_balance(self.PROP, data))


if __name__ == "__main__":
    unittest.main()