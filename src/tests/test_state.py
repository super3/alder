#!/usr/bin/env python3
"""Tests for state.py: shared UI state and the freshness readout."""

import time
import unittest
from unittest import mock

from src import state


class TestFreshness(unittest.TestCase):
    def test_none_before_first_fetch(self):
        with mock.patch.dict(state._state, {"fetched_at": None}):
            self.assertEqual(state.freshness(), "—")

    def test_age_buckets(self):
        now = time.time()
        cases = [(now - 30, "30s ago"),
                 (now - 300, "5m ago"),
                 (now - 7200, "2h ago"),
                 (now - 5 * 86400, "5d ago")]
        for ts, expected in cases:
            with mock.patch.dict(state._state, {"fetched_at": ts}):
                self.assertEqual(state.freshness(), expected)

    def test_future_clock_reads_as_zero_seconds(self):
        with mock.patch.dict(state._state,
                             {"fetched_at": time.time() + 60}):
            self.assertEqual(state.freshness(), "0s ago")


if __name__ == "__main__":
    unittest.main()