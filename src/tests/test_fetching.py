#!/usr/bin/env python3
"""Tests for fetching.py: the background data fetch cycle."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from src import fetching
from src import localcache
from src import mercury
from src import plaid
from src import state
from src.tests.support import SAMPLE_ACCT, FakeStop, set_state


def cache_to_tmp(testcase):
    """Point the local cache at a temp file; returns the path."""
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    path = Path(tmp.name) / ".alder_cache.json"
    patcher = mock.patch.object(localcache, "CACHE_FILE", path)
    patcher.start()
    testcase.addCleanup(patcher.stop)
    return path


class TestFetchLoop(unittest.TestCase):
    def setUp(self):
        set_state(data=None, error=None, fetched_at=None)
        self.cache_file = cache_to_tmp(self)
        # never touch the live Plaid API from these tests: a real fetch
        # here burns the account's rate limit and makes runs flaky
        cfg = mock.patch.object(plaid, "configured", return_value=False)
        cfg.start()
        self.addCleanup(cfg.stop)

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def test_success_stores_reversed_transactions(self):
        t1 = {"id": "old"}
        t2 = {"id": "new"}
        with mock.patch.object(mercury, "accounts",
                               return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions",
                               return_value=[t1, t2]):
            fetching.fetch_loop(FakeStop())
        with state._state_lock:
            data, error = state._state["data"], state._state["error"]
        self.assertIsNone(error)
        self.assertEqual([t["id"] for t in data[0][1]], ["new", "old"])
        self.assertIsNotNone(state._state["fetched_at"])

    def test_failure_sets_error_and_retries_soon(self):
        stop = FakeStop()
        with mock.patch.object(mercury, "accounts",
                               side_effect=ConnectionError("boom")):
            fetching.fetch_loop(stop)
        with state._state_lock:
            self.assertIn("boom", state._state["error"] or "")
        self.assertEqual(stop.wait_time, 30)  # fast retry, not the full TTL

    def test_success_waits_full_cache_ttl(self):
        stop = FakeStop()
        with mock.patch.object(mercury, "accounts", return_value=[]), \
             mock.patch.object(mercury, "transactions", return_value=[]):
            fetching.fetch_loop(stop)
        self.assertEqual(stop.wait_time, mercury.CACHE_TTL)

    def test_success_saves_local_cache(self):
        with mock.patch.object(mercury, "accounts",
                               return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]):
            fetching.fetch_loop(FakeStop())
        cached = localcache.load()
        self.assertIsNotNone(cached)
        data, fetched_at = cached
        self.assertEqual(data[0][0], SAMPLE_ACCT)
        self.assertIsNotNone(fetched_at)

    def test_failure_does_not_touch_local_cache(self):
        with mock.patch.object(mercury, "accounts",
                               side_effect=ConnectionError("boom")):
            fetching.fetch_loop(FakeStop())
        self.assertIsNone(localcache.load())


class TestFetchLoopPlaid(unittest.TestCase):
    def setUp(self):
        set_state(data=None, error=None, fetched_at=None)
        self.cache_file = cache_to_tmp(self)

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def test_plaid_accounts_merged_into_data(self):
        cc = {"id": "p1", "provider": "Plaid", "kind": "credit",
              "nickname": "Credit Card", "availableBalance": 3800.0}
        txn = {"id": "pt1", "amount": -50.0}
        with mock.patch.object(mercury, "accounts", return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]), \
             mock.patch.object(plaid, "configured", return_value=True), \
             mock.patch.object(plaid, "normalized_accounts", return_value=[cc]), \
             mock.patch.object(plaid, "normalized_transactions",
                               return_value=[txn]):
            fetching.fetch_loop(FakeStop())
        with state._state_lock:
            data = state._state["data"]
        self.assertEqual(len(data), 2)
        self.assertEqual(data[1][0]["kind"], "credit")
        self.assertEqual(data[1][1], [txn])

    def test_plaid_failure_keeps_last_known_accounts(self):
        # the previous good snapshot (e.g. from the startup cache) holds
        # the Plaid card; a failing Plaid fetch must not silently drop it
        cc = {"id": "p1", "provider": "Plaid", "kind": "credit",
              "nickname": "Credit Card", "availableBalance": 3800.0}
        old_fetched = time.time() - 120
        set_state(data=[(SAMPLE_ACCT, []), (cc, [])],
                  error=None, fetched_at=old_fetched)
        with mock.patch.object(mercury, "accounts", return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]), \
             mock.patch.object(plaid, "configured", return_value=True), \
             mock.patch.object(plaid, "normalized_accounts",
                               side_effect=RuntimeError("plaid down")):
            stop = FakeStop()
            fetching.fetch_loop(stop)
        with state._state_lock:
            data = state._state["data"]
            error = state._state["error"]
            fetched = state._state["fetched_at"]
        # the card survives, the error is surfaced, and the age readout
        # still points at the last fully good fetch
        self.assertEqual(len(data), 2)
        self.assertIn("plaid down", error or "")
        self.assertEqual(fetched, old_fetched)
        self.assertEqual(stop.wait_time, 30)  # retry soon, not in an hour
        # the degraded cycle never overwrites the last good cache
        self.assertIsNone(localcache.load())

    def test_plaid_failure_without_history_degrades_with_error(self):
        # nothing to fall back on: mercury-only data plus a visible error
        with mock.patch.object(mercury, "accounts", return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]), \
             mock.patch.object(plaid, "configured", return_value=True), \
             mock.patch.object(plaid, "normalized_accounts",
                               side_effect=RuntimeError("plaid down")):
            fetching.fetch_loop(FakeStop())
        with state._state_lock:
            data, error = state._state["data"], state._state["error"]
        self.assertEqual(len(data), 1)  # mercury still shows
        self.assertIn("plaid down", error or "")


if __name__ == "__main__":
    unittest.main()
