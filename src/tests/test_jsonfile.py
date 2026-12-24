#!/usr/bin/env python3
"""Tests for jsonfile.py: the defensive JSON helpers for local data files."""

import json
import stat
import tempfile
import unittest
from pathlib import Path

from src import jsonfile


class TestReadJson(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "data.json"

    def test_valid_list(self):
        self.path.write_text(json.dumps([{"a": 1}]))
        self.assertEqual(jsonfile.read_json(self.path, list), [{"a": 1}])

    def test_valid_dict(self):
        self.path.write_text(json.dumps({"a": 1}))
        self.assertEqual(jsonfile.read_json(self.path, dict), {"a": 1})

    def test_missing_file(self):
        self.assertEqual(jsonfile.read_json(self.path, list), [])
        self.assertEqual(jsonfile.read_json(self.path, dict), {})

    def test_unreadable_file(self):
        # a directory: read_text raises OSError, never propagates
        self.assertEqual(jsonfile.read_json(Path(self.tmp.name), dict), {})

    def test_corrupt_file(self):
        self.path.write_text("{not json")
        self.assertEqual(jsonfile.read_json(self.path, dict), {})

    def test_wrong_type_file(self):
        self.path.write_text(json.dumps(["a", "list"]))
        self.assertEqual(jsonfile.read_json(self.path, dict), {})
        self.path.write_text(json.dumps({"a": "dict"}))
        self.assertEqual(jsonfile.read_json(self.path, list), [])


class TestWritePrivateJson(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "data.json"

    def test_roundtrip_and_owner_only_mode(self):
        jsonfile.write_private_json(self.path, {"a": [1, 2]})
        self.assertEqual(json.loads(self.path.read_text()), {"a": [1, 2]})
        mode = stat.S_IMODE(self.path.stat().st_mode)
        self.assertEqual(mode, 0o600)

    def test_failure_propagates_to_caller(self):
        # a parent directory that does not exist: the caller decides
        # whether the failure is fatal, the helper never hides it
        with self.assertRaises(OSError):
            jsonfile.write_private_json(
                Path(self.tmp.name) / "no" / "such" / "f.json", {})


if __name__ == "__main__":
    unittest.main()