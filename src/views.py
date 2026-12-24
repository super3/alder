"""Screen construction and rendering: views, frames, and layout patches.

build_screen() is the only stateful entry point: layout() computes the
frame plus the UI-state patch it implies (clamped selection, consumed
scroll request, clamped offsets) and build_screen applies that patch,
so everything below layout() is a pure function of its arguments.
"""

import sys
from datetime import date

from src import selection
from src import state
from src.accounts import acct_balance, acct_label, acct_tail
from src.formatting import fmt_bal
from src.links import link_map
from src.plaid import apply_rename, load_names
from src.properties import category_breakdown, matched_txns
from src.sections import (account_section, estimate_section, footer,
                          real_estate_section, rental_section, taxes_section,
                          top_bar)
from src.terminal import (BOLD, CYAN, DIM, GREEN, GREY, HIDE_CURSOR, HOME,
                          MAGENTA, RED, RESET, box, screen_size, spread)
from src.transactions import desc_width, txn_header, txn_line


def connect_view(W, data, page):
    """CONNECT tab: the Plaid Link prompt — ⏎ (or a) starts the flow."""
    body = ["",
            f"  {DIM}Connect a credit-card account via Plaid Link.{RESET}",
            "",
            f"  {CYAN}{BOLD}⏎{RESET} or {CYAN}{BOLD}a{RESET}   open the Link window",
            f"  {DIM}the access token stays on this machine (.plaid_token){RESET}",
            ""]
    return (top_bar(W, data, None, page) + [""]
            + box("CONNECT ACCOUNT", CYAN, body, W)
            + ["", footer("⏎ connect  ←/→ tabs")])


def linking_view(W, data, page):
    """Plaid Link in progress: status, or the error with a way back."""
    s = state.link().snapshot()
    if s["error"]:
        body = ["", f"  {RED}{s['error'][:W - 8]}{RESET}", "",
                f"  {DIM}press esc to go back{RESET}", ""]
        hint = "esc back"
    else:
        status = s["status"] or "Opening Plaid Link\u2026"
        body = ["", f"  {status[:W - 8]}", "",
                f"  {DIM}finish in the browser window · esc cancels{RESET}", ""]
        hint = "esc cancel"
    return (top_bar(W, data, None, page) + [""]
            + box("CONNECT ACCOUNT", CYAN, body, W)
            + ["", footer(hint)])


def list_view(W, H, cash, credit, props, data, sel, list_off, scroll, page):
    """The finance list: CASH, CREDIT CARDS, then tracked properties.

    Returns the frame plus a patch with the clamped list offset and the
    consumed scroll request (when there was one).
    """
    cash_box, cash_items = account_section(W, cash, "CASH", sel=sel)
    sections = [(cash_box, cash_items)]
    credit_box, credit_items = account_section(
        W, credit, "CREDIT CARDS", sel=sel, base=len(cash),
        empty_msg="no credit cards")
    sections.append((credit_box, credit_items))
    if props:
        # tracked properties are opt-in: the section appears only when
        # .properties.json has entries
        re_box, re_items = real_estate_section(
            W, props, sel=sel, base=len(cash) + len(credit), data=data)
        sections.append((re_box, re_items))
    body = []
    item_rows = []  # body row of each selectable item, in selection order
    for i, (sec, items) in enumerate(sections):
        if i:
            body.append("")  # blank line between sections
        base = len(body)
        body += sec
        item_rows += [base + r for r in items]
    # fixed rows: top bar (3), blank after it (1), blank + footer (2)
    avail = max(H - 6, 3)
    max_off = max(len(body) - avail, 0)
    off = list_off
    # keep the selected row on screen: ↓ walks accounts into the real
    # estate rows, and the view follows the selection
    if 0 <= sel < len(item_rows):
        row = item_rows[sel]
        if row < off:
            off = row
        elif row > off + avail - 1:
            off = row - avail + 1
    patch = {}
    if scroll:
        # nothing left to select: jump a full page in the requested
        # direction (clamped to the content below); the patch consumes
        # the request so the next frame does not jump again
        off += scroll * avail
        patch["scroll"] = 0
    off = max(0, min(off, max_off))
    patch["list_off"] = off
    return (top_bar(W, cash, None, page) + [""]
            + body[off:off + avail]
            + ["", footer("↑/↓ select  ⏎ open  ←/→ tabs", refresh=True)],
            patch)


