#!/usr/bin/env python3
"""Tests for mercury.py: the Mercury API client."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import cache
from src import mercury
from src.tests.support import FakeResponse


class TestMercuryClient(unittest.TestCase):
    def test_load_token_from_env(self):
        with mock.patch.dict(os.environ, {"MERCURY_API_TOKEN": "sk_test"}):
            self.assertEqual(mercury.load_token(), "sk_test")

    def test_load_token_missing_raises(self):
        env = {k: v for k, v in os.environ.items()
               if k != "MERCURY_API_TOKEN"}
        # point _env_file at an empty dir so no .env is found
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(mercury, "_env_file",
                               return_value=Path("/tmp/no-such-dir/.env")):
            with self.assertRaises(RuntimeError):
                mercury.load_token()

    def test_cache_ttl_is_one_hour(self):
        self.assertEqual(mercury.CACHE_TTL, 3600)

    def test_env_file_points_at_app_root(self):
        with mock.patch.object(mercury, "app_root",
                               return_value=Path("/tmp/fake-root")):
            self.assertEqual(mercury._env_file(),
                             Path("/tmp/fake-root/.env"))


class TestMercuryHttp(unittest.TestCase):
    def setUp(self):
        mercury._cache.clear()
        self.env = mock.patch.dict(os.environ, {"MERCURY_API_TOKEN": "sk_test"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        mercury._cache.clear()

    def test_get_sends_auth_header_and_parses(self):
        payload = {"accounts": [{"id": "a"}]}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as m:
            result = mercury.accounts()
        self.assertEqual(result, [{"id": "a"}])
        req = m.call_args[0][0]
        self.assertEqual(req.get_header("Authorization"), "Bearer sk_test")
        self.assertIn("api.mercury.com", req.full_url)

    def test_transactions_include_params(self):
        payload = {"transactions": [{"id": "t"}]}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as m:
            result = mercury.transactions("abc", limit=7)
        self.assertEqual(result, [{"id": "t"}])
        self.assertIn("accountId=abc", m.call_args[0][0].full_url)
        self.assertIn("limit=7", m.call_args[0][0].full_url)

    def test_cache_hit_avoids_second_call(self):
        payload = {"transactions": [{"id": "t"}]}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as m:
            first = mercury.transactions("x", limit=5)
            second = mercury.transactions("x", limit=5)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(first, second)

    def test_load_token_from_env_file(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / ".env").write_text("MERCURY_API_TOKEN=file_tok\n")
            with mock.patch.object(mercury, "_env_file",
                                   return_value=Path(d) / ".env"), \
                 mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(mercury.load_token(), "file_tok")

    def test_cache_expiry_refetches(self):
        payload = {"transactions": []}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as m, \
             mock.patch.object(cache.time, "time",
                               side_effect=[0, 1, 100000]):
            mercury.transactions("x")   # miss -> fetch
            mercury.transactions("x")   # hit (1s later)
            mercury.transactions("x")   # expired -> refetch
        self.assertEqual(m.call_count, 2)


if __name__ == "__main__":
    unittest.main()
