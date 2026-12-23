#!/usr/bin/env python3
"""Tests for keys.py: keypress handling."""

import time
import unittest
from unittest import mock

from src import keys
from src import properties
from src import state
from src.terminal import strip
from src import views
from src.tests.support import (SAMPLE_ACCT, FakeSelect, reset_ui, sample_data,
                           set_state)


class TestKeys(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())
        props = mock.patch.object(properties, "load", return_value=[])
        props.start()
        self.addCleanup(props.stop)

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def press(self, ch, rest, readable=True):
        """Simulate one keypress; rest = bytes os.read returns for the tail."""
        with mock.patch("os.read", side_effect=rest):
            keys.handle_key(ch, 0, FakeSelect(readable))

    def test_enter_opens_detail(self):
        self.press("\r", [], readable=False)
        self.assertEqual(state._ui["view"], "detail")

    def test_down_at_last_account_requests_page_scroll(self):
        # one account: the selection is already on the last one, so ↓
        # requests a page scroll instead of clamping
        self.press("\x1b", [b"[", b"B"])  # down
        self.assertEqual(state._ui["scroll"], 1)
        self.assertEqual(state._ui["sel"], 0)

    def test_down_moves_selection_before_scrolling(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Savings 4242"), [])]
        set_state(data=two, fetched_at=time.time())
        self.press("\x1b", [b"[", b"B"])  # down: sel 0 -> 1
        self.assertEqual(state._ui["sel"], 1)
        self.assertEqual(state._ui["scroll"], 0)
        self.press("\x1b", [b"[", b"B"])  # down at the end: scroll request
        self.assertEqual(state._ui["scroll"], 1)

    def test_up_moves_selection_up(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Savings 4242"), [])]
        set_state(data=two, fetched_at=time.time())
        state._ui["sel"] = 1
        self.press("\x1b", [b"[", b"A"])  # up: selection moves
        self.assertEqual(state._ui["sel"], 0)
        self.press("\x1b", [b"[", b"A"])  # up at the top: stays put
        self.assertEqual(state._ui["sel"], 0)

    def test_down_continues_into_properties(self):
        # the real-estate rows take part in selection: ↓ walks from the
        # last account straight onto the properties
        with mock.patch.object(properties, "load",
                               return_value=[{"address": "123 Sample St"}]):
            self.press("\x1b", [b"[", b"B"])  # down: account -> property
            self.assertEqual(state._ui["sel"], 1)
            self.assertEqual(state._ui["scroll"], 0)
            self.press("\x1b", [b"[", b"B"])  # down at the very bottom
            self.assertEqual(state._ui["scroll"], 1)

    def test_enter_on_property_opens_detail(self):
        with mock.patch.object(properties, "load",
                               return_value=[{"address": "123 Sample St"}]):
            state._ui["sel"] = 1  # the property row, past the one account
            self.press("\r", [], readable=False)
            self.assertEqual(state._ui["view"], "detail")
            self.assertEqual(state._ui["offset"], 0)

    def test_page_switch_resets_list_scroll(self):
        state._ui["list_off"] = 4
        state._ui["scroll"] = 1
        self.press("\x1b", [b"[", b"C"])  # right -> taxes page
        self.assertEqual(state._ui["list_off"], 0)
        self.assertEqual(state._ui["scroll"], 0)

    def test_right_switches_to_taxes_page(self):
        self.press("\x1b", [b"[", b"C"])
        self.assertEqual(state._ui["page"], "taxes")
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("TAXES", text)
        self.assertNotIn("CASH (", text)  # section title gone, not the top bar
        # the Taxes tab is now the selected one in the top bar
        self.assertIn("[Taxes]", text)

    def test_right_cycles_to_connect_and_wraps(self):
        self.press("\x1b", [b"[", b"C"])  # -> taxes
        self.assertEqual(state._ui["page"], "taxes")
        self.press("\x1b", [b"[", b"C"])  # -> connect tab
        self.assertEqual(state._ui["page"], "connect")
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("[Connect]", text)
        self.assertIn("CONNECT ACCOUNT", text)
        self.press("\x1b", [b"[", b"C"])  # -> wraps back to finance
        self.assertEqual(state._ui["page"], "finance")

    def test_left_from_connect_goes_to_taxes(self):
        state._ui["page"] = "connect"
        self.press("\x1b", [b"[", b"D"])  # left
        self.assertEqual(state._ui["page"], "taxes")

    def test_left_wraps_from_finance_to_connect(self):
        self.press("\x1b", [b"[", b"D"])  # left at the first tab: wraps
        self.assertEqual(state._ui["page"], "connect")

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
        self.press("\x1b", [b"[", b"A"])  # up at top: stays put
        self.assertEqual(state._ui["sel"], 0)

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

    def test_detail_up_at_top_stays(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="cc-1",
                                     nickname="Card 1111", kind="credit",
                                     currentBalance=-5.0), [])]
        set_state(data=two, fetched_at=time.time())
        state._ui["view"] = "detail"
        state._ui["sel"] = 1
        self.press("\x1b", [b"[", b"A"])  # up at offset 0: stays put
        self.assertEqual(state._ui["offset"], 0)
        self.assertEqual(state._ui["sel"], 1)
        self.press("\x1b", [b"[", b"B"])  # down: scrolls
        self.assertEqual(state._ui["offset"], 1)

    def test_enter_on_connect_tab_starts_linking(self):
        state._ui["page"] = "connect"
        with mock.patch.object(keys, "start_linking") as m:
            self.press("\r", [], readable=False)
        m.assert_called_once()
        self.assertEqual(state._ui["view"], "list")  # mocked: nothing else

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
