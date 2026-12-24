#!/usr/bin/env python3
"""Tests for localcache.py: the last-fetch cache for instant startup."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import localcache
from src.tests.support import SAMPLE_ACCT, SAMPLE_TXN


class TestLocalCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / ".alder_cache.json"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(localcache, "CACHE_FILE",
                                                   self.file))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_missing_file_returns_none(self):
        self.assertIsNone(localcache.load())

    def test_round_trip(self):
        data = [(SAMPLE_ACCT, [SAMPLE_TXN])]
        localcache.save(data, 1234.5)
        self.assertEqual(localcache.load(), (data, 1234.5))

    def test_file_format_and_mode(self):
        localcache.save([(SAMPLE_ACCT, [SAMPLE_TXN])], 99.0)
        self.assertEqual(json.loads(self.file.read_text()),
                         {"fetched_at": 99.0,
                          "accounts": [[SAMPLE_ACCT, [SAMPLE_TXN]]]})
        self.assertEqual(oct(self.file.stat().st_mode & 0o777), "0o600")

    def test_corrupt_file_returns_none(self):
        self.file.write_text("{oops")
        self.assertIsNone(localcache.load())

    def test_wrong_shape_returns_none(self):
        self.file.write_text('{"fetched_at": 1.0}')
        self.assertIsNone(localcache.load())
        self.file.write_text('"just a string"')
        self.assertIsNone(localcache.load())

    def test_save_failure_is_swallowed(self):
        # a parent directory that does not exist: write must not raise,
        # but the failure is warned about on stderr
        err = io.StringIO()
        with mock.patch.object(localcache, "CACHE_FILE",
                               Path(self.tmp.name) / "no" / "such" / "f.json"), \
             contextlib.redirect_stderr(err):
            localcache.save([(SAMPLE_ACCT, [])], 1.0)  # must not raise
        self.assertIn("warning", err.getvalue())
        self.assertIsNone(localcache.load())


if __name__ == "__main__":
    unittest.main()