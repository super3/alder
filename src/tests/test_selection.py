#!/usr/bin/env python3
"""Tests for selection.py: the finance list's selectable rows."""

import unittest
from unittest import mock

from src import properties
from src import selection
from src.tests.support import SAMPLE_ACCT


def cash(id_):
    return (dict(SAMPLE_ACCT, id=id_), [])


def credit(id_):
    return (dict(SAMPLE_ACCT, id=id_, kind="credit"), [])


class TestNavigable(unittest.TestCase):
    def test_hidden_kinds_are_excluded(self):
        loan = (dict(SAMPLE_ACCT, id="loan-1", kind="loan"), [])
        ira = (dict(SAMPLE_ACCT, id="ira-1", kind="investment"), [])
        data = [cash("c1"), loan, ira, credit("cc1")]
        with mock.patch.object(properties, "load", return_value=[]):
            c, cr, props = selection.navigable(data)
        self.assertEqual([a[0]["id"] for a in c], ["c1"])
        self.assertEqual([a[0]["id"] for a in cr], ["cc1"])
        self.assertEqual(props, [])

    def test_count_spans_accounts_then_properties(self):
        data = [cash("c1"), credit("cc1")]
        props = [{"address": "1 Sample St"}, {"address": "2 Sample St"}]
        with mock.patch.object(properties, "load", return_value=props):
            self.assertEqual(selection.count(data), 4)

    def test_count_with_no_data(self):
        with mock.patch.object(properties, "load", return_value=[]):
            self.assertEqual(selection.count([]), 0)


if __name__ == "__main__":
    unittest.main()