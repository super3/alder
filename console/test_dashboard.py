#!/usr/bin/env python3
"""Basic tests for the finance dashboard. Run: python3 -m unittest -v"""

import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import dashboard
import mercury
import plaid
import plaid_setup


def reset_ui():
    dashboard._ui["sel"] = 0
    dashboard._ui["view"] = "list"
    dashboard._ui["offset"] = 0
    dashboard._ui["page"] = "finance"
    dashboard._ui["dsel"] = 0
    dashboard._link.update(status="", error=None, done=False,
                           cancelled=False, cancel=None)


def set_state(data=None, error=None, fetched_at=None):
    with dashboard._state_lock:
        dashboard._state["data"] = data
        dashboard._state["error"] = error
        dashboard._state["fetched_at"] = fetched_at


SAMPLE_ACCT = {
    "id": "acct-1",
    "nickname": "Checking • 3981",
    "accountNumber": "198800002273981",
    "availableBalance": 9752.81,
    "currentBalance": 9752.81,
    "kind": "checking",
    "status": "active",
    "createdAt": "2026-08-06T17:46:01Z",
}

SAMPLE_TXN = {
    "amount": -50.0,
    "postedAt": "2026-12-01T12:00:00Z",
    "status": "sent",
    "bankDescription": "TEST MERCHANT",
}


def sample_data():
    return [(SAMPLE_ACCT, [SAMPLE_TXN])]


class TestMoney(unittest.TestCase):
    def test_compact_thousands(self):
        self.assertEqual(dashboard.money(10000), "$10k")
        self.assertEqual(dashboard.money(2500), "$2.5k")
        self.assertEqual(dashboard.money(12900), "$12.9k")

    def test_small_values(self):
        self.assertEqual(dashboard.money(5), "$5.00")
        self.assertEqual(dashboard.money(50), "$50.0")
        self.assertEqual(dashboard.money(0), "$0.00")


class TestStripAndFit(unittest.TestCase):
    def test_strip_removes_ansi(self):
        self.assertEqual(dashboard.strip("\x1b[38;5;44mhi\x1b[0m"), "hi")

    def test_fit_no_truncation(self):
        s = "\x1b[31mabc\x1b[0m"
        self.assertEqual(dashboard.fit(s, 10), s)

    def test_fit_truncates_visible_chars(self):
        s = "\x1b[31mabcdef\x1b[0m"
        out = dashboard.fit(s, 3)
        self.assertEqual(dashboard.strip(out), "abc")

    def test_fit_keeps_ansi_valid(self):
        out = dashboard.fit("\x1b[31mabcdef\x1b[0m", 3)
        self.assertTrue(out.endswith("\x1b[0m"))


class TestBox(unittest.TestCase):
    def test_all_rows_equal_width(self):
        lines = dashboard.box("TITLE", dashboard.CYAN, ["a", "bb", ""], 40)
        widths = {len(dashboard.strip(l)) for l in lines}
        self.assertEqual(widths, {40})

    def test_title_embedded_in_border(self):
        lines = dashboard.box("MY BOX", dashboard.CYAN, ["x"], 30)
        self.assertIn("MY BOX", dashboard.strip(lines[0]))
        self.assertTrue(dashboard.strip(lines[0]).startswith("┌─"))

    def test_colored_title_keeps_alignment(self):
        # regression: ANSI in the title (with RESET) must not shorten the border
        title = "CASH (\x1b[38;5;71m$1,234.56\x1b[0m)"
        lines = dashboard.box(title, dashboard.CYAN, ["x"], 50)
        widths = {len(dashboard.strip(l)) for l in lines}
        self.assertEqual(widths, {50})

    def test_long_content_truncated_not_wrapped(self):
        lines = dashboard.box("T", dashboard.CYAN, ["x" * 100], 20)
        for l in lines:
            self.assertLessEqual(len(dashboard.strip(l)), 20)


class TestHighlight(unittest.TestCase):
    def test_highlight_adds_bg_and_keeps_colors(self):
        line = f"\x1b[38;5;170mname{dashboard.RESET}"
        out = dashboard._highlight(line, 20)
        self.assertIn(dashboard.BG, out)
        self.assertIn("\x1b[38;5;170m", out)  # original color preserved
        self.assertEqual(len(dashboard.strip(out)), 20)


class TestDates(unittest.TestCase):
    def test_parse_dt(self):
        self.assertIsNotNone(dashboard.parse_dt("2026-12-01T12:00:00Z"))
        self.assertIsNone(dashboard.parse_dt("garbage"))
        self.assertIsNone(dashboard.parse_dt(None))

    def test_date_str_includes_year(self):
        iso = f"{datetime_year()}-03-15T10:00:00Z"
        self.assertEqual(dashboard.date_str(iso), f"Mar 15, {datetime_year()}")

    def test_date_str_other_year(self):
        self.assertEqual(dashboard.date_str("2020-03-15T10:00:00Z"),
                         "Mar 15, 2020")

    def test_date_str_invalid(self):
        self.assertEqual(dashboard.date_str("nope"), "?")

    def test_age_color_buckets(self):
        now = time.time()
        self.assertEqual(dashboard.age_color(
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))),
            dashboard.GREEN)
        self.assertEqual(dashboard.age_color(
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 3 * 86400))),
            dashboard.YELLOW)
        self.assertEqual(dashboard.age_color(
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 30 * 86400))),
            dashboard.RED)

    def test_age_secs_invalid_returns_none(self):
        self.assertIsNone(dashboard.age_secs("garbage"))

    def test_age_color_invalid_is_grey(self):
        self.assertEqual(dashboard.age_color("garbage"), dashboard.GREY)


def datetime_year():
    from datetime import datetime
    return str(datetime.now().year)


class TestLabels(unittest.TestCase):
    def test_acct_label(self):
        self.assertEqual(dashboard.acct_label(SAMPLE_ACCT), "Mercury Checking")
        care = dict(SAMPLE_ACCT, nickname="Care • 7384")
        self.assertEqual(dashboard.acct_label(care), "Mercury Care")

    def test_acct_label_falls_back_to_name(self):
        self.assertEqual(
            dashboard.acct_label({"name": "Savings"}), "Mercury Savings")

    def test_acct_tail(self):
        self.assertEqual(dashboard.acct_tail(SAMPLE_ACCT), "••3981")
        self.assertEqual(dashboard.acct_tail({}), "")


