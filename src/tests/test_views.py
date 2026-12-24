#!/usr/bin/env python3
"""Tests for views.py: sections, views, top bar, and frame rendering."""

import io
import contextlib
import json
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import src.accounts as accounts
from src import properties
from src import state
from src import taxes
from src.formatting import fmt_bal
from src import views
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

    def test_list_view_shows_monthly_balance(self):
        # each property row carries its monthly balance: rent in, costs
        # out — a rental reads positive, an owner-occupied home negative
        acct = dict(SAMPLE_ACCT, id="acct-a")
        txns = [
            # coverage starts on the 1st so no month counts as partial
            {"amount": -12.0, "postedAt": "2026-10-01", "status": "posted",
             "bankDescription": "Sample Store"},
            {"amount": 2799.0, "postedAt": "2026-11-05", "status": "posted",
             "bankDescription": "Sample Rent"},
            {"amount": 2799.0, "postedAt": "2026-12-05", "status": "posted",
             "bankDescription": "Sample Rent"},
            {"amount": -449.13, "postedAt": "2026-11-05", "status": "posted",
             "bankDescription": "Sample Heights HOA"},
            {"amount": -449.13, "postedAt": "2026-12-05", "status": "posted",
             "bankDescription": "Sample Heights HOA"},
        ]
        set_state(data=[(acct, txns)], fetched_at=time.time())
        props = [
            {"label": "Rental", "address": "123 Sample St",
             "patterns": [{"match": "Sample Rent", "category": "Rent"}]},
            {"label": "Primary home", "address": "456 Sample St",
             "patterns": [{"match": "Sample Heights HOA"}]},
        ]
        with mock.patch.object(properties, "load", return_value=props):
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("REAL ESTATE (2)", text)
        self.assertIn("+$2,799.00/mo", text)  # rental: positive
        self.assertIn("-$449.13/mo", text)    # primary home: negative
        self.assert_rows_fit(lines)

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
                state.set_sel(4)  # 2 accounts + the last of 3 props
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
                state.set_scroll(1)
                views.build_screen()
                self.assertEqual(state.ui()["scroll"], 0)  # consumed
                first = state.ui()["list_off"]
                self.assertGreater(first, 0)               # moved down
                state.set_scroll(-1)
                views.build_screen()
                self.assertEqual(state.ui()["list_off"], 0)  # back to top

    def test_list_off_clamped_when_content_fits(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state.set_list_off(50)
        lines = views.build_screen()  # 100x30: one account fits easily
        self.assertEqual(state.ui()["list_off"], 0)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Mercury Checking", text)  # nothing scrolled away

    def test_renames_apply_at_render_time(self):
        # .plaid_names.json edits must show on the next redraw, without
        # waiting for a fetch (the account's baked-in display_name is stale)
        stale = dict(SAMPLE_ACCT, id="acct-9", nickname="Old Name",
                     display_name="Stale Baked-In")
        set_state(data=[(stale, [])], fetched_at=time.time())
        with mock.patch.object(views, "load_names",
                               return_value={"acct-9": "Fresh Name"}):
            text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("Fresh Name", text)
        self.assertNotIn("Stale Baked-In", text)

    def test_rename_absent_keeps_baked_in_display_name(self):
        # when the id is not in the names file, the fetch-time value stands
        renamed = dict(SAMPLE_ACCT, id="acct-8", nickname="x",
                       display_name="Baked In")
        set_state(data=[(renamed, [])], fetched_at=time.time())
        with mock.patch.object(views, "load_names", return_value={}):
            text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("Baked In", text)

    def test_order_file_pins_accounts_to_the_top(self):
        # .account_order.json moves listed accounts to the front of their
        # category, whatever order the providers returned them in
        cc1 = dict(SAMPLE_ACCT, id="cc-1", nickname="Alpha 1",
                   kind="credit", currentBalance=500.0)
        cc2 = dict(SAMPLE_ACCT, id="cc-2", nickname="Beta 2",
                   kind="credit", currentBalance=200.0)
        sav = dict(SAMPLE_ACCT, id="sav-1", nickname="Savings 4242")
        set_state(data=sample_data() + [(cc1, []), (cc2, []), (sav, [])],
                  fetched_at=time.time())
        with tempfile.TemporaryDirectory() as tmp:
            order_file = Path(tmp) / ".account_order.json"
            order_file.write_text(json.dumps(["cc-2", "sav-1"]))
            with mock.patch.object(accounts, "ORDER_FILE", order_file):
                lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        # pinned savings leads CASH; pinned card leads CREDIT CARDS
        self.assertLess(text.index("Mercury Savings"),
                        text.index("Mercury Checking"))
        self.assertLess(text.index("Mercury Beta"),
                        text.index("Mercury Alpha"))

    def test_real_estate_hidden_when_none_tracked(self):
        # setUp patches load to []: the section stays out of the way
        set_state(data=sample_data(), fetched_at=time.time())
        text = "\n".join(strip(l) for l in views.build_screen())
        self.assertNotIn("REAL ESTATE", text)

    def test_taxes_view_shows_connect_tab(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state.set_page("taxes")
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Connect", text)

    def test_detail_view_shows_connect_tab(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state.set_view("detail")
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Connect", text)

    def test_connect_view_renders_prompt(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state.set_page("connect")
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("CONNECT ACCOUNT", text)
        self.assertIn("Plaid Link", text)
        self.assertIn("[Connect]", text)  # the tab is the active one

    def test_detail_view_shows_transactions(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state.set_view("detail")
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("TRANSACTIONS", text)
        self.assertIn("TEST MERCHANT", text)
        self.assertIn("-50.00", text)

    def test_property_detail_shows_matched_transactions(self):
        # a property with a categorized pattern; one account holding a
        # matching txn — the category label takes the category column
        prop = {"label": "Primary home", "address": "123 Sample St",
                "patterns": [{"match": "TEST MERCHANT",
                              "category": "HOA fee"}]}
        txn = dict(SAMPLE_TXN, status="pending")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [txn])], fetched_at=time.time())
            state.set_sel(1)  # the property row, past the one account
            state.set_view("detail")
            lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Primary home · TRANSACTIONS", text)
        self.assertIn("MATCHED TRANSACTIONS", text)
        self.assertIn("TEST MERCHANT", text)
        self.assertIn("HOA fee", text)   # the pattern's category label
        self.assertIn("pending", text)
        self.assertIn("-50.00", text)
        self.assertIn("TOTAL", text)

    def test_detail_view_flags_linked_transfers(self):
        # a payment split across two accounts: the row in the selected
        # account's detail view gets the link icon
        a = dict(SAMPLE_ACCT, id="acct-a")
        b = dict(SAMPLE_ACCT, id="acct-b", nickname="Savings 4242")
        pay_out = dict(SAMPLE_TXN, id="t-out", amount=-35.88,
                       postedAt="2026-12-11T00:00:00Z")
        pay_in = dict(SAMPLE_TXN, id="t-in", amount=35.88,
                      postedAt="2026-12-10")
        set_state(data=[(a, [pay_out]), (b, [pay_in])],
                  fetched_at=time.time())
        state.set_view("detail")  # sel 0 = account a
        lines = [strip(l) for l in views.build_screen()]
        row = next(l for l in lines if "-35.88" in l)
        # the icon sits just right of the name column
        self.assertIn("⚭", row)
        self.assertLess(row.index("TEST MERCHANT"), row.index("⚭"))

    def test_unlinked_rows_have_no_icon(self):
        set_state(data=sample_data(), fetched_at=time.time())
        state.set_view("detail")
        lines = [strip(l) for l in views.build_screen()]
        row = next(l for l in lines if "-50.00" in l)
        self.assertNotIn("⚭", row)

    def test_property_detail_header_aligns_with_rows(self):
        # an inline header once drifted a column from the rows; the
        # shared txn_header keeps titles above their values
        prop = {"label": "Primary home", "address": "123 Sample St",
                "patterns": [{"match": "TEST MERCHANT", "category": "HOA fee"}]}
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [SAMPLE_TXN])],
                      fetched_at=time.time())
            state.set_sel(1)
            state.set_view("detail")
            lines = [strip(l) for l in views.build_screen()]
        header = next(l for l in lines if "TO / FROM" in l)
        row = next(l for l in lines if "TEST MERCHANT" in l)
        self.assertEqual(header.index("TO / FROM"),
                         row.index("TEST MERCHANT"))
        self.assertEqual(header.index("CATEGORY"), row.index("HOA fee"))
        self.assertEqual(header.index("DATE"), row.index("Dec 01, 2026"))

    def test_property_detail_empty_when_nothing_matches(self):
        prop = {"label": "Rental", "address": "9 Elsewhere Rd",
                "patterns": ["Sample Heights HOA"]}
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=sample_data(), fetched_at=time.time())
            state.set_sel(1)
            state.set_view("detail")
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Rental · TRANSACTIONS", text)
        self.assertIn("no matching transactions", text)

    def test_detail_routes_by_selection_not_just_view_flag(self):
        # sel on an account with properties present still shows the account
        prop = {"label": "Primary home", "address": "123 Sample St",
                "patterns": ["TEST MERCHANT"]}
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=sample_data(), fetched_at=time.time())
            state.set_view("detail")  # sel 0 = the account
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("ACCOUNT ·", text)
        self.assertNotIn("PROPERTY ·", text)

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
        state.set_page("taxes")
        lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("TAXES", text)
        self.assertIn("no tax transactions", text)
        self.assertIn("TAXES ($0.00)", text)  # empty section still totals
        self.assertIn("RENTAL ($0.00)", text)
        self.assertIn("no rental transactions", text)

    def test_taxes_section_lists_tax_transactions(self):
        tax_txn = dict(SAMPLE_TXN, amount=-2500.0, status="sent",
                       categoryData={"name": "Taxes"},
                       counterpartyName="IRS",
                       postedAt="2026-09-01T12:00:00Z")
        other = dict(SAMPLE_TXN, amount=-50.0,
                     categoryData={"name": "Food"})
        set_state(data=[(SAMPLE_ACCT, [tax_txn, other])],
                  fetched_at=time.time())
        state.set_page("taxes")
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        # net of what's shown: the -2500 tax payment, no income to offset it
        self.assertIn("TAXES (-$2,500.00)", text)
        self.assertIn("IRS", text)
        # non-tax transactions stay out of the taxes section
        self.assertEqual(text.count("TEST MERCHANT"), 0)

    def test_taxes_section_caps_and_sorts(self):
        # a small screen: the box fills the height available to it and
        # folds the rest behind the "more" line — the cap follows H,
        # not a constant
        txns = [dict(SAMPLE_TXN, amount=-10.0 - i,
                     categoryData={"name": "Taxes"},
                     postedAt=f"2026-09-{i + 1:02d}T12:00:00Z",
                     bankDescription=f"tax payment {i}")
                for i in range(10)]
        set_state(data=[(SAMPLE_ACCT, txns)], fetched_at=time.time())
        state.set_page("taxes")
        with mock.patch.object(views, "screen_size", lambda: (100, 16)):
            text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("… and 8 more", text)       # 2 shown, 8 folded
        self.assertIn("TAXES (-$145.00)", text)   # every txn, not just shown
        # newest first: the most recent payment leads
        self.assertIn("tax payment 9", text)
        self.assertNotIn("tax payment 7", text)   # folded away

    def test_taxes_section_uses_available_height(self):
        # a tall screen shows every row: the old constant eight left
        # most of the screen empty
        txns = [dict(SAMPLE_TXN, amount=-10.0 - i,
                     categoryData={"name": "Taxes"},
                     postedAt=f"2026-09-{i + 1:02d}T12:00:00Z",
                     bankDescription=f"tax payment {i}")
                for i in range(10)]
        set_state(data=[(SAMPLE_ACCT, txns)], fetched_at=time.time())
        state.set_page("taxes")
        with mock.patch.object(views, "screen_size", lambda: (100, 44)):
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertNotIn("more", text)
        for i in range(10):
            self.assertIn(f"tax payment {i}", text)
        self.assert_rows_fit(lines)
        self.assertLessEqual(len(lines), 44)

    def test_taxes_section_includes_rental_income(self):
        # rental income is taxable: a rent deposit matched to a property's
        # "Rent income" pattern shows in the TAXES box beside tax payments
        prop = {"label": "Rental Property", "address": "123 Sample St",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"}]}
        rent = dict(SAMPLE_TXN, amount=2799.0, bankDescription="Sample Rent",
                    postedAt="2026-12-05T12:00:00Z")
        tax = dict(SAMPLE_TXN, amount=-2500.0,
                   categoryData={"name": "Taxes"}, counterpartyName="IRS",
                   postedAt="2026-09-01T12:00:00Z")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [rent, tax])],
                      fetched_at=time.time())
            state.set_page("taxes")
            lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        # the rental income lives in its own box; the tax payment in its
        self.assertIn("RENTAL ($2,799.00)", text)
        self.assertIn("Sample Rent", text)          # the rent deposit row
        self.assertIn("TAXES (-$2,500.00)", text)
        self.assertIn("IRS", text)                  # the tax payment row

    def test_taxes_section_includes_rental_expenses(self):
        # the deductible costs of a rental offset its income in the
        # taxes view: rent in, HOA out, the net figure on the title,
        # each row labelled with its pattern's category
        prop = {"label": "Rental Property", "address": "123 Sample St",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             {"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        rent = dict(SAMPLE_TXN, amount=2799.0, bankDescription="Sample Rent",
                    postedAt="2026-12-05T12:00:00Z")
        hoa = dict(SAMPLE_TXN, amount=-449.13,
                   bankDescription="Sample Heights HOA",
                   postedAt="2026-12-03T12:00:00Z")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [rent, hoa])],
                      fetched_at=time.time())
            state.set_page("taxes")
            lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("RENTAL ($2,349.87)", text)   # 2799 - 449.13
        self.assertIn("Rent income", text)          # the pattern's label
        self.assertIn("HOA fee", text)
        self.assertIn("Sample Rent", text)
        self.assertIn("Sample Heights HOA", text)

    def test_taxes_section_excludes_owner_occupied_costs(self):
        # the home's HOA fee is not a deduction: with no rental income
        # anywhere, the taxes box stays empty
        prop = {"label": "Primary home", "address": "123 Sample St",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "HOA fee"}]}
        hoa = dict(SAMPLE_TXN, amount=-449.13,
                   bankDescription="Sample Heights HOA")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [hoa])],
                      fetched_at=time.time())
            state.set_page("taxes")
            text = "\n".join(strip(l) for l in views.build_screen())
        self.assertIn("no tax transactions", text)
        self.assertIn("TAXES ($0.00)", text)
        self.assertIn("no rental transactions", text)
        self.assertNotIn("Sample Heights HOA", text)

    def test_property_detail_shows_category_breakdown(self):
        # the box above the rows is the monthly P&L: column headings,
        # every canonical category, the annual marker, and the
        # year-to-date period in the title. The exact figures are pinned
        # by the year-parameter tests in test_properties; this one stays
        # structural so it passes in any month and any year
        prop = {"label": "Rental Property", "address": "123 Sample St",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"},
                             {"match": "Sample Heights HOA",
                              "category": "HOA fee"},
                             {"match": "Sample Tax",
                              "category": "Property tax",
                              "period": "annual"}]}
        rent = dict(SAMPLE_TXN, amount=2799.0, bankDescription="Sample Rent",
                    postedAt="2026-12-05T12:00:00Z")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [rent])],
                      fetched_at=time.time())
            state.set_sel(1)
            state.set_view("detail")
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn(f"NET \u00b7 {date.today().year} YTD", text)
        self.assertIn("MONTHLY", text)      # the column headings
        self.assertIn("YEARLY", text)
        for name in ("RENT", "PROPERTY TAX", "LANDLORD INSURANCE",
                     "HOA FEES", "MAINTENANCE", "OTHER"):
            self.assertIn(name, text)
        self.assertNotIn("(annual)", text)  # the period is config, not UI
        self.assert_rows_fit(lines)
        self.assertLessEqual(len(lines), 30)

    def test_primary_home_breakdown_uses_home_categories(self):
        # the home gets the same box, with its own categories: property
        # tax (annual), homeowner's insurance, HOA fees, maintenance —
        # homeowner's, never landlord
        prop = {"label": "Primary home", "address": "123 Sample St",
                "patterns": [{"match": "Sample Heights HOA",
                              "category": "HOA fee"},
                             {"match": "Sample Tax",
                              "category": "Property tax",
                              "period": "annual"},
                             {"match": "Sample Home Insure",
                              "category": "Homeowner insurance"}]}
        hoa = dict(SAMPLE_TXN, amount=-300.0,
                   bankDescription="Sample Heights HOA",
                   postedAt="2026-12-03T12:00:00Z")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [hoa])],
                      fetched_at=time.time())
            state.set_sel(1)
            state.set_view("detail")
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn(f"NET \u00b7 {date.today().year} YTD", text)
        self.assertIn("HOMEOWNER'S INSURANCE", text)
        self.assertNotIn("LANDLORD INSURANCE", text)
        for name in ("PROPERTY TAX", "HOA FEES", "MAINTENANCE", "OTHER"):
            self.assertIn(name, text)
        self.assertIn("MONTHLY", text)
        self.assertIn("YEARLY", text)
        self.assert_rows_fit(lines)
        self.assertLessEqual(len(lines), 30)

    def test_taxes_view_shows_estimate_section(self):
        # the estimate box runs the tracked rental income through the
        # rates; the figures come from src.taxes whatever they are
        rent = dict(SAMPLE_TXN, amount=20000.0,
                    bankDescription="Sample Rent",
                    postedAt=date.today().replace(day=1).isoformat()
                    + "T12:00:00Z")
        prop = {"label": "Rental Property", "address": "123 Sample St",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"}]}
        with mock.patch.object(properties, "load", return_value=[prop]), \
             mock.patch.object(taxes, "CONFIG_FILE",
                               Path("/nonexistent/.taxes.json")):
            set_state(data=[(SAMPLE_ACCT, [rent])], fetched_at=time.time())
            state.set_page("taxes")
            lines = views.build_screen()
        text = "\n".join(strip(l) for l in lines)
        self.assertIn(f"ESTIMATE \u00b7 {date.today().year}", text)
        self.assertIn("ESTIMATED INCOME", text)
        self.assertIn("$20,000.00", text)
        self.assertIn("FEDERAL TAX", text)
        self.assertIn("GEORGIA TAX", text)
        self.assertIn("TOTAL ESTIMATED TAX", text)
        est = taxes.estimate(20000.0)
        self.assertIn(fmt_bal(est["total"]), text)
        self.assert_rows_fit(lines)

    def test_taxes_view_shows_declared_other_income(self):
        # non-rental income declared in .taxes.json joins the estimate
        # base and shows as its own line
        rent = dict(SAMPLE_TXN, amount=20000.0,
                    bankDescription="Sample Rent",
                    postedAt=date.today().replace(day=1).isoformat()
                    + "T12:00:00Z")
        prop = {"label": "Rental Property", "address": "123 Sample St",
                "patterns": [{"match": "Sample Rent",
                              "category": "Rent income"}]}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / ".taxes.json"
        cfg.write_text(json.dumps({"filing_status": "single",
                                   "other_income": 50000}))
        with mock.patch.object(properties, "load", return_value=[prop]), \
             mock.patch.object(taxes, "CONFIG_FILE", cfg):
            set_state(data=[(SAMPLE_ACCT, [rent])], fetched_at=time.time())
            state.set_page("taxes")
            lines = views.build_screen()
            est = taxes.estimate(20000.0)   # config active: 20k + 50k
            self.assertEqual(est["income"], 70000.0)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("OTHER INCOME (declared)", text)
        self.assertIn("$50,000.00", text)
        self.assertIn(fmt_bal(est["total"]), text)

    def test_breakdown_shows_no_annual_marker(self):
        # the period is declared in .properties.json; the breakdown
        # shows plain figures — no "(annual)" cluttering the columns
        prop = {"label": "Rental Property", "address": "123 Sample St",
                "categories": [{"name": "Sample Dues", "period": "annual"}],
                "patterns": [{"match": "Sample Dues",
                              "category": "Sample Dues"}]}
        # the 1st anchors coverage so the month is complete, and the
        # previous month is never the in-flight one
        first_prev = (date.today().replace(day=1)
                      - timedelta(days=1)).replace(day=1)
        anchor = dict(SAMPLE_TXN, amount=-12.0,
                      bankDescription="Sample Store",
                      postedAt=first_prev.isoformat() + "T12:00:00Z")
        dues = dict(SAMPLE_TXN, amount=-480.0, bankDescription="Sample Dues",
                    postedAt=first_prev.replace(day=5).isoformat()
                    + "T12:00:00Z")
        with mock.patch.object(properties, "load", return_value=[prop]):
            set_state(data=[(SAMPLE_ACCT, [anchor, dues])],
                      fetched_at=time.time())
            state.set_sel(1)
            state.set_view("detail")
            lines = [strip(l) for l in views.build_screen()]
        self.assertNotIn("(annual)", "\n".join(lines))
        dues_row = next(l for l in lines if "Sample Dues" in l)
        # the annual row reads as its monthly accrual, plainly
        self.assertIn("-$40.00", dues_row)
        self.assertIn("-$480.00", dues_row)

    def test_detail_view_fits_full_scroll_with_legend(self):
        # the row budget must leave room for the legend: a full page of
        # transactions used to push the frame two rows past the screen,
        # clipping the bottom border and the key legend
        txns = [dict(SAMPLE_TXN, postedAt=f"2026-11-{i + 1:02d}")
                for i in range(30)]
        set_state(data=[(SAMPLE_ACCT, txns)], fetched_at=time.time())
        state.set_view("detail")
        lines = views.build_screen()  # 100x30 from setUp
        self.assertLessEqual(len(lines), 30)
        self.assertIn("q quit", "\n".join(strip(l) for l in lines))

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
        cc = dict(SAMPLE_ACCT, id="cc-1", provider="Sample Bank",
                  nickname="Credit Card 0000", kind="credit",
                  accountNumber="", currentBalance=-600.33,
                  availableBalance=19600.33)
        txn = dict(SAMPLE_TXN, counterpartyName="Test Merchant",
                   categoryData={"name": "Shops"})
        set_state(data=sample_data() + [(cc, [txn])], fetched_at=time.time())
        state.set_sel(1)          # the credit card
        state.set_view("detail")
        lines = views.build_screen()
        self.assert_rows_fit(lines)
        text = "\n".join(strip(l) for l in lines)
        self.assertIn("Sample Bank Credit", text)   # detail title
        self.assertIn("Test Merchant", text)          # the card's transaction
        self.assertIn("-$600.33", text)        # owed balance, not credit line

    def test_credit_section_marks_selected_card(self):
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", currentBalance=500.0)
        set_state(data=sample_data() + [(cc, [])], fetched_at=time.time())
        state.set_sel(1)          # cash has one account; 1 = the card
        text = "\n".join(strip(l) for l in views.build_screen())
        cash_part, credit_part = text.split("CREDIT CARDS (")
        self.assertNotIn("\u203a", cash_part)   # marker left the CASH box
        self.assertIn("\u203a", credit_part)    # and landed in CREDIT
        # cards carry the same data-freshness readout as checking accounts
        self.assertIn("1m ago", credit_part)  # the readout starts at 1m

    def test_sel_clamped_past_navigable_accounts(self):
        loan = dict(SAMPLE_ACCT, id="loan-1", nickname="Student Loan 7777",
                    kind="loan", availableBalance=65262.0)
        cc = dict(SAMPLE_ACCT, id="cc-1", nickname="Card 1111",
                  kind="credit", availableBalance=500.0)
        set_state(data=sample_data() + [(loan, []), (cc, [])],
                  fetched_at=time.time())
        state.set_sel(99)
        lines = views.build_screen()
        # 1 cash + 1 credit are navigable; the loan is not
        self.assertEqual(state.ui()["sel"], 1)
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
        state.set_view("detail")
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
