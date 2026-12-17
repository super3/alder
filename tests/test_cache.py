#!/usr/bin/env python3
"""Tests for cache.py: the shared TTL cache."""

import time
import unittest

from alder.cache import TTLCache


class TestTTLCache(unittest.TestCase):
    def test_get_or_fetch_caches(self):
        c = TTLCache(3600)
        calls = []

        def fetch():
            calls.append(1)
            return "v"

        self.assertEqual(c.get_or_fetch("k", fetch), "v")
        self.assertEqual(c.get_or_fetch("k", fetch), "v")
        self.assertEqual(len(calls), 1)

    def test_expired_entry_refetches(self):
        c = TTLCache(10)
        c["k"] = (time.time() - 100, "old")
        self.assertEqual(c.get_or_fetch("k", lambda: "new"), "new")

    def test_fresh_entry_wins(self):
        c = TTLCache(3600)
        c["k"] = (time.time(), "cached")
        self.assertEqual(c.get_or_fetch("k", lambda: "new"), "cached")

    def test_dict_interface(self):
        c = TTLCache(10)
        c["k"] = (1, "v")
        self.assertIn("k", c)
        self.assertEqual(c["k"], (1, "v"))
        c.clear()
        self.assertEqual(c, {})


if __name__ == "__main__":
    unittest.main()
