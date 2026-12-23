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
        cases = [(now - 5, "1m ago"),     # the readout starts at 1m,
                 (now - 30, "1m ago"),    # never counting seconds up
                 (now - 300, "5m ago"),
                 (now - 7200, "2h ago"),
                 (now - 5 * 86400, "5d ago")]
        for ts, expected in cases:
            with mock.patch.dict(state._state, {"fetched_at": ts}):
                self.assertEqual(state.freshness(), expected)

    def test_future_clock_clamps_to_the_one_minute_floor(self):
        with mock.patch.dict(state._state,
                             {"fetched_at": time.time() + 60}):
            self.assertEqual(state.freshness(), "1m ago")


if __name__ == "__main__":
    unittest.main()