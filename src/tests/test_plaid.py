#!/usr/bin/env python3
"""Tests for plaid.py: config, API client, and normalization."""

import contextlib
import io
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from src import accounts
from src import plaid
from src.tests.support import FakeResponse


class TestPlaidConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_file = Path(self.tmp.name) / ".env"
        self.token_file = Path(self.tmp.name) / ".plaid_token"
        self.names_file = Path(self.tmp.name) / ".plaid_names.json"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(plaid, "ENV_FILE", self.env_file))
        self.stack.enter_context(mock.patch.object(plaid, "TOKEN_FILE", self.token_file))
        self.stack.enter_context(mock.patch.object(plaid, "NAMES_FILE", self.names_file))
        self.stack.enter_context(mock.patch.dict(os.environ, {}, clear=True))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_config_missing_raises(self):
        with self.assertRaises(RuntimeError):
            plaid.config()

    def test_config_from_env(self):
        os.environ.update({"PLAID_CLIENT_ID": "cid", "PLAID_SECRET": "sec"})
        cid, secret, base = plaid.config()
        self.assertEqual((cid, secret), ("cid", "sec"))
        self.assertEqual(base, "https://sandbox.plaid.com")  # default env

    def test_config_from_env_file(self):
        self.env_file.write_text(
            "# comment\nPLAID_CLIENT_ID=filecid\nPLAID_SECRET=filesec\n"
            "PLAID_ENV=development\n")
        cid, secret, base = plaid.config()
        self.assertEqual((cid, secret), ("filecid", "filesec"))
        self.assertEqual(base, "https://development.plaid.com")

    def test_config_bad_env_raises(self):
        os.environ.update({"PLAID_CLIENT_ID": "c", "PLAID_SECRET": "s",
                           "PLAID_ENV": "staging"})
        with self.assertRaises(RuntimeError):
            plaid.config()

    def test_tokens_from_env(self):
        os.environ["PLAID_ACCESS_TOKEN"] = "access-env"
        self.assertEqual(plaid.load_tokens(), ["access-env"])

    def test_tokens_env_wins_over_file(self):
        self.token_file.write_text('["access-file"]')
        os.environ["PLAID_ACCESS_TOKEN"] = "access-env"
        self.assertEqual(plaid.load_tokens(), ["access-env"])

    def test_tokens_legacy_single_file(self):
        self.token_file.write_text("access-file\n")
        self.assertEqual(plaid.load_tokens(), ["access-file"])

    def test_tokens_json_list_file(self):
        self.token_file.write_text('["access-a", "access-b"]')
        self.assertEqual(plaid.load_tokens(), ["access-a", "access-b"])

    def test_tokens_missing_raises(self):
        with self.assertRaises(RuntimeError):
            plaid.load_tokens()
        self.token_file.write_text("")
        with self.assertRaises(RuntimeError):
            plaid.load_tokens()

    def test_tokens_corrupt_json_raises(self):
        self.token_file.write_text("[not json")
        with self.assertRaises(RuntimeError):
            plaid.load_tokens()

    def test_save_token_appends_without_replacing(self):
        # the bug this prevents: linking a second card used to overwrite
        # the first item's token, dropping its accounts from the dashboard
        plaid.save_token("access-a")
        plaid.save_token("access-b")
        self.assertEqual(json.loads(self.token_file.read_text()),
                         ["access-a", "access-b"])
        self.assertEqual(plaid.load_tokens(), ["access-a", "access-b"])

    def test_save_token_dedupes(self):
        plaid.save_token("access-a")
        plaid.save_token("access-a")
        self.assertEqual(plaid.load_tokens(), ["access-a"])

    def test_save_token_migrates_legacy_file(self):
        self.token_file.write_text("access-old\n")
        plaid.save_token("access-new")
        self.assertEqual(plaid.load_tokens(), ["access-old", "access-new"])

    def test_names_missing_file_empty(self):
        self.assertEqual(plaid.load_names(), {})

    def test_names_corrupt_or_wrong_shape_empty(self):
        self.names_file.write_text("{oops")
        self.assertEqual(plaid.load_names(), {})
        self.names_file.write_text('["Amex Card"]')
        self.assertEqual(plaid.load_names(), {})

    def test_names_filters_blank_and_non_string_values(self):
        self.names_file.write_text('{"a": "Amex Card", "b": 5, "c": " "}')
        self.assertEqual(plaid.load_names(), {"a": "Amex Card"})

    def test_configured(self):
        self.assertFalse(plaid.configured())
        os.environ.update({"PLAID_CLIENT_ID": "c", "PLAID_SECRET": "s",
                           "PLAID_ACCESS_TOKEN": "a"})
        self.assertTrue(plaid.configured())


