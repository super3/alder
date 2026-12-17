#!/usr/bin/env python3
"""Tests for linking.py: the in-app Plaid Link flow."""

import threading
import time
import unittest
from unittest import mock

from alder import keys
from alder import linking
from alder import plaid
from alder import plaid_link
from alder import state
from alder import views
from alder.terminal import strip
from tests.support import reset_ui, sample_data, set_state


class TestLinking(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)
        reset_ui()

    def press(self, ch, rest, readable=True):
        from tests.support import FakeSelect
        with mock.patch("os.read", side_effect=rest):
            keys.handle_key(ch, 0, FakeSelect(readable))

    def wait_flag(self, key, timeout=3.0):
        deadline = time.time() + timeout
        while not state._link[key] and time.time() < deadline:
            time.sleep(0.02)
        return state._link[key]

    def test_a_opens_linking_and_completes(self):
        with mock.patch.object(plaid_link, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache") as rc, \
             mock.patch.object(linking, "fetch_data") as fd:
            self.press("a", [], readable=False)
            self.assertEqual(state._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            linking.check_link()
            self.assertEqual(state._ui["view"], "list")
            m.assert_called_once()
            rc.assert_called_once()
            fd.assert_called_once()

    def test_enter_on_topbar_option_connects(self):
        with mock.patch.object(plaid_link, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(linking, "fetch_data"):
            state._ui["sel"] = -1
            self.press("\r", [], readable=False)
            self.assertEqual(state._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_enter_on_topbar_option_connects_from_taxes(self):
        with mock.patch.object(plaid_link, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(linking, "fetch_data"):
            state._ui["page"] = "taxes"
            state._ui["sel"] = -1
            self.press("\r", [], readable=False)
            self.assertEqual(state._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_enter_on_topbar_option_in_detail_connects(self):
        with mock.patch.object(plaid_link, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(linking, "fetch_data"):
            state._ui["view"] = "detail"
            state._ui["sel"] = -1
            state._ui["dsel"] = 0
            self.press("\r", [], readable=False)
            self.assertEqual(state._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_link_survives_fetch_failure(self):
        # a failed data fetch after a successful link must not fail the link
        with mock.patch.object(plaid_link, "link_access_token",
                               return_value="access-new"), \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(linking, "fetch_data",
                               side_effect=RuntimeError("api down")):
            self.press("a", [], readable=False)
            self.assertTrue(self.wait_flag("done"))
            linking.check_link()
            self.assertEqual(state._ui["view"], "list")

    def test_link_error_stays_until_esc(self):
        with mock.patch.object(plaid_link, "link_access_token",
                               side_effect=RuntimeError("plaid down")):
            self.press("a", [], readable=False)
            self.assertTrue(self.wait_flag("error"))
            linking.check_link()
            self.assertEqual(state._ui["view"], "linking")
            text = "\n".join(strip(l) for l in views.build_screen())
            self.assertIn("plaid down", text)
            self.assertIn("CONNECT ACCOUNT", text)
            self.press("\x1b", [], readable=False)
            self.assertEqual(state._ui["view"], "list")

    def test_esc_cancels_active_link(self):
        def slow_link(status=None, cancel=None, **kw):
            cancel.wait(3)
            raise RuntimeError("cancelled")
        with mock.patch.object(plaid_link, "link_access_token",
                               side_effect=slow_link):
            self.press("a", [], readable=False)
            time.sleep(0.05)
            self.press("\x1b", [], readable=False)  # esc -> cancel.set()
            self.assertTrue(self.wait_flag("cancelled"))
            linking.check_link()
            self.assertEqual(state._ui["view"], "list")

    def test_a_ignored_in_detail_view(self):
        state._ui["view"] = "detail"
        self.press("a", [], readable=False)
        self.assertEqual(state._ui["view"], "detail")

    def test_a_connects_from_taxes(self):
        with mock.patch.object(plaid_link, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(linking, "fetch_data"):
            state._ui["page"] = "taxes"
            self.press("a", [], readable=False)
            self.assertEqual(state._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_arrows_ignored_while_linking(self):
        state._ui["view"] = "linking"
        state._ui["sel"] = 0
        self.press("\x1b", [b"[", b"B"])  # down: no selection movement
        self.assertEqual(state._ui["sel"], 0)
        self.press("\x1b", [b"[", b"C"])  # right: no page switch mid-link
        self.assertEqual(state._ui["page"], "finance")

    def test_left_arrow_cancels_like_esc(self):
        cancel = threading.Event()
        state._link.update(cancel=cancel)
        state._ui["view"] = "linking"
        self.press("\x1b", [b"[", b"D"])
        self.assertTrue(cancel.is_set())

    def test_check_link_ignores_other_views(self):
        state._link["done"] = True
        linking.check_link()
        self.assertEqual(state._ui["view"], "list")

    def test_linking_view_status_and_error(self):
        state._ui["view"] = "linking"
        state._link.update(status="Link page at http://127.0.0.1:8765/")
        lines = views.build_screen()
        for l in lines:
            self.assertLessEqual(len(strip(l)), 100)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("CONNECT ACCOUNT", text)
        self.assertIn("Link page at", text)
        self.assertIn("esc cancel", text)
        state._link.update(status="", error="boom")
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("boom", text)
        self.assertIn("esc back", text)


if __name__ == "__main__":
    unittest.main()
