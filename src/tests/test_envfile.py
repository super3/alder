#!/usr/bin/env python3
"""Tests for envfile.py: .env parsing and the env-over-file lookup."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import envfile
from src.envfile import read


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


class TestGet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / ".env"
        patcher = mock.patch.object(envfile, "ENV_FILE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_environment_wins_over_file(self):
        self.path.write_text("TOKEN=file_tok\n")
        with mock.patch.dict(os.environ, {"TOKEN": "env_tok"}):
            self.assertEqual(envfile.get("TOKEN"), "env_tok")

    def test_falls_back_to_file(self):
        self.path.write_text("TOKEN=file_tok\n")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(envfile.get("TOKEN"), "file_tok")

    def test_default_when_neither(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(envfile.get("TOKEN"), "")
            self.assertEqual(envfile.get("TOKEN", "d"), "d")

    def test_missing_file_reads_as_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(envfile.get("TOKEN"), "")


if __name__ == "__main__":
    unittest.main()