class TestViews(unittest.TestCase):
    def setUp(self):
        reset_ui()
        self.size_patcher = mock.patch.object(
            dashboard, "screen_size", lambda: (100, 30))
        self.size_patcher.start()

    def tearDown(self):
        self.size_patcher.stop()
        set_state(data=None, error=None, fetched_at=None)

    def assert_rows_fit(self, lines, width=100):
        for l in lines:
            self.assertLessEqual(len(dashboard.strip(l)), width,
                                 f"row overflows: {dashboard.strip(l)!r}")

    def test_list_view_renders_accounts(self):
        set_state(data=sample_data(), fetched_at=time.time())
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("CASH ($9,752.81)", text)
        self.assertIn("Mercury Checking", text)
        self.assertIn("$9,752.81", text)

    def test_list_view_offers_topbar_connect(self):
        set_state(data=sample_data(), fetched_at=time.time())
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("[+ Connect]", text)

    def test_taxes_view_offers_topbar_connect(self):
        set_state(data=sample_data(), fetched_at=time.time())
        dashboard._ui["page"] = "taxes"
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("[+ Connect]", text)

    def test_detail_view_offers_topbar_connect(self):
        set_state(data=sample_data(), fetched_at=time.time())
        dashboard._ui["view"] = "detail"
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("[+ Connect]", text)

    def test_detail_view_shows_transactions(self):
        set_state(data=sample_data(), fetched_at=time.time())
        dashboard._ui["view"] = "detail"
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("TRANSACTIONS", text)
        self.assertIn("TEST MERCHANT", text)
        self.assertIn("-50.00", text)

    def test_loading_state(self):
        set_state(data=None, error=None)
        lines = dashboard.build_screen()
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("LOADING", text)

    def test_error_state(self):
        set_state(data=None, error="boom")
        lines = dashboard.build_screen()
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("ERROR", text)
        self.assertIn("boom", text)

    def test_taxes_section_blank_placeholder(self):
        set_state(data=sample_data(), fetched_at=time.time())
        dashboard._ui["page"] = "taxes"
        lines = dashboard.build_screen()
        text = "\n".join(dashboard.strip(l) for l in lines)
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
        dashboard._ui["page"] = "taxes"
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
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
        dashboard._ui["page"] = "taxes"
        text = "\n".join(dashboard.strip(l)
                         for l in dashboard.build_screen())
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
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("CREDIT CARDS ($500.00)", text)
        self.assertNotIn("19,000.00", text)  # available credit is not shown
        self.assertIn("Mercury Card", text)
        self.assertNotIn("no credit cards", text)
        # the card stays out of the CASH total
        self.assertIn("CASH ($9,752.81)", text)

    def test_credit_card_opens_in_detail_view(self):
        cc = dict(SAMPLE_ACCT, id="cc-1", provider="Chase",
                  nickname="Credit Card 0103", kind="credit",
                  accountNumber="", currentBalance=-600.33,
                  availableBalance=19600.33)
        txn = dict(SAMPLE_TXN, counterpartyName="Amazon",
                   categoryData={"name": "Shops"})
        set_state(data=sample_data() + [(cc, [txn])], fetched_at=time.time())
        dashboard._ui["sel"] = 1          # the credit card
        dashboard._ui["view"] = "detail"
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("Chase Credit", text)   # detail title
        self.assertIn("Amazon", text)          # the card's transaction
        self.assertIn("-$600.33", text)        # owed balance, not credit line

    def test_credit_section_marks_selected_card(self):
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", currentBalance=500.0)
        set_state(data=sample_data() + [(cc, [])], fetched_at=time.time())
        dashboard._ui["sel"] = 1          # cash has one account; 1 = the card
        text = "\n".join(dashboard.strip(l) for l in dashboard.build_screen())
        cash_part, credit_part = text.split("CREDIT CARDS (")
        self.assertNotIn("\u203a", cash_part)   # marker left the CASH box
        self.assertIn("\u203a", credit_part)    # and landed in CREDIT
        # cards carry the same data-freshness readout as checking accounts
        self.assertIn("0m ago", credit_part)

    def test_sel_clamped_past_navigable_accounts(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan 7777",
                    kind="loan", availableBalance=65262.0)
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", availableBalance=500.0)
        set_state(data=sample_data() + [(loan, []), (cc, [])],
                  fetched_at=time.time())
        dashboard._ui["sel"] = 99
        lines = dashboard.build_screen()
        # 1 cash + 1 credit are navigable; the loan is not
        self.assertEqual(dashboard._ui["sel"], 1)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertNotIn("Mercury Student", text)

    def test_two_credit_cards_get_separator_and_total(self):
        cc1 = dict(SAMPLE_ACCT, id="cc-1", nickname="Alpha 1",
                   kind="credit", currentBalance=500.0)
        cc2 = dict(SAMPLE_ACCT, id="cc-2", nickname="Beta 2",
                   kind="credit", currentBalance=500.0)
        set_state(data=sample_data() + [(cc1, []), (cc2, [])],
                  fetched_at=time.time())
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("CREDIT CARDS ($1,000.00)", text)
        self.assertIn("Mercury Alpha", text)
        self.assertIn("Mercury Beta", text)

    def test_credit_shows_owed_balance_not_available(self):
        # a refund makes the balance negative; show it, not the credit line
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", currentBalance=-600.33,
                  availableBalance=19600.33)
        set_state(data=sample_data() + [(cc, [])], fetched_at=time.time())
        text = "\n".join(dashboard.strip(l) for l in dashboard.build_screen())
        self.assertIn("CREDIT CARDS (-$600.33)", text)
        self.assertNotIn("19,600.33", text)

    def test_acct_balance_helper(self):
        credit = {"kind": "credit", "currentBalance": -600.33,
                  "availableBalance": 19600.33}
        self.assertEqual(dashboard.acct_balance(credit), -600.33)
        no_cur = {"kind": "credit", "currentBalance": None,
                  "availableBalance": 500.0}
        self.assertEqual(dashboard.acct_balance(no_cur), 500.0)
        cash = {"kind": "checking", "availableBalance": 100.0,
                "currentBalance": 200.0}
        self.assertEqual(dashboard.acct_balance(cash), 100.0)
        no_avail = {"kind": "checking", "availableBalance": None,
                    "currentBalance": 200.0}
        self.assertEqual(dashboard.acct_balance(no_avail), 200.0)

    def test_fmt_bal_sign_before_dollar(self):
        self.assertEqual(dashboard.fmt_bal(-600.33), "-$600.33")
        self.assertEqual(dashboard.fmt_bal(9752.81), "$9,752.81")
        self.assertEqual(dashboard.fmt_bal(0), "$0.00")

    def test_is_cash_classification(self):
        self.assertTrue(dashboard.is_cash({"kind": "checking"}))
        self.assertTrue(dashboard.is_cash({"kind": "depository"}))
        self.assertTrue(dashboard.is_cash({"kind": "savings"}))
        self.assertFalse(dashboard.is_cash({"kind": "loan"}))
        self.assertFalse(dashboard.is_cash({"kind": "investment"}))
        self.assertFalse(dashboard.is_cash({"kind": "credit"}))

    def test_loans_and_investments_stay_out_of_cash(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan 7777",
                    kind="loan", availableBalance=65262.0)
        ira = dict(SAMPLE_ACCT, id="ira-1", nickname="IRA 5555",
                   kind="investment", availableBalance=320.76)
        set_state(data=sample_data() + [(loan, []), (ira, [])],
                  fetched_at=time.time())
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        # CASH total must not include the loan/IRA balances
        self.assertIn("CASH ($9,752.81)", text)
        self.assertNotIn("Mercury Student", text)
        self.assertNotIn("Mercury Ira", text)

    def test_two_accounts_get_separator(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Care 7384"), [])]
        set_state(data=two, fetched_at=time.time())
        lines = dashboard.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("Mercury Checking", text)
        self.assertIn("Mercury Care", text)
        self.assertNotIn("no accounts", text)

    def test_detail_with_no_transactions(self):
        set_state(data=[(SAMPLE_ACCT, [])], fetched_at=time.time())
        dashboard._ui["view"] = "detail"
        text = "\n".join(dashboard.strip(l)
                         for l in dashboard.build_screen())
        self.assertIn("no transactions", text)

    def test_top_bar_width(self):
        set_state(data=sample_data())
        bar = dashboard.top_bar(100, sample_data(), None)
        self.assertEqual(len(bar), 3)
        for l in bar:
            self.assertEqual(len(dashboard.strip(l)), 100)


class FakeSelect:
    """Mimics the select module: .select(...) returns (r, _, _)."""
    def __init__(self, readable=False):
        self.readable = readable

    def select(self, *a, **kw):
        return ([1] if self.readable else []), [], []


class TestKeys(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def press(self, ch, rest, readable=True):
        """Simulate one keypress; rest = bytes os.read returns for the tail."""
        with mock.patch("os.read", side_effect=rest):
            dashboard.handle_key(ch, 0, FakeSelect(readable))

    def test_enter_opens_detail(self):
        self.press("\r", [], readable=False)
        self.assertEqual(dashboard._ui["view"], "detail")

    def test_right_switches_to_taxes_page(self):
        self.press("\x1b", [b"[", b"C"])
        self.assertEqual(dashboard._ui["page"], "taxes")
        text = "\n".join(dashboard.strip(l)
                         for l in dashboard.build_screen())
        self.assertIn("TAXES", text)
        self.assertNotIn("CASH (", text)  # section title gone, not the top bar
        # the Taxes tab is now the selected one in the top bar
        self.assertIn("[Taxes]", text)

    def test_right_wraps_back_to_finance(self):
        self.press("\x1b", [b"[", b"C"])  # -> taxes
        self.press("\x1b", [b"[", b"C"])  # -> finance
        self.assertEqual(dashboard._ui["page"], "finance")

    def test_left_from_finance_goes_to_taxes(self):
        self.press("\x1b", [b"[", b"D"])
        self.assertEqual(dashboard._ui["page"], "taxes")

    def test_right_in_detail_does_nothing(self):
        self.press("\r", [], readable=False)  # open detail
        self.press("\x1b", [b"[", b"C"])      # right inside detail
        self.assertEqual(dashboard._ui["view"], "detail")
        self.assertEqual(dashboard._ui["page"], "finance")

    def test_enter_on_taxes_page_does_nothing(self):
        self.press("\x1b", [b"[", b"C"])  # -> taxes
        self.press("\r", [], readable=False)
        self.assertEqual(dashboard._ui["view"], "list")

    def test_esc_returns_to_list(self):
        dashboard._ui["view"] = "detail"
        self.press("\x1b", [], readable=False)  # bare ESC, no tail bytes
        self.assertEqual(dashboard._ui["view"], "list")

    def test_down_moves_selection_and_clamps(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="acct-2",
                                     nickname="Care • 7384"), [])]
        set_state(data=two, fetched_at=time.time())
        self.press("\x1b", [b"[", b"B"])  # down
        self.assertEqual(dashboard._ui["sel"], 1)
        self.press("\x1b", [b"[", b"A"])  # up
        self.assertEqual(dashboard._ui["sel"], 0)
        self.press("\x1b", [b"[", b"A"])  # up at top: the top-bar option
        self.assertEqual(dashboard._ui["sel"], -1)
        self.press("\x1b", [b"[", b"A"])  # up again: stays on the option
        self.assertEqual(dashboard._ui["sel"], -1)

    def test_up_to_topbar_on_taxes_page_too(self):
        dashboard._ui["page"] = "taxes"
        self.press("\x1b", [b"[", b"A"])  # the option lives on both pages
        self.assertEqual(dashboard._ui["sel"], -1)
        self.press("\x1b", [b"[", b"B"])  # down: back into the page
        self.assertEqual(dashboard._ui["sel"], 0)

    def test_down_from_topbar_returns_to_list(self):
        dashboard._ui["sel"] = -1
        self.press("\x1b", [b"[", b"B"])
        self.assertEqual(dashboard._ui["sel"], 0)

    def test_esc_leaves_topbar_option(self):
        dashboard._ui["sel"] = -1
        self.press("\x1b", [], readable=False)
        self.assertEqual(dashboard._ui["sel"], 0)

    def test_left_right_leave_topbar_without_page_change(self):
        dashboard._ui["sel"] = -1
        self.press("\x1b", [b"[", b"C"])  # right
        self.assertEqual(dashboard._ui["sel"], 0)
        self.assertEqual(dashboard._ui["page"], "finance")
        dashboard._ui["sel"] = -1
        self.press("\x1b", [b"[", b"D"])  # left
        self.assertEqual(dashboard._ui["sel"], 0)
        self.assertEqual(dashboard._ui["page"], "finance")

    def test_down_clamps_at_navigable_count(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan",
                    kind="loan")
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit")
        set_state(data=sample_data() + [(loan, []), (cc, [])],
                  fetched_at=time.time())
        self.press("\x1b", [b"[", b"B"])  # down -> sel 1 (the credit card)
        self.assertEqual(dashboard._ui["sel"], 1)
        self.press("\x1b", [b"[", b"B"])  # down -> clamped (loan not navigable)
        self.assertEqual(dashboard._ui["sel"], 1)

    def test_detail_up_down_scroll(self):
        dashboard._ui["view"] = "detail"
        dashboard._ui["offset"] = 3
        self.press("\x1b", [b"[", b"A"])  # up: scroll
        self.assertEqual(dashboard._ui["offset"], 2)
        self.press("\x1b", [b"[", b"B"])  # down: scroll
        self.assertEqual(dashboard._ui["offset"], 3)

    def test_detail_up_at_top_reaches_option(self):
        two = sample_data() + [(dict(SAMPLE_ACCT, id="cc-1",
                                     nickname="Card 1111", kind="credit",
                                     currentBalance=-5.0), [])]
        set_state(data=two, fetched_at=time.time())
        dashboard._ui["view"] = "detail"
        dashboard._ui["sel"] = 1
        self.press("\x1b", [b"[", b"A"])  # up at offset 0: top-bar option
        self.assertEqual(dashboard._ui["sel"], -1)
        self.assertEqual(dashboard._ui["dsel"], 1)
        self.press("\x1b", [b"[", b"A"])  # up again: stays on the option
        self.assertEqual(dashboard._ui["sel"], -1)
        self.press("\x1b", [b"[", b"B"])  # down: back to the account
        self.assertEqual(dashboard._ui["sel"], 1)

    def test_left_arrow_returns_to_list(self):
        dashboard._ui["view"] = "detail"
        self.press("\x1b", [b"[", b"D"])
        self.assertEqual(dashboard._ui["view"], "list")

    def test_read_error_treated_as_bare_escape(self):
        dashboard._ui["view"] = "detail"
        with mock.patch("os.read", side_effect=OSError("gone")):
            dashboard.handle_key("\x1b", 0, FakeSelect(True))
        self.assertEqual(dashboard._ui["view"], "list")


