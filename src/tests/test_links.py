#!/usr/bin/env python3
"""Tests for links.py: cross-account transfer detection."""

import unittest

from src import links


def acct(aid):
    return {"id": aid, "nickname": aid}


def txn(tid, amount, posted):
    return {"id": tid, "amount": amount, "postedAt": posted}


class TestLinkMap(unittest.TestCase):
    def test_outflow_and_inflow_link_both_sides(self):
        # a card payment: money leaves one account, lands in another
        a, b = acct("a"), acct("b")
        data = [
            (a, [txn("p1", -35.88, "2026-12-11")]),
            (b, [txn("p2", 35.88, "2026-12-10")]),
        ]
        self.assertEqual(links.link_map(data), {("a", "p1"), ("b", "p2")})

    def test_same_sign_does_not_link(self):
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", -35.88, "2026-12-11")]),
                (b, [txn("p2", -35.88, "2026-12-10")])]
        self.assertEqual(links.link_map(data), set())

    def test_same_account_does_not_link(self):
        a = acct("a")
        data = [(a, [txn("p1", -35.88, "2026-12-11"),
                     txn("p2", 35.88, "2026-12-10")])]
        self.assertEqual(links.link_map(data), set())

    def test_outside_window_does_not_link(self):
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", -35.88, "2026-12-11")]),
                (b, [txn("p2", 35.88, "2026-12-07")])]  # 4 days apart
        self.assertEqual(links.link_map(data), set())

    def test_window_edge_includes_three_days(self):
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", -35.88, "2026-12-11")]),
                (b, [txn("p2", 35.88, "2026-12-08")])]  # exactly 3 days
        self.assertEqual(links.link_map(data), {("a", "p1"), ("b", "p2")})

    def test_amounts_must_match_to_the_cent(self):
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", -35.88, "2026-12-11")]),
                (b, [txn("p2", 35.89, "2026-12-10")])]
        self.assertEqual(links.link_map(data), set())

    def test_zero_amount_never_links(self):
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", 0.0, "2026-12-11")]),
                (b, [txn("p2", 0.0, "2026-12-10")])]
        self.assertEqual(links.link_map(data), set())

    def test_missing_date_never_links(self):
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", -35.88, "")]),
                (b, [txn("p2", 35.88, "2026-12-10")])]
        self.assertEqual(links.link_map(data), set())

    def test_identical_amount_cluster_flags_every_side(self):
        # two wires of the same amount: every transaction in the cluster
        # is a transfer side, so all four get flagged
        a, b = acct("a"), acct("b")
        data = [
            (a, [txn("w1", -10000.0, "2026-10-28"),
                 txn("w2", -10000.0, "2026-10-28")]),
            (b, [txn("d1", 10000.0, "2026-10-28"),
                 txn("d2", 10000.0, "2026-10-28")]),
        ]
        self.assertEqual(links.link_map(data),
                         {("a", "w1"), ("a", "w2"), ("b", "d1"), ("b", "d2")})

    def test_mercury_timestamps_link_on_their_date(self):
        # Mercury postedAt carries a time; Plaid's is date-only
        a, b = acct("a"), acct("b")
        data = [(a, [{"id": "p1", "amount": -2500.0,
                      "postedAt": "2026-09-28T14:03:00Z"}]),
                (b, [{"id": "p2", "amount": 2500.0,
                      "postedAt": "2026-09-30"}])]
        self.assertEqual(links.link_map(data), {("a", "p1"), ("b", "p2")})

    def test_malformed_date_does_not_link(self):
        # non-empty but unparseable postedAt: the pair is skipped, not fatal
        a, b = acct("a"), acct("b")
        data = [(a, [txn("p1", -35.88, "not-a-date")]),
                (b, [txn("p2", 35.88, "2026-12-10")])]
        self.assertEqual(links.link_map(data), set())


if __name__ == "__main__":
    unittest.main()