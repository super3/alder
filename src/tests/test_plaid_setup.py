#!/usr/bin/env python3
"""Tests for plaid_setup.py: the one-time Plaid setup CLI."""

import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from src import plaid
from src import plaid_setup


class TestPlaidSetup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.token_file = Path(self.tmp.name) / ".plaid_token"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(plaid, "TOKEN_FILE",
                                                   self.token_file))
        # renames stay in the temp dir too: show() reads the names file
        self.stack.enter_context(mock.patch.object(
            plaid, "NAMES_FILE", Path(self.tmp.name) / ".plaid_names.json"))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_save_token_sets_mode_600(self):
        plaid_setup.save_token("access-y")
        self.assertEqual(json.loads(self.token_file.read_text()), ["access-y"])
        self.assertEqual(oct(self.token_file.stat().st_mode & 0o777), "0o600")

    def test_show_prints_accounts(self):
        acct = {"name": "Credit Card ••1234", "kind": "credit",
                "availableBalance": 3800.0}
        buf = io.StringIO()
        with mock.patch.object(plaid, "load_tokens",
                               return_value=["access-sandbox-1234567890"]), \
             mock.patch.object(plaid, "normalized_accounts",
                               return_value=[acct]), \
             contextlib.redirect_stdout(buf):
            plaid_setup.show()
        text = buf.getvalue()
        self.assertIn("access token: access-s\u2026", text)
        self.assertIn("connected accounts", text)
        self.assertIn("Credit Card", text)
        self.assertIn("$3,800.00", text)

    def test_show_applies_local_renames(self):
        # the CLI shows the same renamed label the dashboard shows
        acct = {"id": "a1", "name": "Credit Card ••1234", "kind": "credit",
                "availableBalance": 3800.0}
        plaid.NAMES_FILE.write_text('{"a1": "Sample Card"}')
        buf = io.StringIO()
        with mock.patch.object(plaid, "load_tokens",
                               return_value=["access-sandbox-1234567890"]), \
             mock.patch.object(plaid, "normalized_accounts",
                               return_value=[acct]), \
             contextlib.redirect_stdout(buf):
            plaid_setup.show()
        self.assertIn("Sample Card", buf.getvalue())

    def test_main_no_args_prints_usage(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(plaid_setup.main([]), 1)
        self.assertIn("--link", buf.getvalue())

    def test_main_link_and_show_flags(self):
        with mock.patch.object(plaid_setup, "do_link") as dl, \
             mock.patch.object(plaid_setup, "show") as sh:
            self.assertEqual(plaid_setup.main(["--link"]), 0)  # link + show
            self.assertEqual(plaid_setup.main(["--show"]), 0)
        dl.assert_called_once()
        self.assertEqual(sh.call_count, 2)

    def test_main_exchanges_and_saves_token(self):
        buf = io.StringIO()
        with mock.patch.object(plaid, "exchange_public_token",
                               return_value="access-y"), \
             mock.patch.object(plaid, "load_tokens",
                               return_value=["access-y"]), \
             mock.patch.object(plaid, "normalized_accounts",
                               return_value=[]), \
             contextlib.redirect_stdout(buf):
            self.assertEqual(plaid_setup.main(["public-x"]), 0)
        self.assertEqual(json.loads(self.token_file.read_text()), ["access-y"])

    def test_main_runtime_error_exits_1(self):
        err = io.StringIO()
        with mock.patch.object(plaid, "exchange_public_token",
                               side_effect=RuntimeError("bad token")), \
             contextlib.redirect_stderr(err):
            self.assertEqual(plaid_setup.main(["public-x"]), 1)
        self.assertIn("bad token", err.getvalue())

    def test_do_link_end_to_end(self):
        """Simulate the browser: GET page, 404, bad POST, good POST."""
        import urllib.request

        responses = {"/link/token/create": {"link_token": "link-x"},
                     "/item/public_token/exchange": {"access_token": "access-y"}}

        seen_payloads = []

        def fake_post(path, payload):
            seen_payloads.append((path, payload))
            return responses[path]

        def browse(url):
            with urllib.request.urlopen(url, timeout=5) as r:
                html = r.read().decode()
            self.assertIn("link-x", html)
            try:
                urllib.request.urlopen(url + "nope", timeout=5)
                self.fail("expected 404")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 404)
            req = urllib.request.Request(
                url + "public-token", data=b"not-json",
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                self.assertFalse(json.loads(r.read())["ok"])
            req = urllib.request.Request(
                url + "public-token",
                data=json.dumps({"public_token": "public-x"}).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                self.assertTrue(json.loads(r.read())["ok"])

        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()

        buf = io.StringIO()
        with mock.patch.object(plaid, "_post", side_effect=fake_post), \
             mock.patch("webbrowser.open", side_effect=browse), \
             contextlib.redirect_stdout(buf):
            plaid_setup.do_link(port=port)
        self.assertEqual(json.loads(self.token_file.read_text()), ["access-y"])
        # the link-token payload must carry every field Plaid requires
        link_payload = dict(seen_payloads)["/link/token/create"]
        for field in ("client_name", "country_codes", "language",
                      "products", "user"):
            self.assertIn(field, link_payload)
        self.assertEqual(link_payload["products"], ["transactions"])

    def test_do_link_waits_for_late_token(self):
        """Token arrives after the wait loop started (covers the loop body)."""
        import socket
        import threading
        import urllib.request

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()

        def post_token(url):
            time.sleep(0.3)  # let do_link enter its wait loop first
            req = urllib.request.Request(
                url + "public-token",
                data=json.dumps({"public_token": "public-x"}).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5):
                pass

        def fake_open(url):
            threading.Thread(target=post_token, args=(url,),
                             daemon=True).start()

        with mock.patch.object(
                plaid, "_post",
                side_effect=lambda path, payload: {
                    "/link/token/create": {"link_token": "link-x"},
                    "/item/public_token/exchange": {"access_token": "access-y"},
                }[path]), \
             mock.patch("webbrowser.open", side_effect=fake_open), \
             contextlib.redirect_stdout(io.StringIO()):
            plaid_setup.do_link(port=port)
        self.assertEqual(json.loads(self.token_file.read_text()), ["access-y"])

    def test_do_link_keyboard_interrupt(self):
        with mock.patch.object(plaid, "_post",
                               return_value={"link_token": "link-x"}), \
             mock.patch("webbrowser.open", side_effect=KeyboardInterrupt), \
             contextlib.redirect_stdout(io.StringIO()):
            import socket
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
            s.close()
            plaid_setup.do_link(port=port)  # must not raise

    def test_do_link_busy_port_raises_runtime_error(self):
        # a busy port (another dashboard, or a stale server) surfaces as
        # a readable error the CLI can print, not a raw socket traceback
        import socket
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", 0))
        port = blocker.getsockname()[1]
        blocker.listen(1)
        self.addCleanup(blocker.close)
        with mock.patch.object(plaid, "_post",
                               return_value={"link_token": "link-x"}), \
             self.assertRaises(RuntimeError) as cm:
            plaid_setup.do_link(port=port)
        self.assertIn(str(port), str(cm.exception))


class TestPlaidSetupEntry(unittest.TestCase):
    def test_module_runs_as_main(self):
        import runpy
        with mock.patch.object(sys, "argv",
                               ["plaid_setup.py", "--show"]), \
             mock.patch.object(plaid, "load_tokens",
                               return_value=["access-sandbox-xyz"]), \
             mock.patch.object(plaid, "normalized_accounts", return_value=[]), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                runpy.run_path(plaid_setup.__file__, run_name="__main__")
        self.assertEqual(cm.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