class TestMercuryClient(unittest.TestCase):
    def test_load_token_from_env(self):
        with mock.patch.dict(os.environ, {"MERCURY_API_TOKEN": "sk_test"}):
            self.assertEqual(mercury.load_token(), "sk_test")

    def test_load_token_missing_raises(self):
        env = {k: v for k, v in os.environ.items()
               if k != "MERCURY_API_TOKEN"}
        # point mercury.__file__ at an empty dir so no .env is found
        with mock.patch.dict(os.environ, env, clear=True), \
             mock.patch.object(mercury, "__file__",
                               "/tmp/definitely-empty-dir-xyz/mercury.py"):
            with self.assertRaises(RuntimeError):
                mercury.load_token()

    def test_cache_ttl_is_one_hour(self):
        self.assertEqual(mercury.CACHE_TTL, 3600)


class TestScreenSize(unittest.TestCase):
    def test_normal(self):
        with mock.patch.object(os, "get_terminal_size",
                               return_value=os.terminal_size((100, 30))):
            self.assertEqual(dashboard.screen_size(), (100, 30))

    def test_clamps_minimums(self):
        with mock.patch.object(os, "get_terminal_size",
                               return_value=os.terminal_size((5, 2))):
            self.assertEqual(dashboard.screen_size(), (20, 5))

    def test_oserror_falls_back_to_80x24(self):
        with mock.patch.object(os, "get_terminal_size",
                               side_effect=OSError):
            self.assertEqual(dashboard.screen_size(), (80, 24))