def taxes_view(W, H, cash, data, linked, props, page):
    # rental income and its deductible costs first — the income side —
    # then the tax payments, then the estimate; the two row lists split
    # the height left after the fixed estimate box and the chrome
    cap = max((H - 22) // 2, 3)
    return (top_bar(W, cash, None, page) + [""]
            + rental_section(W, cap, data, linked, props)
            + [""]
            + taxes_section(W, cap, data, linked)
            + [""]
            + estimate_section(W, props, data)
            + ["", footer("←/→ tabs", refresh=True)])


def txn_list_view(W, H, page, data, title, label, entries, linked, offset,
                  right, empty_msg, breakdown=None):
    """One scrollable transaction list: an account's or a property's.

    `entries` are (account, txn, category) triples, newest first; a None
    category falls back to the transaction's own label. `right` is the
    prepared summary figure (balance or total). `breakdown` is an
    optional (title, rows) box rendered above the transactions — the
    property's per-category net; its box chrome and rows shrink the
    transaction window. Returns the frame plus a patch with the clamped
    scroll offset.
    """
    # rows for txns: screen - topbar(3) - blank(1) - box borders(2)
    # - body blanks + summary + header(4) - legend(2); the breakdown box
    # adds its own borders, a separator blank, and its rows
    breakdown = breakdown or None
    chrome = 15 if breakdown else 12
    max_rows = max(H - chrome - (len(breakdown[1]) if breakdown else 0), 3)
    off = max(0, min(offset, max(len(entries) - max_rows, 0)))
    end = min(off + max_rows, len(entries))
    inner = W - 4
    left = (f"{DIM}{label}{RESET} {GREY}{len(entries)}{RESET}   "
            f"{DIM}SHOWING{RESET} {GREY}{off + 1}-{end}{RESET}")
    summary = spread(left, right, inner)
    desc_w = desc_width(W)
    body = ["", summary, "", txn_header(desc_w)]
    window = entries[off:end]
    if window:
        for acct, t, category in window:
            body.append(txn_line(t, desc_w,
                                 linked=(acct.get("id"), t.get("id")) in linked,
                                 category=category))
    else:
        body.append(f"{DIM}{empty_msg}{RESET}")
    frames = top_bar(W, data, None, page) + [""]
    if breakdown:
        frames += box(breakdown[0], CYAN, breakdown[1], W) + [""]
    frames += box(title, MAGENTA, body, W)
    frames += ["", footer("↑/↓ scroll  esc/← back", refresh=True)]
    return frames, {"offset": off}


def detail_view(W, H, data, linked, sel, offset, page):
    """Transactions for the selected account, scrollable."""
    acct, txns = data[sel]
    entries = [(acct, t, None) for t in txns]
    bal = acct_balance(acct)
    tail = acct_tail(acct)
    title = (f"ACCOUNT · {acct_label(acct)}"
             + (f" {tail}" if tail else "") + " · TRANSACTIONS")
    right = f"{DIM}BALANCE{RESET} {GREEN}{BOLD}{fmt_bal(bal)}{RESET}"
    return txn_list_view(W, H, page, data, title, "TRANSACTIONS", entries,
                         linked, offset, right, "no transactions")


def property_detail_view(W, H, prop, data, linked, offset, page):
    """Transactions matched to one property, across every account.

    A property carries regex patterns in .properties.json (e.g. an HOA's
    name); every transaction whose description matches one of them shows
    up here, newest first, with the pattern's category label (HOA fee,
    insurance, …) in the category column. Above the transactions sits a
    box of per-category figures — rent, property tax, landlord insurance,
    HOA fees, maintenance — the MONTHLY column the steady-state rate and
    the YEARLY column the actual year-to-date total, so a non-recurring
    charge shows the same figure in both; bills declared "annual" read
    as their monthly accrual. Both nets and the period sit in the title.
    """
    matches = matched_txns(prop, data)
    entries = [(a, t, category or "—") for a, t, category in matches]
    total = sum(t.get("amount") or 0 for _, t, _ in matches)
    color = GREEN if total >= 0 else GREY
    right = f"{DIM}TOTAL{RESET} {color}{BOLD}{fmt_bal(total)}{RESET}"
    inner = W - 4
    # one year source for the figures and the title's period label
    year = date.today().year
    rates = category_breakdown(prop, data, year=year)
    # the widest figure (or heading word) sets the column width so both
    # numeric columns right-align under their headings
    width = max([len("MONTHLY"), len("YEARLY")]
                + [len(fmt_bal(v)) for _n, r, y, _a in rates
                   for v in (r, y)])
    b_rows = [" " * max(inner - 2 * width - 2, 0)
              + f"{DIM}{BOLD}{'MONTHLY':>{width}}  {'YEARLY':>{width}}{RESET}"]
    monthly_net = 0.0
    ytd_net = 0.0
    for name, rate, yearly, annual in rates:
        monthly_net += rate
        ytd_net += yearly
        rc = GREEN if rate >= 0 else GREY
        m = fmt_bal(rate)
        y = fmt_bal(yearly)
        figures = (f"{rc}{BOLD}{m:>{width}}{RESET}  "
                   f"{rc}{BOLD}{y:>{width}}{RESET}")
        b_rows.append(spread(f"{DIM}{name}{RESET}", figures, inner))
    breakdown = None
    if b_rows:
        nc = GREEN if monthly_net >= 0 else GREY
        yc = GREEN if ytd_net >= 0 else GREY
        breakdown = (f"NET \u00b7 {year} YTD"
                     f" ({nc}{BOLD}{fmt_bal(monthly_net)}/mo{RESET}"
                     f"{DIM} \u00b7 {RESET}"
                     f"{yc}{BOLD}{fmt_bal(ytd_net)}/yr{RESET})",
                     b_rows)
    title = f"{prop.get('label') or 'Property'} \u00b7 TRANSACTIONS"
    return txn_list_view(W, H, page, data, title, "MATCHED TRANSACTIONS",
                         entries, linked, offset, right,
                         "no matching transactions", breakdown=breakdown)


def layout():
    """The frame for the next draw plus the UI-state patch it implies.

    Pure: nothing here writes state — build_screen applies the patch
    (clamped selection, consumed scroll request, clamped offsets).
    """
    W, H = screen_size()
    data, error, _fetched = state.snapshot()
    if data is None and error is None:
        data, error = [], "loading\u2026"
    ui = state.ui()
    patch = {}

    if error and not data:
        title = "ERROR" if error != "loading\u2026" else "LOADING"
        color = RED if error != "loading\u2026" else DIM
        return (top_bar(W, data, error) + [""]
                + box(title, color, ["", f"{error[:W - 8]}", ""], W)), patch

    # local renames apply at render time so .plaid_names.json edits show
    # up on the next redraw instead of the next fetch (up to an hour away)
    renames = load_names()
    if renames:
        data = [(apply_rename(a, renames), txns) for a, txns in data]

    # transfers between accounts: both sides flagged, once per frame
    linked = link_map(data)
    cash, credit, props = selection.navigable(data)

    # selection spans CASH, CREDIT, then tracked properties; hidden kinds
    # (loans, investments) are not navigable at all
    sel = ui["sel"]
    limit = len(cash) + len(credit) + len(props) - 1
    if sel > limit:
        sel = max(limit, 0)
        patch["sel"] = sel

    page = ui["page"]
    if ui["view"] == "linking":
        return linking_view(W, data, page), patch  # the flow wins over any page
    if page == "connect":
        return connect_view(W, data, page), patch
    if page == "taxes":
        return taxes_view(W, H, cash, data, linked, props, page), patch
    if ui["view"] == "detail":
        # the selection spans accounts first, then properties: route the
        # detail view by where the selection sits
        n = len(cash) + len(credit)
        if sel < n:
            if n:
                lines, vp = detail_view(W, H, cash + credit, linked, sel,
                                        ui["offset"], page)
                patch.update(vp)
                return lines, patch
        elif sel - n < len(props):
            lines, vp = property_detail_view(W, H, props[sel - n], data,
                                             linked, ui["offset"], page)
            patch.update(vp)
            return lines, patch
    lines, vp = list_view(W, H, cash, credit, props, data, sel,
                          ui["list_off"], ui["scroll"], page)
    patch.update(vp)
    return lines, patch


def build_screen():
    """The next frame, applying the layout's UI-state patch."""
    lines, patch = layout()
    if "sel" in patch:
        state.set_sel(patch["sel"])
    if "offset" in patch:
        state.set_offset(patch["offset"])
    if "list_off" in patch:
        state.set_list_off(patch["list_off"])
    if "scroll" in patch:
        state.set_scroll(patch["scroll"])
    return lines


def render():
    frame = build_screen()
    _, H = screen_size()
    frame = frame[:H]  # clip so we never draw past the bottom row
    # Absolute positioning + full clear: no newlines at all, so nothing can
    # scroll the screen and stale frames can never survive into the next draw.
    out = ["\x1b[2J"]
    for i, row in enumerate(frame):
        out.append(f"\x1b[{i + 1};1H" + row + "\x1b[K")
    out.append(HOME)
    out.append(HIDE_CURSOR)
    sys.stdout.write("".join(out))
    sys.stdout.flush()