class TestPlaidApi(unittest.TestCase):
    def setUp(self):
        plaid._cache.clear()
        plaid._history_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.token_file = Path(self.tmp.name) / ".plaid_token"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(plaid, "ENV_FILE",
                                                   Path(self.tmp.name) / "noenv"))
        self.stack.enter_context(mock.patch.object(plaid, "TOKEN_FILE", self.token_file))
        self.stack.enter_context(mock.patch.dict(os.environ, {
            "PLAID_CLIENT_ID": "cid", "PLAID_SECRET": "sec",
            "PLAID_ACCESS_TOKEN": "access-x"}))

    def tearDown(self):
        self.stack.close()
        plaid._cache.clear()
        plaid._history_cache.clear()
        self.tmp.cleanup()

    def http_error(self, body, code=400):
        return urllib.error.HTTPError(
            "https://sandbox.plaid.com/x", code, "Bad Request", {},
            io.BytesIO(body))

    def test_post_injects_keys_and_parses(self):
        payload = {"accounts": [{"account_id": "a1"}]}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as m:
            result = plaid.accounts()
        self.assertEqual(result, [{"account_id": "a1"}])
        req = m.call_args[0][0]
        body = json.loads(req.data)
        self.assertEqual(body["client_id"], "cid")
        self.assertEqual(body["secret"], "sec")
        self.assertEqual(body["access_token"], "access-x")

    def test_http_error_json_body(self):
        err = self.http_error(json.dumps(
            {"error_code": "INVALID_TOKEN", "error_message": "bad token"}).encode())
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(RuntimeError) as cm:
                plaid.accounts()
        self.assertIn("INVALID_TOKEN", str(cm.exception))
        self.assertIn("bad token", str(cm.exception))

    def test_http_error_invalid_api_keys_gets_env_hint(self):
        err = self.http_error(json.dumps(
            {"error_code": "INVALID_API_KEYS",
             "error_message": "invalid client_id or secret provided"}).encode())
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(RuntimeError) as cm:
                plaid.accounts()
        self.assertIn("PLAID_ENV", str(cm.exception))

    def test_http_error_non_json_body(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=self.http_error(b"not json", code=500)):
            with self.assertRaises(RuntimeError) as cm:
                plaid.accounts()
        self.assertIn("HTTP 500", str(cm.exception))

    def test_exchange_public_token(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(
                            {"access_token": "access-new"})) as m:
            self.assertEqual(plaid.exchange_public_token("public-x"),
                             "access-new")
        body = json.loads(m.call_args[0][0].data)
        self.assertEqual(body["public_token"], "public-x")

    def test_accounts_and_transactions_cached(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(
                            {"accounts": [], "transactions": []})) as m:
            plaid.accounts()
            plaid.accounts()
            plaid.transactions()
            plaid.transactions()
        # accounts once; transactions hits the recent and history windows
        self.assertEqual(m.call_count, 3)

    def test_transactions_split_capped_range(self):
        # a full-range response at the cap triggers a recursive split; the
        # halves' results replace it, with boundary ids deduped
        calls = []

        def fake_post(path, payload):
            calls.append(payload["start_date"] + ".." + payload["end_date"])
            if len(calls) == 1:
                return {"transactions": [{"transaction_id": str(i)}
                                         for i in range(100)]}
            if len(calls) == 2:
                return {"transactions": [{"transaction_id": f"a{i}"}
                                         for i in range(60)]}
            # second half overlaps the first on one boundary id
            return {"transactions": ([{"transaction_id": "a0"}]
                                     + [{"transaction_id": f"b{i}"}
                                        for i in range(59)])}
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            txns = plaid._fetch_all_transactions("2026-01-01", "2026-03-31")
        self.assertEqual(len(calls), 3)     # full range + two halves
        self.assertEqual(len(txns), 119)    # 60 + 60 - 1 deduped

    def test_transactions_split_on_total_transactions(self):
        # total_transactions is authoritative even below the 100-row cap
        calls = []

        def fake_post(path, payload):
            calls.append(1)
            if len(calls) == 1:
                return {"transactions": [{"transaction_id": "x"}],
                        "total_transactions": 5}
            return {"transactions": []}
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            txns = plaid._fetch_all_transactions("2026-01-01", "2026-03-31")
        self.assertEqual(len(calls), 3)  # full range + two halves
        self.assertEqual(txns, [])

    def test_transactions_fetches_recent_and_history_windows(self):
        # the recent slice and the history slice are fetched as separate
        # windows and merged newest first
        end = date.today()
        rs = (end - timedelta(days=plaid.RECENT_DAYS)).isoformat()
        fs = (end - timedelta(days=plaid.TXN_DAYS)).isoformat()
        calls = []

        def fake_post(path, payload):
            calls.append((payload["start_date"], payload["end_date"]))
            if payload["start_date"] == rs:
                return {"transactions": [
                    {"transaction_id": "r1", "date": str(end)}]}
            return {"transactions": [
                {"transaction_id": "h1", "date": fs}]}

        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            txns = plaid.transactions()
        self.assertEqual(calls, [(rs, str(end)), (fs, rs)])
        self.assertEqual([t["transaction_id"] for t in txns], ["r1", "h1"])

    def test_merge_dedupes_and_sorts_newest_first(self):
        # the boundary day belongs to both windows; it must appear once
        windows = [
            [{"transaction_id": "old", "date": "2026-10-01"},
             {"transaction_id": "bnd", "date": "2026-12-09"}],
            [{"transaction_id": "bnd", "date": "2026-12-09"},
             {"transaction_id": "new", "date": "2026-12-23"}],
        ]
        out = plaid._merge_transactions(*windows)
        self.assertEqual([t["transaction_id"] for t in out],
                         ["new", "bnd", "old"])

    def test_both_windows_cached_mean_no_api_calls(self):
        # prime both windows as fresh: an hourly refresh must not fetch
        end = date.today()
        rs = end - timedelta(days=plaid.RECENT_DAYS)
        fs = end - timedelta(days=plaid.TXN_DAYS)
        now = time.time()
        plaid._cache[f"plaid:txns:recent:{rs}:{end}"] = (
            now, [{"transaction_id": "r1"}])
        plaid._history_cache[f"plaid:txns:history:{fs}:{rs}"] = (
            now, [{"transaction_id": "h1"}])
        with mock.patch.object(plaid, "_post",
                               side_effect=AssertionError("must not fetch")):
            txns = plaid.transactions()
        self.assertEqual(sorted(t["transaction_id"] for t in txns),
                         ["h1", "r1"])

    def test_history_refetches_after_its_daily_ttl(self):
        # history older than its 24h TTL refetches; the recent slice,
        # still inside its 1h TTL, is served from cache
        end = date.today()
        rs = end - timedelta(days=plaid.RECENT_DAYS)
        fs = end - timedelta(days=plaid.TXN_DAYS)
        now = time.time()
        plaid._cache[f"plaid:txns:recent:{rs}:{end}"] = (
            now, [{"transaction_id": "r1", "date": str(end)}])
        plaid._history_cache[f"plaid:txns:history:{fs}:{rs}"] = (
            now - plaid.HISTORY_TTL - 1, [{"transaction_id": "stale"}])
        calls = []

        def fake_post(path, payload):
            calls.append(payload["start_date"])
            return {"transactions": [
                {"transaction_id": "h-new", "date": fs.isoformat()}]}

        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            txns = plaid.transactions()
        self.assertEqual(calls, [fs.isoformat()])  # only history refetched
        self.assertEqual(sorted(t["transaction_id"] for t in txns),
                         ["h-new", "r1"])

    def test_transactions_capped_single_day_range_stops(self):
        page = {"transactions": [{"transaction_id": str(i)}
                                 for i in range(100)]}
        with mock.patch.object(plaid, "_post", return_value=page) as m:
            txns = plaid._fetch_all_transactions("2026-10-01", "2026-10-02")
        self.assertEqual(len(txns), 100)
        self.assertEqual(m.call_count, 1)  # a one-day range can't split

    def test_transactions_stops_on_empty_page(self):
        with mock.patch.object(plaid, "_post",
                               return_value={"transactions": []}):
            self.assertEqual(plaid.transactions(), [])

    def test_transactions_missing_key_returns_empty(self):
        with mock.patch.object(plaid, "_post", return_value={}):
            self.assertEqual(plaid.transactions(), [])

    def test_institution_name(self):
        def fake_post(path, payload):
            if path == "/item/get":
                return {"item": {"institution_id": "ins_1"}}
            return {"institution": {"name": "Chase"}}
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            self.assertEqual(plaid.institution_name("access-x"), "Chase")

    def test_institution_name_is_per_token(self):
        names = {"access-chase": "Chase", "access-amex": "Amex"}

        def fake_post(path, payload):
            if path == "/item/get":
                return {"item": {"institution_id": payload["access_token"]}}
            return {"institution": {"name": names[payload["institution_id"]]}}
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            self.assertEqual(plaid.institution_name("access-chase"), "Chase")
            self.assertEqual(plaid.institution_name("access-amex"), "Amex")

    def test_institution_name_failure_cached_empty(self):
        calls = []

        def fake_post(path, payload):
            calls.append(path)
            raise RuntimeError("boom")
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            self.assertEqual(plaid.institution_name("access-x"), "")
            self.assertEqual(plaid.institution_name("access-x"), "")
        self.assertEqual(calls, ["/item/get"])  # failure cached for the TTL

    def test_institution_name_no_institution_id(self):
        with mock.patch.object(plaid, "_post", return_value={}):
            self.assertEqual(plaid.institution_name("access-x"), "")

    def test_institution_name_missing_name(self):
        def fake_post(path, payload):
            if path == "/item/get":
                return {"item": {"institution_id": "ins_1"}}
            return {"institution": {}}
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            self.assertEqual(plaid.institution_name("access-x"), "")

    def file_tokens_env(self):
        """Env without PLAID_ACCESS_TOKEN so the token file is used."""
        return mock.patch.dict(
            os.environ,
            {k: v for k, v in os.environ.items()
             if k != "PLAID_ACCESS_TOKEN"},
            clear=True)

    def test_accounts_merge_every_token(self):
        self.token_file.write_text('["access-1", "access-2"]')

        def fake_post(path, payload):
            return {"accounts": [{"account_id": payload["access_token"]}]}
        with self.file_tokens_env(), \
             mock.patch.object(plaid, "_post", side_effect=fake_post):
            accts = plaid.accounts()
        self.assertEqual([a["account_id"] for a in accts],
                         ["access-1", "access-2"])

    def test_transactions_merge_and_dedupe_every_token(self):
        self.token_file.write_text('["access-1", "access-2"]')

        def fake_post(path, payload):
            # both items report the same transaction id: kept only once
            return {"transactions": [
                        {"transaction_id": "shared"},
                        {"transaction_id": f"only-{payload['access_token'][-1]}"}],
                "total_transactions": 2}
        with self.file_tokens_env(), \
             mock.patch.object(plaid, "_post", side_effect=fake_post):
            txns = plaid.transactions()
        self.assertEqual(sorted(t["transaction_id"] for t in txns),
                         ["only-1", "only-2", "shared"])

    def free_port(self):
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_link_access_token_cancel(self):
        from src import plaid_link
        cancel = threading.Event()
        cancel.set()
        seen = []
        with mock.patch.object(plaid, "_post",
                               return_value={"link_token": "link-x"}), \
             mock.patch("webbrowser.open"):
            with self.assertRaises(RuntimeError):
                plaid_link.link_access_token(port=self.free_port(),
                                             cancel=cancel,
                                             status=seen.append,
                                             open_browser=False)
        self.assertTrue(any("Link page" in m for m in seen))

    def test_link_access_token_timeout(self):
        from src import plaid_link
        with mock.patch.object(plaid, "_post",
                               return_value={"link_token": "link-x"}), \
             mock.patch("webbrowser.open"):
            with self.assertRaises(RuntimeError):
                plaid_link.link_access_token(port=self.free_port(),
                                             timeout=0, open_browser=False)

    def test_reset_cache(self):
        plaid._cache["x"] = (time.time(), 1)
        plaid.reset_cache()
        self.assertEqual(plaid._cache, {})