class TestTaxMatching(unittest.TestCase):
    def test_matches_category_counterparty_and_note(self):
        self.assertTrue(dashboard.is_tax_related(
            {"categoryData": {"name": "Taxes"}}))
        self.assertTrue(dashboard.is_tax_related(
            {"counterpartyName": "IRS"}))
        self.assertTrue(dashboard.is_tax_related(
            {"note": "estimated tax payment"}))

    def test_non_tax_transactions_do_not_match(self):
        self.assertFalse(dashboard.is_tax_related(
            {"categoryData": {"name": "Transfer"},
             "counterpartyName": "Wells Fargo"}))


class TestToFromColumn(unittest.TestCase):
    def test_outgoing_shows_to_arrow(self):
        t = {"amount": -580.72,
             "counterpartyName": "Rehab4U Physiotherapy Clinic",
             "counterpartyNickname": "Aunt Vicky's Physiotherapy"}
        line = dashboard.strip(dashboard.txn_line(t, desc_w=40))
        self.assertIn("→ Aunt Vicky's Physiotherapy", line)

    def test_incoming_shows_from_arrow(self):
        t = {"amount": 10000.0, "counterpartyName": "SHAWN M WILKINSON"}
        line = dashboard.strip(dashboard.txn_line(t, desc_w=40))
        self.assertIn("← SHAWN M WILKINSON", line)

    def test_name_fallback_chain(self):
        # no nickname -> official name; no counterparty -> bank description
        t1 = {"amount": -5.0, "counterpartyName": "Paul Kidd"}
        self.assertIn("→ Paul Kidd",
                      dashboard.strip(dashboard.txn_line(t1, desc_w=40)))
        t2 = {"amount": 0.01, "bankDescription": "November interest payment"}
        self.assertIn("← November interest payment",
                      dashboard.strip(dashboard.txn_line(t2, desc_w=40)))

    def test_long_names_truncate_to_column(self):
        t = {"amount": -5.0,
             "counterpartyName": "A Very Long Counterparty Name That Goes On"}
        line = dashboard.strip(dashboard.txn_line(t, desc_w=20))
        self.assertNotIn("Goes On", line)  # cut at the column width

    def test_header_renamed(self):
        header = dashboard.strip(dashboard.txn_header())
        self.assertIn("TO / FROM", header)
        self.assertNotIn("DESCRIPTION", header)


class TestTransactionCategories(unittest.TestCase):
    def test_txn_category_from_category_data(self):
        t = {"categoryData": {"name": "Health & Fitness"}}
        self.assertEqual(dashboard.txn_category(t), "Health & Fitness")

    def test_txn_category_falls_back(self):
        self.assertEqual(dashboard.txn_category({"kind": "externalTransfer"}),
                         "externalTransfer")
        self.assertEqual(dashboard.txn_category({}), "")

    def test_txn_line_includes_category(self):
        t = dict(SAMPLE_TXN, categoryData={"name": "Transfer"})
        line = dashboard.strip(dashboard.txn_line(t))
        self.assertIn("Transfer", line)


