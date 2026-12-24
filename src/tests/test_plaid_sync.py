#!/usr/bin/env python3
"""Tests for plaid_sync.SyncStore: the persisted /transactions/sync state."""

import contextlib
import io
import json
import stat
import tempfile
import unittest
from pathlib import Path

from src.plaid_sync import SyncStore


class TestSyncStorePersistence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / ".plaid_sync.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_missing_file_starts_empty(self):
        store = SyncStore(self.path)
        store.load()
        self.assertEqual(store.data, {})

    def test_load_valid_file_restores_state(self):
        self.path.write_text(json.dumps(
            {"t1": {"cursor": "c1",
                    "txns": {"a": {"transaction_id": "a"}}}}))
        store = SyncStore(self.path)
        store.load()
        self.assertEqual(store.cursor("t1"), "c1")
        self.assertEqual(store.all_transactions(["t1"])[0]["transaction_id"],
                         "a")

    def test_load_corrupt_file_starts_empty(self):
        self.path.write_text("{not json at all")
        store = SyncStore(self.path)
        store.load()
        self.assertEqual(store.data, {})

    def test_load_non_dict_file_starts_empty(self):
        self.path.write_text(json.dumps(["a", "list", "not", "a", "dict"]))
        store = SyncStore(self.path)
        store.load()
        self.assertEqual(store.data, {})

    def test_load_runs_only_once(self):
        store = SyncStore(self.path)
        store.load()
        # a file appearing after the first load must not be re-read
        self.path.write_text(json.dumps({"late": {"cursor": "x", "txns": {}}}))
        store.load()
        self.assertEqual(store.data, {})

    def test_save_writes_owner_only_and_roundtrips(self):
        store = SyncStore(self.path)
        store.apply("t1", [{"transaction_id": "a", "date": "2026-01-01"}],
                    None, None)
        store.set_cursor("t1", "c1")
        store.save()
        mode = stat.S_IMODE(self.path.stat().st_mode)
        self.assertEqual(mode, 0o600)
        reloaded = SyncStore(self.path)
        self.assertEqual(reloaded.cursor("t1"), "c1")
        self.assertEqual(len(reloaded.all_transactions(["t1"])), 1)

    def test_save_failure_is_swallowed(self):
        # the path is a directory: write_text raises OSError and save()
        # must swallow it (warning on stderr), leaving state intact
        store = SyncStore(Path(self.tmp.name))
        store.set_cursor("t1", "c1")
        with contextlib.redirect_stderr(io.StringIO()):
            store.save()
        self.assertEqual(store.cursor("t1"), "c1")


class TestSyncStoreState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SyncStore(Path(self.tmp.name) / ".plaid_sync.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_entry_creates_then_reuses(self):
        ent = self.store.entry("t1")
        self.assertEqual(ent, {"cursor": None, "txns": {}})
        self.assertIs(self.store.entry("t1"), ent)

    def test_cursor_unknown_token_is_none(self):
        self.assertIsNone(self.store.cursor("ghost"))

    def test_set_then_get_cursor(self):
        self.store.set_cursor("t1", "c1")
        self.assertEqual(self.store.cursor("t1"), "c1")

    def test_apply_added_modified_removed(self):
        self.store.apply("t1",
                         [{"transaction_id": "a"}, {"transaction_id": "b"}],
                         [{"transaction_id": "a", "amount": 9}],
                         [{"transaction_id": "b"}])
        by_id = {t["transaction_id"]: t
                 for t in self.store.all_transactions(["t1"])}
        self.assertEqual(set(by_id), {"a"})        # b was removed
        self.assertEqual(by_id["a"]["amount"], 9)  # a was modified

    def test_apply_skips_entries_without_id(self):
        self.store.apply("t1", [{"amount": 1}], [{"no_id": 2}],
                         [{"no_id": 3}])
        self.assertEqual(self.store.all_transactions(["t1"]), [])

    def test_apply_none_lists_is_noop(self):
        self.store.apply("t1", None, None, None)
        self.assertEqual(self.store.all_transactions(["t1"]), [])

    def test_apply_removed_missing_id_is_harmless(self):
        self.store.apply("t1", [{"transaction_id": "a"}], None,
                         [{"transaction_id": "zzz"}])
        self.assertEqual([t["transaction_id"]
                          for t in self.store.all_transactions(["t1"])], ["a"])

    def test_all_transactions_skips_unknown_tokens(self):
        self.store.apply("t1", [{"transaction_id": "a"}], None, None)
        out = self.store.all_transactions(["t1", "ghost"])
        self.assertEqual([t["transaction_id"] for t in out], ["a"])

    def test_all_transactions_dedupes_and_sorts_newest_first(self):
        # the same id under two tokens is kept once; newest date on top
        self.store.apply("t1", [{"transaction_id": "shared",
                                 "date": "2026-10-01"},
                                {"transaction_id": "old",
                                 "date": "2026-01-01"}], None, None)
        self.store.apply("t2", [{"transaction_id": "shared",
                                 "date": "2026-10-01"},
                                {"transaction_id": "new",
                                 "date": "2026-12-01"}], None, None)
        out = self.store.all_transactions(["t1", "t2"])
        self.assertEqual([t["transaction_id"] for t in out],
                         ["new", "shared", "old"])

    def test_all_transactions_handles_missing_date(self):
        self.store.apply("t1", [{"transaction_id": "nd"},
                                {"transaction_id": "d",
                                 "date": "2026-01-01"}], None, None)
        out = self.store.all_transactions(["t1"])
        self.assertEqual(out[0]["transaction_id"], "d")   # dated first
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()