class TestPlaidNormalization(unittest.TestCase):
    PLAID_ACCT = {
        "account_id": "a1", "name": "Plaid Credit Card", "mask": "1234",
        "type": "credit", "subtype": "credit card",
        "balances": {"available": 3800.0, "current": 1200.0, "limit": 5000.0},
    }

    def setUp(self):
        # institution lookup would hit the live API; keep these tests offline
        patcher = mock.patch.object(plaid, "institution_name", return_value="")
        patcher.start()
        self.addCleanup(patcher.stop)
        # a synthetic token in the env: never read the developer's real file
        env = mock.patch.dict(os.environ, {"PLAID_ACCESS_TOKEN": "access-t"})
        env.start()
        self.addCleanup(env.stop)
        # renames likewise come from a temp file, never the real one
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        names = mock.patch.object(plaid, "NAMES_FILE",
                                  Path(tmp.name) / ".plaid_names.json")
        names.start()
        self.addCleanup(names.stop)
    PLAID_TXN = {
        "transaction_id": "t1", "account_id": "a1", "amount": 50.0,
        "date": "2026-09-01", "name": "Uber", "merchant_name": "Uber HQ",
        "category": ["Travel", "Taxi"], "pending": False,
    }

    def test_normalized_accounts(self):
        with mock.patch.object(plaid, "_accounts_for",
                               return_value=[self.PLAID_ACCT]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["provider"], "Plaid")
        self.assertEqual(a["nickname"], "Credit Card")  # "Plaid " stripped
        self.assertEqual(a["display_name"], "")  # no local rename
        self.assertEqual(a["name"], "Credit Card ••1234")
        self.assertEqual(a["kind"], "credit")
        self.assertEqual(a["availableBalance"], 3800.0)
        self.assertEqual(a["creditLimit"], 5000.0)
        self.assertEqual(accounts.acct_label(a), "Plaid Credit")

    def test_normalized_accounts_derives_available_credit(self):
        # sandbox cards sometimes report available: null — derive from limit
        acct = dict(self.PLAID_ACCT,
                    balances={"available": None, "current": 410.0,
                              "limit": 2000.0})
        with mock.patch.object(plaid, "_accounts_for", return_value=[acct]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["availableBalance"], 1590.0)  # 2000 - 410
        self.assertEqual(a["currentBalance"], 410.0)

    def test_normalized_accounts_keeps_non_plaid_names(self):
        acct = dict(self.PLAID_ACCT, name="Chase Sapphire")
        with mock.patch.object(plaid, "_accounts_for", return_value=[acct]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["nickname"], "Chase Sapphire")

    def test_normalized_accounts_use_institution_name(self):
        with mock.patch.object(plaid, "institution_name",
                               return_value="Chase"), \
             mock.patch.object(plaid, "_accounts_for",
                               return_value=[self.PLAID_ACCT]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["provider"], "Chase")
        self.assertEqual(accounts.acct_label(a), "Chase Credit")

    def test_normalized_accounts_apply_local_rename(self):
        plaid.NAMES_FILE.write_text('{"a1": "Amex Card"}')
        with mock.patch.object(plaid, "_accounts_for",
                               return_value=[self.PLAID_ACCT]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["nickname"], "Amex Card")
        self.assertEqual(a["display_name"], "Amex Card")
        self.assertEqual(a["name"], "Amex Card ••1234")
        self.assertEqual(accounts.acct_label(a), "Amex Card")

    def test_transactions_flip_sign_sort_and_filter(self):
        old = dict(self.PLAID_TXN, transaction_id="old", date="2026-08-01",
                   amount=-20.0)   # Plaid negative = inflow -> +20
        new = dict(self.PLAID_TXN, transaction_id="new", date="2026-09-05",
                   amount=75.0)    # Plaid positive = outflow -> -75
        other = dict(self.PLAID_TXN, transaction_id="other", account_id="a2")
        with mock.patch.object(plaid, "transactions",
                               return_value=[old, new, other]):
            txns = plaid.normalized_transactions("a1")
        self.assertEqual([t["id"] for t in txns], ["new", "old"])  # newest first
        self.assertEqual(txns[0]["amount"], -75.0)
        self.assertEqual(txns[1]["amount"], 20.0)

    def test_transactions_category_pending_and_defaults(self):
        t = dict(self.PLAID_TXN, pending=True, category=[],
                 name=None, merchant_name=None)
        with mock.patch.object(plaid, "transactions", return_value=[t]):
            txn = plaid.normalized_transactions()[0]
        self.assertEqual(txn["status"], "pending")
        self.assertEqual(txn["categoryData"]["name"], "")
        self.assertEqual(txn["note"], "")
        self.assertEqual(txn["categoryData"]["name"], "")

    def test_transactions_most_specific_category(self):
        with mock.patch.object(plaid, "transactions",
                               return_value=[self.PLAID_TXN]):
            txn = plaid.normalized_transactions()[0]
        self.assertEqual(txn["categoryData"]["name"], "Taxi")
        self.assertEqual(txn["status"], "posted")


if __name__ == "__main__":
    unittest.main()
