#!/usr/bin/env python3
"""Tests for state.py: shared UI state and the freshness readout."""

import threading
import time
import unittest
from unittest import mock

from src import state


class TestDataSnapshot(unittest.TestCase):
    def setUp(self):
        # other modules' tests can leave the snapshot populated; start clean
        with state._state_lock:
            state._state.update(data=None, error=None, fetched_at=None)

    def tearDown(self):
        with state._state_lock:
            state._state.update(data=None, error=None, fetched_at=None)

    def test_snapshot_commit_roundtrip(self):
        state.commit([("a", [])], 123.0)
        self.assertEqual(state.snapshot(), ([("a", [])], None, 123.0))
        self.assertTrue(state.has_data())

    def test_set_error_keeps_data_and_timestamp(self):
        state.commit([("a", [])], 123.0)
        state.set_error("boom")
        data, error, fetched = state.snapshot()
        self.assertEqual(data, [("a", [])])
        self.assertEqual(error, "boom")
        self.assertEqual(fetched, 123.0)

    def test_set_data_touches_nothing_else(self):
        state.commit([("a", [])], 123.0)
        state.set_error("boom")
        state.set_data([("b", [])])
        data, error, fetched = state.snapshot()
        self.assertEqual(data, [("b", [])])
        self.assertEqual(error, "boom")
        self.assertEqual(fetched, 123.0)

    def test_has_data_false_before_first_fetch(self):
        self.assertFalse(state.has_data())


class TestLinkState(unittest.TestCase):
    def tearDown(self):
        state.link().update(status="", error=None, done=False,
                            cancelled=False, cancel=None)

    def test_update_and_snapshot_roundtrip(self):
        state.link().update(status="working", error="x")
        snap = state.link().snapshot()
        self.assertEqual(snap["status"], "working")
        self.assertEqual(snap["error"], "x")

    def test_snapshot_is_a_copy(self):
        state.link().update(status="working")
        snap = state.link().snapshot()
        snap["status"] = "tampered"
        self.assertEqual(state.link().snapshot()["status"], "working")

    def test_concurrent_update_and_snapshot_stay_consistent(self):
        # the Link worker writes while the UI reads: no torn reads, and
        # every update lands
        stop = threading.Event()
        errors = []

        def writer():
            i = 0
            while not stop.is_set():
                i += 1
                state.link().update(status=f"s{i}", done=(i % 2 == 0))

        def reader():
            try:
                while not stop.is_set():
                    snap = state.link().snapshot()
                    if not snap["status"]:
                        continue
                    # status and done are written together under one
                    # lock: a snapshot is never a mix of two generations
                    n = int(snap["status"][1:])
                    self.assertEqual(snap["done"], n % 2 == 0)
            except Exception as e:  # pragma: no cover - reported below
                errors.append(e)

        threads = [threading.Thread(target=writer),
                   threading.Thread(target=reader)]
        for t in threads:
            t.start()
        time.sleep(0.05)
        stop.set()
        for t in threads:
            t.join(timeout=2)
        self.assertEqual(errors, [])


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