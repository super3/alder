#!/usr/bin/env python3
"""Tests for views.py: sections, views, top bar, and frame rendering."""

import io
import contextlib
import time
import unittest
from unittest import mock

from src import properties
from src import state
from src import views
from src.accounts import is_cash
from src.terminal import BOLD, CYAN, DIM, RESET, strip
from src.tests.support import (SAMPLE_ACCT, SAMPLE_TXN, reset_ui, sample_data,
                           set_state)


class TestViews(unittest.TestCase):
    def setUp(self):
        reset_ui()
        # never read the developer's real properties file
        props = mock.patch.object(properties, "load", return_value=[])
        props.start()
        self.addCleanup(props.stop)
        self.size_patcher = mock.patch.object(
            views, "screen_size", lambda: (100, 30))
        self.size_patcher.start()

    def tearDown(self):
        self.size_patcher.stop()
        set_state(data=None, error=None, fetched_at=None)

    def assert_rows_fit(self, lines, width=100):
        for l in lines:
            self.assertLessEqual(len(strip(l)), width,
                                 f"row overflows: {strip(l)!r}")

    def test_list_view_renders_accounts(self):
        set_state(data=sample_data(), fetched_at=time.time())
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("CASH ($9,752.81)", text)
        self.assertIn("Mercury Checking", text)
        self.assertIn("$9,752.81", text)

    def test_list_view_shows_connect_tab(self):
        set_state(data=sample_data(), fetched_at=time.time())
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Connect", text)

    def test_list_view_shows_tracked_properties(self):
        set_state(data=sample_data(), fetched_at=time.time())
        with mock.patch.object(properties, "load",
                               return_value=[{"label": "Primary home",
                                              "address": "123 Sample St",
                                              "value": 412000},
                                             {"address": "9 Elsewhere Rd"}]):
            lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("REAL ESTATE (2)", text)
        self.assertIn("Primary home", text)
        self.assertIn("123 Sample St", text)
        self.assertIn("$412,000", text)
        self.assertIn("9 Elsewhere Rd", text)

    def test_selection_scrolls_real_estate_into_view(self):
        # small screen: moving the selection onto the last property must
        # scroll it into view — ↓ walks from the accounts onto the real
        # estate rows and the view follows the selection
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Savings 4242"), [])]
        set_state(data=two, fetched_at=time.time())
        props = [{"address": f"{i} Sample St", "label": f"Property {i}"}
                 for i in range(3)]
        with mock.patch.object(properties, "load", return_value=props):
            with mock.patch.object(views, "screen_size",
                                   lambda: (100, 12)):
                state._ui["sel"] = 4  # 2 accounts + the last of 3 props
                lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("2 Sample St", text)      # the selected property
        self.assertNotIn("0 Sample St", text)   # the first scrolled off
        self.assertLessEqual(len(lines), 12)
        # the selection marker sits on the property row
        marked = [l for l in (strip(x) for x in lines) if "›" in l]
        self.assertTrue(any("2 Sample St" in l for l in marked))

    def test_scroll_request_pages_the_list(self):
        # a +1 scroll request (as ↓ at the last account sets it) moves a
        # full page down; the request is consumed by the view
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Savings 4242"), [])]
        set_state(data=two, fetched_at=time.time())
        with mock.patch.object(properties, "load",
                               return_value=[{"address": "123 Sample St",
                                              "label": "Primary home"}]):
            with mock.patch.object(views, "screen_size",
                                   lambda: (100, 12)):
                state._ui["scroll"] = 1
                views.build_screen()
                self.assertEqual(state._ui["scroll"], 0)  # consumed
                first = state._ui["list_off"]
                self.assertGreater(first, 0)               # moved down
                state._ui["scroll"] = -1
                views.build_screen()
                self.assertEqual(state._ui["list_off"], 0)  # back to top

    def test_list_off_clamped_when_content_fits(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state._ui["list_off"] = 50
        lines = views.build_screen()  # 100x30: one account fits easily
        self.assertEqual(state._ui["list_off"], 0)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Mercury Checking", text)  # nothing scrolled away

    def test_real_estate_hidden_when_none_tracked(self):
        # setUp patches load to []: the section stays out of the way
        set_state(data=sample_data(), fetched_at=time.time())
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertNotIn("REAL ESTATE", text)

    def test_taxes_view_shows_connect_tab(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state._ui["page"] = "taxes"
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Connect", text)

    def test_detail_view_shows_connect_tab(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state._ui["view"] = "detail"
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Connect", text)

    def test_connect_view_renders_prompt(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state._ui["page"] = "connect"
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("CONNECT ACCOUNT", text)
        self.assertIn("Plaid Link", text)
        self.assertIn("[Connect]", text)  # the tab is the active one

    def test_detail_view_shows_transactions(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state._ui["view"] = "detail"
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("TRANSACTIONS", text)
        self.assertIn("TEST MERCHANT", text)
        self.assertIn("-50.00", text)

    def test_loading_state(self):
        set_state(data=None, error=None)
        lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("LOADING", text)

    def test_error_state(self):
        set_state(data=None, error="boom")
        lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("ERROR", text)
        self.assertIn("boom", text)

    def test_taxes_section_blank_placeholder(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state._ui["page"] = "taxes"
        lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("TAXES", text)
        self.assertIn("no tax transactions", text)
        self.assertIn("TAXES ($0.00)", text)  # empty section still totals

    def test_taxes_section_lists_tax_transactions(self):
        tax_txn = dict(SAMPLE_TXN, amount=-2500.0, status="sent",
                       categoryData={"name": "Taxes"},
                       counterpartyName="IRS",
                       postedAt="2026-09-01T12:00:00Z")
        other = dict(SAMPLE_TXN, amount=-50.0,
                     categoryData={"name": "Food"})
        set_state(data=[(SAMPLE_ACCT, [tax_txn, other])],
                  fetched_at=time.time())
        state._ui["page"] = "taxes"
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("TAXES ($2,500.00)", text)
        self.assertIn("IRS", text)
        # non-tax transactions stay out of the taxes section
        self.assertEqual(text.count("TEST MERCHANT"), 0)

    def test_taxes_section_caps_and_sorts(self):
        txns = [dict(SAMPLE_TXN, amount=-10.0 - i,
                     categoryData={"name": "Taxes"},
                     postedAt=f"2026-09-{i + 1:02d}T12:00:00Z",
                     bankDescription=f"tax payment {i}")
                for i in range(10)]
        set_state(data=[(SAMPLE_ACCT, txns)], fetched_at=time.time())
        state._ui["page"] = "taxes"
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("… and 2 more", text)      # 8 shown, 2 folded
        self.assertIn("TAXES ($145.00)", text)   # 10+11+...+19
        # newest first: Sep 10 shown before Sep 03 (the 8 visible rows)
        self.assertLess(text.index("tax payment 9"),
                        text.index("tax payment 2"))

    def test_credit_cards_live_in_credit_section(self):
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", currentBalance=500.0,
                  availableBalance=19000.0)
        set_state(data=sample_data() + [(cc, [])], fetched_at=time.time())
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("CREDIT CARDS ($500.00)", text)
        self.assertNotIn("19,000.00", text)  # available credit is not shown
        self.assertIn("Mercury Card", text)
        self.assertNotIn("no credit cards", text)
        # the card stays out of the CASH total
        self.assertIn("CASH ($9,752.81)", text)

    def test_credit_card_opens_in_detail_view(self):
        cc = dict(SAMPLE_ACCT, id="cc-1", provider="Chase",
                  nickname="Credit Card 0000", kind="credit",
                  accountNumber="", currentBalance=-600.33,
                  availableBalance=19600.33)
        txn = dict(SAMPLE_TXN, counterpartyName="Amazon",
                   categoryData={"name": "Shops"})
        set_state(data=sample_data() + [(cc, [txn])], fetched_at=time.time())
        state._ui["sel"] = 1          # the credit card
        state._ui["view"] = "detail"
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Chase Credit", text)   # detail title
        self.assertIn("Amazon", text)          # the card's transaction
        self.assertIn("-$600.33", text)        # owed balance, not credit line

    def test_credit_section_marks_selected_card(self):
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", currentBalance=500.0)
        set_state(data=sample_data() + [(cc, [])], fetched_at=time.time())
        state._ui["sel"] = 1          # cash has one account; 1 = the card
        text = "\n".join(strip(l) for l in views.build_screen())
        cash_part, credit_part = text.split("CREDIT CARDS (")
        self.assertNotIn("\u203a", cash_part)   # marker left the CASH box
        self.assertIn("\u203a", credit_part)    # and landed in CREDIT
        # cards carry the same data-freshness readout as checking accounts
        self.assertIn("0s ago", credit_part)  # fetched just now

    def test_sel_clamped_past_navigable_accounts(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan 7777",
                    kind="loan", availableBalance=65262.0)
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", availableBalance=500.0)
        set_state(data=sample_data() + [(loan, []), (cc, [])],
                  fetched_at=time.time())
        state._ui["sel"] = 99
        lines = views.build_screen()
        # 1 cash + 1 credit are navigable; the loan is not
        self.assertEqual(state._ui["sel"], 1)
        text = "\n".join(strip(l) for l in lines)
        self.assertNotIn("Mercury Student", text)

    def test_two_credit_cards_get_separator_and_total(self):
        cc1 = dict(SAMPLE_ACCT, id="cc-1", nickname="Alpha 1",
                   kind="credit", currentBalance=500.0)
        cc2 = dict(SAMPLE_ACCT, id="cc-2", nickname="Beta 2",
                   kind="credit", currentBalance=500.0)
        set_state(data=sample_data() + [(cc1, []), (cc2, [])],
                  fetched_at=time.time())
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("CREDIT CARDS ($1,000.00)", text)
        self.assertIn("Mercury Alpha", text)
        self.assertIn("Mercury Beta", text)

    def test_credit_shows_owed_balance_not_available(self):
        # a refund makes the balance negative; show it, not the credit line
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", currentBalance=-600.33,
                  availableBalance=19600.33)
        set_state(data=sample_data() + [(cc, [])], fetched_at=time.time())
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("CREDIT CARDS (-$600.33)", text)
        self.assertNotIn("19,600.33", text)

    def test_loans_and_investments_stay_out_of_cash(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan 7777",
                    kind="loan", availableBalance=65262.0)
        ira = dict(SAMPLE_ACCT, id="ira-1", nickname="IRA 5555",
                   kind="investment", availableBalance=320.76)
        set_state(data=sample_data() + [(loan, []), (ira, [])],
                  fetched_at=time.time())
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        # CASH total must not include the loan/IRA balances
        self.assertIn("CASH ($9,752.81)", text)
        self.assertNotIn("Mercury Student", text)
        self.assertNotIn("Mercury Ira", text)

    def test_two_accounts_get_separator(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Care 0000"), [])]
        set_state(data=two, fetched_at=time.time())
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Mercury Checking", text)
        self.assertIn("Mercury Care", text)
        self.assertNotIn("no accounts", text)

    def test_empty_cash_section_shows_placeholder(self):
        set_state(data=[], fetched_at=time.time())
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("no accounts", text)
        self.assertIn("no credit cards", text)

    def test_detail_with_no_transactions(self):
        set_state(data=[(SAMPLE_ACCT, [])], fetched_at=time.time())
        state._ui["view"] = "detail"
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("no transactions", text)

    def test_top_bar_width(self):
        set_state(data=sample_data())
        bar = views.top_bar(100, sample_data(), None)
        self.assertEqual(len(bar), 3)
        for l in bar:
            self.assertEqual(len(strip(l)), 100)


class TestTopBarStates(unittest.TestCase):
    def test_error_branch(self):
        bar = views.top_bar(100, None, "boom")
        text = "".join(strip(l) for l in bar)
        self.assertIn("ERROR", text)
        for l in bar:
            self.assertEqual(len(strip(l)), 100)

    def test_loading_branch(self):
        bar = views.top_bar(100, [], "loading\u2026")
        text = "".join(strip(l) for l in bar)
        self.assertIn("loading", text)
        self.assertNotIn("ERROR", text)

    def test_no_data_branch(self):
        bar = views.top_bar(100, [], None)
        text = "".join(strip(l) for l in bar)
        self.assertIn("no data", text)

    def test_top_bar_tabs(self):
        bar = views.top_bar(100, sample_data(), None, page="finance")
        raw = "".join(bar)
        plain = "".join(strip(l) for l in bar)
        # selected tab gets brackets, the others stay bare
        self.assertIn("[Accounts]", plain)
        self.assertIn("Taxes", plain)
        self.assertIn("Connect", plain)
        self.assertNotIn("[Taxes]", plain)
        self.assertNotIn("[Connect]", plain)
        self.assertIn(f"{CYAN}{BOLD}[Accounts]", raw)
        self.assertIn(f"{DIM}Taxes{RESET}", raw)
        self.assertIn(f"{DIM}Connect{RESET}", raw)
        for l in bar:
            self.assertEqual(len(strip(l)), 100)
        # flipping the page flips the highlight
        raw2 = "".join(views.top_bar(100, sample_data(), None,
                                     page="taxes"))
        self.assertIn(f"{CYAN}{BOLD}[Taxes]", raw2)
        self.assertIn(f"{DIM}Accounts{RESET}", raw2)
        self.assertNotIn("[Accounts]",
                         "".join(strip(l) for l in
                                 views.top_bar(100, sample_data(), None,
                                               page="taxes")))
        # the connect tab highlights when its page is active
        raw3 = "".join(views.top_bar(100, sample_data(), None,
                                     page="connect"))
        self.assertIn(f"{CYAN}{BOLD}[Connect]", raw3)

    def test_top_bar_title_matches_outline_color(self):
        bar = views.top_bar(100, sample_data(), None)
        raw = "".join(bar)
        plain = "".join(strip(l) for l in bar)
        # same cyan as the box outlines, and no "MONITOR"
        self.assertIn(f"{CYAN}FINANCE", raw)
        self.assertNotIn("MONITOR", plain)

    def test_top_bar_without_page_has_no_tabs(self):
        plain = "".join(strip(l)
                        for l in views.top_bar(100, sample_data(), None))
        self.assertNotIn("[Accounts]", plain)

    def test_narrow_top_bar_truncates(self):
        # with tabs the line overflows a 20-col bar and must be cut
        bar = views.top_bar(20, sample_data(), None, page="finance")
        for l in bar:
            self.assertEqual(len(strip(l)), 20)

    def test_ok_branch(self):
        bar = views.top_bar(100, sample_data(), None)
        text = "".join(strip(l) for l in bar)
        self.assertIn("all ok", text)
        # no time / total / account count in the top bar anymore
        self.assertNotIn("CASH", text)
        self.assertNotIn("accounts", text)




class TestRender(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())
        props = mock.patch.object(properties, "load", return_value=[])
        props.start()
        self.addCleanup(props.stop)
        self.patcher = mock.patch.object(
            views, "screen_size", lambda: (100, 30))
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        set_state(data=None, error=None, fetched_at=None)

    def test_render_ansi_framing(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            views.render()
        out = buf.getvalue()
        self.assertTrue(out.startswith("\x1b[2J"))       # full clear first
        self.assertNotIn("\n", out)                      # never scrolls
        self.assertIn("\x1b[1;1H", out)                  # absolute positioning
        self.assertIn(views.HIDE_CURSOR, out)            # cursor hidden
        self.assertTrue(out.endswith(views.HIDE_CURSOR))

    def test_render_clips_to_screen_height(self):
        # tiny screen: frame must be clipped, not overflow
        with mock.patch.object(views, "screen_size",
                               lambda: (100, 6)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                views.render()
            out = buf.getvalue()
        positioned_rows = out.count(";1H")
        self.assertLessEqual(positioned_rows, 6)


if __name__ == "__main__":
    unittest.main()