class TestRestoreTerminal(unittest.TestCase):
    def test_no_old_attr_skips_termios(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            dashboard.restore_terminal(None, 0)
        self.assertIn("\x1b[2J", buf.getvalue())
        self.assertIn(dashboard.SHOW_CURSOR, buf.getvalue())

    def test_with_old_attr_restores_termios(self):
        with mock.patch("termios.tcsetattr") as m, \
             contextlib.redirect_stdout(io.StringIO()):
            dashboard.restore_terminal([], 0)
        m.assert_called_once()

    def test_termios_failure_is_swallowed(self):
        with mock.patch("termios.tcsetattr", side_effect=OSError("no tty")), \
             contextlib.redirect_stdout(io.StringIO()):
            dashboard.restore_terminal([], 0)  # must not raise

    def test_stdout_failure_is_swallowed(self):
        with mock.patch.object(sys.stdout, "write",
                               side_effect=OSError("dead tty")), \
             mock.patch.object(sys.stdout, "flush",
                               side_effect=OSError("dead tty")):
            dashboard.restore_terminal(None, 0)  # must not raise


class TestSourceMtimes(unittest.TestCase):
    def test_returns_mtime_for_each_watched_file(self):
        result = dashboard.source_mtimes()
        self.assertEqual(len(result), len(dashboard._WATCHED))

    def test_missing_files_are_skipped(self):
        with mock.patch("os.path.getmtime", side_effect=OSError):
            self.assertEqual(dashboard.source_mtimes(), {})


class TestMainLoop(unittest.TestCase):
    """Exercise main() with everything terminal-related mocked out."""

    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def run_main(self, keys, is_tty=False, render=None,
                 source_mtimes=None, execv=None, stdout=None,
                 select_results=None, read_error=False, signal_hook=None):
        reads = iter(keys)

        def fake_read(fd, n):
            if read_error:
                raise OSError("stdin gone")
            return next(reads)

        results = list(select_results or [])

        def fake_select(*a, **kw):
            if results:
                return results.pop(0)
            return [1], [], []

        mocks = {}
        with contextlib.ExitStack() as st:
            st.enter_context(mock.patch.object(
                sys.stdin, "isatty", return_value=is_tty))
            st.enter_context(mock.patch.object(
                sys.stdin, "fileno", return_value=0))
            st.enter_context(mock.patch(
                "signal.signal",
                **({"side_effect": signal_hook} if signal_hook else {})))
            st.enter_context(mock.patch.object(
                dashboard, "screen_size", lambda: (100, 30)))
            st.enter_context(mock.patch.object(dashboard, "fetch_loop"))
            mocks["restore"] = mock.MagicMock()
            st.enter_context(mock.patch.object(
                dashboard, "restore_terminal", mocks["restore"]))
            mocks["handle_key"] = mock.MagicMock()
            st.enter_context(mock.patch.object(
                dashboard, "handle_key", mocks["handle_key"]))
            st.enter_context(mock.patch.object(
                dashboard, "render",
                **({"side_effect": render} if render else {})))
            st.enter_context(mock.patch.object(
                dashboard, "source_mtimes",
                **({"side_effect": source_mtimes}
                   if source_mtimes else {"return_value": {"a": 1}})))
            st.enter_context(mock.patch("os.read", side_effect=fake_read))
            st.enter_context(mock.patch("select.select", side_effect=fake_select))
            if execv is not None:
                st.enter_context(mock.patch("os.execv", side_effect=execv))
            st.enter_context(mock.patch("time.sleep"))
            out = stdout if stdout is not None else io.StringIO()
            st.enter_context(contextlib.redirect_stdout(out))
            dashboard.main()
            return out, mocks

    def test_quit_on_q(self):
        out, mocks = self.run_main([b"q"])
        self.assertIn("\x1b[2J", out.getvalue())  # initial screen clear
        mocks["restore"].assert_called_once()  # finally always restores

    def test_ctrl_c_quits(self):
        self.run_main([b"\x03"])

    def test_key_forwarded_to_handle_key(self):
        _, mocks = self.run_main([b"x", b"q"])
        mocks["handle_key"].assert_called_once_with("x", 0, mock.ANY)

    def test_select_timeout_continues_then_quits(self):
        self.run_main([b"q"], select_results=[([], [], []), ([1], [], [])])

    def test_check_link_transitions_when_done(self):
        dashboard._ui["view"] = "linking"
        dashboard._link["done"] = True
        self.run_main([b"q"])
        self.assertEqual(dashboard._ui["view"], "list")

    def test_linking_view_polls_fast(self):
        dashboard._ui["view"] = "linking"
        self.run_main([b"q"])  # covers the fast-timeout branch; quits cleanly

    def test_stdin_closed_breaks(self):
        self.run_main([b""])  # empty read -> ch == "" -> break

    def test_read_error_breaks(self):
        self.run_main([], read_error=True)

    def test_render_error_shown_on_screen(self):
        out, _ = self.run_main([], render=ValueError("boom"))
        self.assertIn("dashboard error: boom", out.getvalue())

    def test_render_error_write_failure_swallowed(self):
        stdout = mock.MagicMock()
        stdout.write.side_effect = [None, OSError("dead tty")]  # clear, error
        self.run_main([], render=ValueError("boom"), stdout=stdout)

    def test_auto_reload_re_execs(self):
        with self.assertRaises(RuntimeError):
            self.run_main([], source_mtimes=[{"a": 1}, {"a": 2}],
                          execv=RuntimeError("exec"))

    def test_auto_reload_write_failure_swallowed(self):
        stdout = mock.MagicMock()
        # write #1: initial clear (ok); write #2: reload message (fails)
        stdout.write.side_effect = [None, OSError("dead tty")]
        with self.assertRaises(RuntimeError):
            self.run_main([], source_mtimes=[{"a": 1}, {"a": 2}],
                          execv=RuntimeError("exec"), stdout=stdout)

    def test_signal_handler_stops_loop(self):
        # handler invoked immediately on registration -> loop never runs
        self.run_main([], signal_hook=lambda sig, h: h(sig, None))

    def test_tty_path_sets_and_restores_raw_mode(self):
        with mock.patch("termios.tcgetattr", return_value=["attrs"]) as tg, \
             mock.patch("tty.setraw") as sr:
            _, mocks = self.run_main([b"q"], is_tty=True)
        tg.assert_called_once_with(0)
        sr.assert_called_once_with(0)
        mocks["restore"].assert_called_once_with(["attrs"], 0)


class TestMainEntry(unittest.TestCase):
    """Cover the `if __name__ == '__main__'` entry point via runpy."""

    def test_module_runs_as_main_and_quits(self):
        import runpy
        reads = iter([b"q"])
        with contextlib.ExitStack() as st:
            st.enter_context(mock.patch.object(
                sys.stdin, "isatty", return_value=False))
            st.enter_context(mock.patch.object(
                sys.stdin, "fileno", return_value=0))
            st.enter_context(mock.patch("signal.signal"))
            st.enter_context(mock.patch(
                "os.read", side_effect=lambda fd, n: next(reads)))
            st.enter_context(mock.patch(
                "select.select", return_value=([1], [], [])))
            st.enter_context(mock.patch.object(
                mercury, "accounts", return_value=[]))
            st.enter_context(mock.patch.object(
                mercury, "transactions", return_value=[]))
            st.enter_context(mock.patch("time.sleep"))
            st.enter_context(mock.patch("os.execv"))
            st.enter_context(contextlib.redirect_stdout(io.StringIO()))
            runpy.run_path(dashboard.__file__, run_name="__main__")


class FakeStop:
    """Stands in for threading.Event: lets fetch_loop run exactly once."""
    def __init__(self):
        self.iterations = 0
        self.wait_time = None

    def is_set(self):
        return self.iterations >= 1

    def wait(self, t):
        self.iterations += 1
        self.wait_time = t


class TestFetchLoop(unittest.TestCase):
    def setUp(self):
        set_state(data=None, error=None, fetched_at=None)

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def test_success_stores_reversed_transactions(self):
        t1 = {"id": "old"}
        t2 = {"id": "new"}
        with mock.patch.object(mercury, "accounts",
                               return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions",
                               return_value=[t1, t2]):
            dashboard.fetch_loop(FakeStop())
        with dashboard._state_lock:
            data, error = dashboard._state["data"], dashboard._state["error"]
        self.assertIsNone(error)
        self.assertEqual([t["id"] for t in data[0][1]], ["new", "old"])
        self.assertIsNotNone(dashboard._state["fetched_at"])

    def test_failure_sets_error_and_retries_soon(self):
        stop = FakeStop()
        with mock.patch.object(mercury, "accounts",
                               side_effect=ConnectionError("boom")):
            dashboard.fetch_loop(stop)
        with dashboard._state_lock:
            self.assertIn("boom", dashboard._state["error"] or "")
        self.assertEqual(stop.wait_time, 30)  # fast retry, not the full TTL

    def test_success_waits_full_cache_ttl(self):
        stop = FakeStop()
        with mock.patch.object(mercury, "accounts", return_value=[]), \
             mock.patch.object(mercury, "transactions", return_value=[]):
            dashboard.fetch_loop(stop)
        self.assertEqual(stop.wait_time, mercury.CACHE_TTL)


class TestRender(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())
        self.patcher = mock.patch.object(
            dashboard, "screen_size", lambda: (100, 30))
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        set_state(data=None, error=None, fetched_at=None)

    def test_render_ansi_framing(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            dashboard.render()
        out = buf.getvalue()
        self.assertTrue(out.startswith("\x1b[2J"))       # full clear first
        self.assertNotIn("\n", out)                      # never scrolls
        self.assertIn("\x1b[1;1H", out)                  # absolute positioning
        self.assertIn(dashboard.HIDE_CURSOR, out)        # cursor hidden
        self.assertTrue(out.endswith(dashboard.HIDE_CURSOR))

    def test_render_clips_to_screen_height(self):
        # tiny screen: frame must be clipped, not overflow
        with mock.patch.object(dashboard, "screen_size",
                               lambda: (100, 6)):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                dashboard.render()
            out = buf.getvalue()
        positioned_rows = out.count(";1H")
        self.assertLessEqual(positioned_rows, 6)


class TestTopBarStates(unittest.TestCase):
    def test_error_branch(self):
        bar = dashboard.top_bar(100, None, "boom")
        text = "".join(dashboard.strip(l) for l in bar)
        self.assertIn("ERROR", text)
        for l in bar:
            self.assertEqual(len(dashboard.strip(l)), 100)

    def test_loading_branch(self):
        bar = dashboard.top_bar(100, [], "loading\u2026")
        text = "".join(dashboard.strip(l) for l in bar)
        self.assertIn("loading", text)
        self.assertNotIn("ERROR", text)

    def test_no_data_branch(self):
        bar = dashboard.top_bar(100, [], None)
        text = "".join(dashboard.strip(l) for l in bar)
        self.assertIn("no data", text)

    def test_top_bar_tabs(self):
        bar = dashboard.top_bar(100, sample_data(), None, page="finance")
        raw = "".join(bar)
        plain = "".join(dashboard.strip(l) for l in bar)
        # selected tab gets brackets, the other stays bare
        self.assertIn("[Accounts]", plain)
        self.assertIn("Taxes", plain)
        self.assertNotIn("[Taxes]", plain)
        self.assertIn(f"{dashboard.CYAN}{dashboard.BOLD}[Accounts]", raw)
        self.assertIn(f"{dashboard.DIM}Taxes{dashboard.RESET}", raw)
        for l in bar:
            self.assertEqual(len(dashboard.strip(l)), 100)
        # flipping the page flips the highlight
        raw2 = "".join(dashboard.top_bar(100, sample_data(), None,
                                         page="taxes"))
        self.assertIn(f"{dashboard.CYAN}{dashboard.BOLD}[Taxes]", raw2)
        self.assertIn(f"{dashboard.DIM}Accounts{dashboard.RESET}", raw2)
        self.assertNotIn("[Accounts]",
                         "".join(dashboard.strip(l) for l in
                                 dashboard.top_bar(100, sample_data(), None,
                                                   page="taxes")))

    def test_top_bar_title_matches_outline_color(self):
        bar = dashboard.top_bar(100, sample_data(), None)
        raw = "".join(bar)
        plain = "".join(dashboard.strip(l) for l in bar)
        # same cyan as the box outlines, and no "MONITOR"
        self.assertIn(f"{dashboard.CYAN}FINANCE", raw)
        self.assertNotIn("MONITOR", plain)

    def test_top_bar_without_page_has_no_tabs(self):
        plain = "".join(dashboard.strip(l)
                        for l in dashboard.top_bar(100, sample_data(), None))
        self.assertNotIn("[Accounts]", plain)

    def test_narrow_top_bar_truncates(self):
        # with tabs the line overflows a 20-col bar and must be cut
        bar = dashboard.top_bar(20, sample_data(), None, page="finance")
        for l in bar:
            self.assertEqual(len(dashboard.strip(l)), 20)

    def test_ok_branch(self):
        bar = dashboard.top_bar(100, sample_data(), None)
        text = "".join(dashboard.strip(l) for l in bar)
        self.assertIn("all ok", text)
        # no time / total / account count in the top bar anymore
        self.assertNotIn("CASH", text)
        self.assertNotIn("accounts", text)

    def test_connect_option_rendered_at_far_right(self):
        bar = dashboard.top_bar(100, sample_data(), None,
                                page="finance", connect=True)
        plain = "".join(dashboard.strip(l) for l in bar)
        raw = "".join(bar)
        self.assertIn("[+ Connect]", plain)
        # the option sits after the status readout, at the far right
        self.assertLess(plain.index("all ok"), plain.index("[+ Connect]"))
        self.assertIn(f"{dashboard.CYAN}[+ Connect]{dashboard.RESET}", raw)
        for l in bar:
            self.assertEqual(len(dashboard.strip(l)), 100)

    def test_connect_option_highlighted_when_selected(self):
        dashboard._ui["sel"] = -1
        try:
            bar = dashboard.top_bar(100, sample_data(), None,
                                    page="finance", connect=True)
            self.assertIn(f"{dashboard.BG}{dashboard.BOLD}{dashboard.CYAN}"
                          f"[+ Connect]", "".join(bar))
        finally:
            dashboard._ui["sel"] = 0

    def test_connect_option_omitted_by_default(self):
        plain = "".join(dashboard.strip(l) for l in
                        dashboard.top_bar(100, sample_data(), None,
                                          page="finance"))
        self.assertNotIn("[+ Connect]", plain)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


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
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            fake_mod = Path(d) / "mercury.py"
            fake_mod.write_text("")
            (Path(d) / ".env").write_text("MERCURY_API_TOKEN=file_tok\n")
            with mock.patch.object(mercury, "__file__", str(fake_mod)), \
                 mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(mercury.load_token(), "file_tok")

    def test_cache_expiry_refetches(self):
        payload = {"transactions": []}
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse(payload)) as m, \
             mock.patch.object(mercury.time, "time",
                               side_effect=[0, 1, 100000]):
            mercury.transactions("x")   # miss -> fetch
            mercury.transactions("x")   # hit (1s later)
            mercury.transactions("x")   # expired -> refetch
        self.assertEqual(m.call_count, 2)


class TestPlaidConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env_file = Path(self.tmp.name) / ".env"
        self.token_file = Path(self.tmp.name) / ".plaid_token"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(plaid, "ENV_FILE", self.env_file))
        self.stack.enter_context(mock.patch.object(plaid, "TOKEN_FILE", self.token_file))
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

    def test_access_token_from_env(self):
        os.environ["PLAID_ACCESS_TOKEN"] = "access-env"
        self.assertEqual(plaid.load_access_token(), "access-env")

    def test_access_token_from_file(self):
        self.token_file.write_text("access-file\n")
        self.assertEqual(plaid.load_access_token(), "access-file")

    def test_access_token_missing_raises(self):
        with self.assertRaises(RuntimeError):
            plaid.load_access_token()

    def test_configured(self):
        self.assertFalse(plaid.configured())
        os.environ.update({"PLAID_CLIENT_ID": "c", "PLAID_SECRET": "s",
                           "PLAID_ACCESS_TOKEN": "a"})
        self.assertTrue(plaid.configured())


