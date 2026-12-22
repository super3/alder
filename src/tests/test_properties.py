#!/usr/bin/env python3
"""Tests for properties.py: the hand-entered real-estate list."""

import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import properties


class TestProperties(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / ".properties.json"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(properties,
                                                   "PROPERTIES_FILE",
                                                   self.file))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_missing_file_returns_empty(self):
        self.assertEqual(properties.load(), [])

    def test_corrupt_file_returns_empty(self):
        self.file.write_text("{oops")
        self.assertEqual(properties.load(), [])

    def test_non_list_returns_empty(self):
        self.file.write_text('{"address": "1 Main St"}')
        self.assertEqual(properties.load(), [])

    def test_loads_entries_and_skips_addressless(self):
        self.file.write_text('[{"address": "1 Main St"},'
                             ' {"address": ""}, {"note": "no address"},'
                             ' "not even a dict"]')
        self.assertEqual(properties.load(), [{"address": "1 Main St"}])


if __name__ == "__main__":
    unittest.main()