#!/usr/bin/env python3
"""Tests for keys.py: keypress handling."""

import time
import unittest
from unittest import mock

from alder import keys
from alder import state
from alder.terminal import strip
from alder import views
from tests.support import (SAMPLE_ACCT, FakeSelect, reset_ui, sample_data,
                           set_state)


class TestKeys(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def press(self, ch, rest, readable=True):
        """Simulate one keypress; rest = bytes os.read returns for the tail."""
        with mock.patch("os.read", side_effect=rest):
            keys.handle_key(ch, 0, FakeSelect(readable))

    def test_enter_opens_detail(self):
        self.press("\r", [], readable=False)
        self.assertEqual(state._ui["view"], "detail")

    def test_right_switches_to_taxes_page(self):
        self.press("\x1b", [b"[", b"C"])
        self.assertEqual(state._ui["page"], "taxes")
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("TAXES", text)
        self.assertNotIn("CASH (", text)  # section title gone, not the top bar
        # the Taxes tab is now the selected one in the top bar
        self.assertIn("[Taxes]", text)

    def test_right_wraps_back_to_finance(self):
        self.press("\x1b", [b"[", b"C"])  # -> taxes
        self.press("\x1b", [b"[", b"C"])  # -> finance
        self.assertEqual(state._ui["page"], "finance")

    def test_left_from_finance_goes_to_taxes(self):
        self.press("\x1b", [b"[", b"D"])
        self.assertEqual(state._ui["page"], "taxes")

    def test_right_in_detail_does_nothing(self):
        self.press("\r", [], readable=False)  # open detail
        self.press("\x1b", [b"[", b"C"])      # right inside detail
        self.assertEqual(state._ui["view"], "detail")
        self.assertEqual(state._ui["page"], "finance")

    def test_enter_on_taxes_page_does_nothing(self):
        self.press("\x1b", [b"[", b"C"])  # -> taxes
        self.press("\r", [], readable=False)
        self.assertEqual(state._ui["view"], "list")

    def test_esc_returns_to_list(self):
        state._ui["view"] = "detail"
        self.press("\x1b", [], readable=False)  # bare ESC, no tail bytes
        self.assertEqual(state._ui["view"], "list")

    def test_down_moves_selection_and_clamps(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Care • 0000"), [])]
        set_state(data=two, fetched_at=time.time())
        self.press("\x1b", [b"[", b"B"])  # down
        self.assertEqual(state._ui["sel"], 1)
        self.press("\x1b", [b"[", b"A"])  # up
        self.assertEqual(state._ui["sel"], 0)
        self.press("\x1b", [b"[", b"A"])  # up at top: the top-bar option
        self.assertEqual(state._ui["sel"], -1)
        self.press("\x1b", [b"[", b"A"])  # up again: stays on the option
        self.assertEqual(state._ui["sel"], -1)

    def test_up_to_topbar_on_taxes_page_too(self):
        state._ui["page"] = "taxes"
        self.press("\x1b", [b"[", b"A"])  # the option lives on both pages
        self.assertEqual(state._ui["sel"], -1)
        self.press("\x1b", [b"[", b"B"])  # down: back into the page
        self.assertEqual(state._ui["sel"], 0)

    def test_down_from_topbar_returns_to_list(self):
        state._ui["sel"] = -1
        self.press("\x1b", [b"[", b"B"])
        self.assertEqual(state._ui["sel"], 0)

    def test_esc_leaves_topbar_option(self):
        state._ui["sel"] = -1
        self.press("\x1b", [], readable=False)
        self.assertEqual(state._ui["sel"], 0)

    def test_left_right_leave_topbar_without_page_change(self):
        state._ui["sel"] = -1
        self.press("\x1b", [b"[", b"C"])  # right
        self.assertEqual(state._ui["sel"], 0)
        self.assertEqual(state._ui["page"], "finance")
        state._ui["sel"] = -1
        self.press("\x1b", [b"[", b"D"])  # left
        self.assertEqual(state._ui["sel"], 0)
        self.assertEqual(state._ui["page"], "finance")

    def test_down_clamps_at_navigable_count(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan",
                    kind="loan")
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit")
        set_state(data=sample_data() + [(loan, []), (cc, [])],
                  fetched_at=time.time())
        self.press("\x1b", [b"[", b"B"])  # down -> sel 1 (the credit card)
        self.assertEqual(state._ui["sel"], 1)
        self.press("\x1b", [b"[", b"B"])  # down -> clamped (loan not navigable)
        self.assertEqual(state._ui["sel"], 1)

    def test_detail_up_down_scroll(self):
        state._ui["view"] = "detail"
        state._ui["offset"] = 3
        self.press("\x1b", [b"[", b"A"])  # up: scroll
        self.assertEqual(state._ui["offset"], 2)
        self.press("\x1b", [b"[", b"B"])  # down: scroll
        self.assertEqual(state._ui["offset"], 3)

    def test_detail_up_at_top_reaches_option(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="cc-1",
                                     nickname="Card 1111", kind="credit",
                                     currentBalance=-5.0), [])]
        set_state(data=two, fetched_at=time.time())
        state._ui["view"] = "detail"
        state._ui["sel"] = 1
        self.press("\x1b", [b"[", b"A"])  # up at offset 0: top-bar option
        self.assertEqual(state._ui["sel"], -1)
        self.assertEqual(state._ui["dsel"], 1)
        self.press("\x1b", [b"[", b"A"])  # up again: stays on the option
        self.assertEqual(state._ui["sel"], -1)
        self.press("\x1b", [b"[", b"B"])  # down: back to the account
        self.assertEqual(state._ui["sel"], 1)

    def test_left_arrow_returns_to_list(self):
        state._ui["view"] = "detail"
        self.press("\x1b", [b"[", b"D"])
        self.assertEqual(state._ui["view"], "list")

    def test_read_error_treated_as_bare_escape(self):
        state._ui["view"] = "detail"
        with mock.patch("os.read", side_effect=OSError("gone")):
            keys.handle_key("\x1b", 0, FakeSelect(True))
        self.assertEqual(state._ui["view"], "list")


if __name__ == "__main__":
    unittest.main()