class TestPlaidApi(unittest.TestCase):
    def setUp(self):
        plaid._cache.clear()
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
        self.assertEqual(m.call_count, 2)  # one per endpoint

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
            txns = plaid.transactions()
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
            txns = plaid.transactions()
        self.assertEqual(len(calls), 3)  # full range + two halves
        self.assertEqual(txns, [])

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
            self.assertEqual(plaid.institution_name(), "Chase")

    def test_institution_name_failure_cached_empty(self):
        calls = []

        def fake_post(path, payload):
            calls.append(path)
            raise RuntimeError("boom")
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            self.assertEqual(plaid.institution_name(), "")
            self.assertEqual(plaid.institution_name(), "")
        self.assertEqual(calls, ["/item/get"])  # failure cached for the TTL

    def test_institution_name_no_institution_id(self):
        with mock.patch.object(plaid, "_post", return_value={}):
            self.assertEqual(plaid.institution_name(), "")

    def test_institution_name_missing_name(self):
        def fake_post(path, payload):
            if path == "/item/get":
                return {"item": {"institution_id": "ins_1"}}
            return {"institution": {}}
        with mock.patch.object(plaid, "_post", side_effect=fake_post):
            self.assertEqual(plaid.institution_name(), "")

    def free_port(self):
        import socket
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_link_access_token_cancel(self):
        cancel = threading.Event()
        cancel.set()
        seen = []
        with mock.patch.object(plaid, "_post",
                               return_value={"link_token": "link-x"}), \
             mock.patch("webbrowser.open"):
            with self.assertRaises(RuntimeError):
                plaid.link_access_token(port=self.free_port(), cancel=cancel,
                                        status=seen.append,
                                        open_browser=False)
        self.assertTrue(any("Link page" in m for m in seen))

    def test_link_access_token_timeout(self):
        with mock.patch.object(plaid, "_post",
                               return_value={"link_token": "link-x"}), \
             mock.patch("webbrowser.open"):
            with self.assertRaises(RuntimeError):
                plaid.link_access_token(port=self.free_port(), timeout=0,
                                        open_browser=False)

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
    PLAID_TXN = {
        "transaction_id": "t1", "account_id": "a1", "amount": 50.0,
        "date": "2026-09-01", "name": "Uber", "merchant_name": "Uber HQ",
        "category": ["Travel", "Taxi"], "pending": False,
    }

    def test_normalized_accounts(self):
        with mock.patch.object(plaid, "accounts",
                               return_value=[self.PLAID_ACCT]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["provider"], "Plaid")
        self.assertEqual(a["nickname"], "Credit Card")  # "Plaid " stripped
        self.assertEqual(a["name"], "Credit Card ••1234")
        self.assertEqual(a["kind"], "credit")
        self.assertEqual(a["availableBalance"], 3800.0)
        self.assertEqual(a["creditLimit"], 5000.0)
        self.assertEqual(dashboard.acct_label(a), "Plaid Credit")

    def test_normalized_accounts_derives_available_credit(self):
        # sandbox cards sometimes report available: null — derive from limit
        acct = dict(self.PLAID_ACCT,
                    balances={"available": None, "current": 410.0,
                              "limit": 2000.0})
        with mock.patch.object(plaid, "accounts", return_value=[acct]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["availableBalance"], 1590.0)  # 2000 - 410
        self.assertEqual(a["currentBalance"], 410.0)

    def test_normalized_accounts_keeps_non_plaid_names(self):
        acct = dict(self.PLAID_ACCT, name="Chase Sapphire")
        with mock.patch.object(plaid, "accounts", return_value=[acct]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["nickname"], "Chase Sapphire")

    def test_normalized_accounts_use_institution_name(self):
        with mock.patch.object(plaid, "institution_name",
                               return_value="Chase"), \
             mock.patch.object(plaid, "accounts",
                               return_value=[self.PLAID_ACCT]):
            a = plaid.normalized_accounts()[0]
        self.assertEqual(a["provider"], "Chase")
        self.assertEqual(dashboard.acct_label(a), "Chase Credit")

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


