#!/usr/bin/env python3
"""Tests for envfile.py: .env parsing."""

import tempfile
import unittest
from pathlib import Path

from alder.envfile import read


class TestEnvFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / ".env"

    def tearDown(self):
        self.tmp.cleanup()

    def test_parses_keys_and_skips_comments(self):
        self.path.write_text(
            "# comment\n\nA=1\nB = two \nC=has=equals\n")
        self.assertEqual(read(self.path),
                         {"A": "1", "B": "two", "C": "has=equals"})

    def test_missing_file_reads_empty(self):
        self.assertEqual(read(self.path), {})

    def test_malformed_lines_skipped(self):
        self.path.write_text("noequals\n=noname\nOK=yes\n")
        self.assertEqual(read(self.path), {"OK": "yes"})


if __name__ == "__main__":
    unittest.main()
