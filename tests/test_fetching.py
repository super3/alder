#!/usr/bin/env python3
"""Tests for fetching.py: the background data fetch cycle."""

import unittest
from unittest import mock

from alder import fetching
from alder import mercury
from alder import plaid
from alder import state
from tests.support import SAMPLE_ACCT, FakeStop, set_state


class TestFetchLoop(unittest.TestCase):
    def setUp(self):
        set_state(data=None, error=None, fetched_at=None)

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


class TestFetchLoopPlaid(unittest.TestCase):
    def setUp(self):
        set_state(data=None, error=None, fetched_at=None)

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

    def test_plaid_failure_does_not_kill_mercury(self):
        with mock.patch.object(mercury, "accounts", return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]), \
             mock.patch.object(plaid, "configured", return_value=True), \
             mock.patch.object(plaid, "normalized_accounts",
                               side_effect=RuntimeError("plaid down")):
            fetching.fetch_loop(FakeStop())
        with state._state_lock:
            data, error = state._state["data"], state._state["error"]
        self.assertIsNone(error)
        self.assertEqual(len(data), 1)


if __name__ == "__main__":
    unittest.main()