class TestLinking(unittest.TestCase):
    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)
        reset_ui()

    def press(self, ch, rest, readable=True):
        with mock.patch("os.read", side_effect=rest):
            dashboard.handle_key(ch, 0, FakeSelect(readable))

    def wait_flag(self, key, timeout=3.0):
        deadline = time.time() + timeout
        while not dashboard._link[key] and time.time() < deadline:
            time.sleep(0.02)
        return dashboard._link[key]

    def test_a_opens_linking_and_completes(self):
        with mock.patch.object(plaid, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache") as rc, \
             mock.patch.object(dashboard, "fetch_data") as fd:
            self.press("a", [], readable=False)
            self.assertEqual(dashboard._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            dashboard.check_link()
            self.assertEqual(dashboard._ui["view"], "list")
            m.assert_called_once()
            rc.assert_called_once()
            fd.assert_called_once()

    def test_enter_on_topbar_option_connects(self):
        with mock.patch.object(plaid, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(dashboard, "fetch_data"):
            dashboard._ui["sel"] = -1
            self.press("\r", [], readable=False)
            self.assertEqual(dashboard._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_enter_on_topbar_option_connects_from_taxes(self):
        with mock.patch.object(plaid, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(dashboard, "fetch_data"):
            dashboard._ui["page"] = "taxes"
            dashboard._ui["sel"] = -1
            self.press("\r", [], readable=False)
            self.assertEqual(dashboard._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_enter_on_topbar_option_in_detail_connects(self):
        with mock.patch.object(plaid, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(dashboard, "fetch_data"):
            dashboard._ui["view"] = "detail"
            dashboard._ui["sel"] = -1
            dashboard._ui["dsel"] = 0
            self.press("\r", [], readable=False)
            self.assertEqual(dashboard._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_link_survives_fetch_failure(self):
        # a failed data fetch after a successful link must not fail the link
        with mock.patch.object(plaid, "link_access_token",
                               return_value="access-new"), \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(dashboard, "fetch_data",
                               side_effect=RuntimeError("api down")):
            self.press("a", [], readable=False)
            self.assertTrue(self.wait_flag("done"))
            dashboard.check_link()
            self.assertEqual(dashboard._ui["view"], "list")

    def test_link_error_stays_until_esc(self):
        with mock.patch.object(plaid, "link_access_token",
                               side_effect=RuntimeError("plaid down")):
            self.press("a", [], readable=False)
            self.assertTrue(self.wait_flag("error"))
            dashboard.check_link()
            self.assertEqual(dashboard._ui["view"], "linking")
            text = "\n".join(dashboard.strip(l)
                              for l in dashboard.build_screen())
            self.assertIn("plaid down", text)
            self.assertIn("CONNECT ACCOUNT", text)
            self.press("\x1b", [], readable=False)
            self.assertEqual(dashboard._ui["view"], "list")

    def test_esc_cancels_active_link(self):
        def slow_link(status=None, cancel=None, **kw):
            cancel.wait(3)
            raise RuntimeError("cancelled")
        with mock.patch.object(plaid, "link_access_token",
                               side_effect=slow_link):
            self.press("a", [], readable=False)
            time.sleep(0.05)
            self.press("\x1b", [], readable=False)  # esc -> cancel.set()
            self.assertTrue(self.wait_flag("cancelled"))
            dashboard.check_link()
            self.assertEqual(dashboard._ui["view"], "list")

    def test_a_ignored_in_detail_view(self):
        dashboard._ui["view"] = "detail"
        self.press("a", [], readable=False)
        self.assertEqual(dashboard._ui["view"], "detail")

    def test_a_connects_from_taxes(self):
        with mock.patch.object(plaid, "link_access_token",
                               return_value="access-new") as m, \
             mock.patch.object(plaid, "reset_cache"), \
             mock.patch.object(dashboard, "fetch_data"):
            dashboard._ui["page"] = "taxes"
            self.press("a", [], readable=False)
            self.assertEqual(dashboard._ui["view"], "linking")
            self.assertTrue(self.wait_flag("done"))
            m.assert_called_once()

    def test_arrows_ignored_while_linking(self):
        dashboard._ui["view"] = "linking"
        dashboard._ui["sel"] = 0
        self.press("\x1b", [b"[", b"B"])  # down: no selection movement
        self.assertEqual(dashboard._ui["sel"], 0)
        self.press("\x1b", [b"[", b"C"])  # right: no page switch mid-link
        self.assertEqual(dashboard._ui["page"], "finance")

    def test_left_arrow_cancels_like_esc(self):
        cancel = threading.Event()
        dashboard._link.update(cancel=cancel)
        dashboard._ui["view"] = "linking"
        self.press("\x1b", [b"[", b"D"])
        self.assertTrue(cancel.is_set())

    def test_check_link_ignores_other_views(self):
        dashboard._link["done"] = True
        dashboard.check_link()
        self.assertEqual(dashboard._ui["view"], "list")

    def test_linking_view_status_and_error(self):
        dashboard._ui["view"] = "linking"
        dashboard._link.update(status="Link page at http://127.0.0.1:8765/")
        lines = dashboard.build_screen()
        for l in lines:
            self.assertLessEqual(len(dashboard.strip(l)), 100)
        text = "\n".join(dashboard.strip(l) for l in lines)
        self.assertIn("CONNECT ACCOUNT", text)
        self.assertIn("Link page at", text)
        self.assertIn("esc cancel", text)
        dashboard._link.update(status="", error="boom")
        text = "\n".join(dashboard.strip(l)
                          for l in dashboard.build_screen())
        self.assertIn("boom", text)
        self.assertIn("esc back", text)


class TestFetchLoopPlaid(unittest.TestCase):
    def setUp(self):
        set_state(data=None, error=None, fetched_at=None)

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def test_plaid_accounts_merged_into_data(self):
        cc = {"id": "p1", "provider": "Plaid", "kind": "credit",
              "nickname": "Credit Card", "availableBalance": 3800.0}
        txn = {"id": "pt1", "amount": -50.0}
        with mock.patch.object(mercury, "accounts", return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]), \
             mock.patch.object(plaid, "configured", return_value=True), \
             mock.patch.object(plaid, "normalized_accounts", return_value=[cc]), \
             mock.patch.object(plaid, "normalized_transactions",
                               return_value=[txn]):
            dashboard.fetch_loop(FakeStop())
        with dashboard._state_lock:
            data = dashboard._state["data"]
        self.assertEqual(len(data), 2)
        self.assertEqual(data[1][0]["kind"], "credit")
        self.assertEqual(data[1][1], [txn])

    def test_plaid_failure_does_not_kill_mercury(self):
        with mock.patch.object(mercury, "accounts", return_value=[SAMPLE_ACCT]), \
             mock.patch.object(mercury, "transactions", return_value=[]), \
             mock.patch.object(plaid, "configured", return_value=True), \
             mock.patch.object(plaid, "normalized_accounts",
                               side_effect=RuntimeError("plaid down")):
            dashboard.fetch_loop(FakeStop())
        with dashboard._state_lock:
            data, error = dashboard._state["data"], dashboard._state["error"]
        self.assertIsNone(error)
        self.assertEqual(len(data), 1)


class TestPlaidSetup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.token_file = Path(self.tmp.name) / ".plaid_token"
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(plaid, "TOKEN_FILE",
                                                   self.token_file))

    def tearDown(self):
        self.stack.close()
        self.tmp.cleanup()

    def test_save_token_sets_mode_600(self):
        plaid_setup.save_token("access-y")
        self.assertEqual(self.token_file.read_text(), "access-y")
        self.assertEqual(oct(self.token_file.stat().st_mode & 0o777), "0o600")

    def test_show_prints_accounts(self):
        acct = {"name": "Credit Card ••1234", "kind": "credit",
                "availableBalance": 3800.0}
        buf = io.StringIO()
        with mock.patch.object(plaid, "load_access_token",
                               return_value="access-sandbox-1234567890"), \
             mock.patch.object(plaid, "normalized_accounts",
                               return_value=[acct]), \
             contextlib.redirect_stdout(buf):
            plaid_setup.show()
        text = buf.getvalue()
        self.assertIn("connected accounts", text)
        self.assertIn("Credit Card", text)
        self.assertIn("$3,800.00", text)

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
             mock.patch.object(plaid, "load_access_token",
                               return_value="access-y"), \
             mock.patch.object(plaid, "normalized_accounts",
                               return_value=[]), \
             contextlib.redirect_stdout(buf):
            self.assertEqual(plaid_setup.main(["public-x"]), 0)
        self.assertEqual(self.token_file.read_text(), "access-y")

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
        self.assertEqual(self.token_file.read_text(), "access-y")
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
        self.assertEqual(self.token_file.read_text(), "access-y")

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


class TestPlaidSetupEntry(unittest.TestCase):
    def test_module_runs_as_main(self):
        import runpy
        with mock.patch.object(sys, "argv",
                               ["plaid_setup.py", "--show"]), \
             mock.patch.object(plaid, "load_access_token",
                               return_value="access-sandbox-xyz"), \
             mock.patch.object(plaid, "normalized_accounts", return_value=[]), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                runpy.run_path(plaid_setup.__file__, run_name="__main__")
        self.assertEqual(cm.exception.code, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)