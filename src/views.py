"""Screen construction and rendering: top bar, sections, views, frames."""

import sys

from src.accounts import (acct_balance, acct_label, acct_tail, apply_order,
                          is_cash, is_credit)
from src.formatting import fmt_bal
from src.plaid import load_names
from src import links, properties
from src.state import _link, _state, _state_lock, _ui, freshness
from src.terminal import (BOLD, CYAN, DIM, GREEN, GREY, HIDE_CURSOR, HOME,
                      MAGENTA, RED, RESET, box, highlight, screen_size,
                      spread, strip)
from src.transactions import AMT_W, CAT_W, DATE_W, is_tax_related, txn_header, txn_line


def footer(hint, refresh=False):
    """Dim key legend along the bottom of a view."""
    text = f"{hint}  q quit"
    if refresh:
        text += " · refresh 10s · data cached 1h"
    return f"{DIM}{text}{RESET}"


def top_bar(W, data, error, page=None):
    data = data or []
    left = f"{CYAN}FINANCE{RESET}"
    if page is not None:
        # tabs: active one bright, the others dim
        tabs = "  ".join(
            f"{CYAN}{BOLD}[{lbl}]{RESET}" if p == page else f"{DIM}{lbl}{RESET}"
            for p, lbl in (("finance", "Accounts"), ("taxes", "Taxes"),
                           ("connect", "Connect")))
        left = f"{left}  {tabs}"
    if error and error != "loading\u2026":
        right = f"{RED}♦ ERROR{RESET}"
    elif error == "loading\u2026":
        right = f"{DIM}○ loading…{RESET}"
    elif data:
        right = f"{GREEN}● all ok{RESET}"
    else:
        right = f"{DIM}○ no data{RESET}"
    top_line = left
    inner = W - 4
    avail = max(inner - len(strip(right)) - 1, 0)
    if len(strip(top_line)) > avail:
        top_line = strip(top_line)[:avail]
    gap = inner - len(strip(top_line)) - len(strip(right))
    top_line = top_line + " " * max(gap, 1) + right
    return [CYAN + "┌" + "─" * (W - 2) + "┐" + RESET,
            CYAN + "│" + RESET + " " + top_line + " " + CYAN + "│" + RESET,
            CYAN + "└" + "─" * (W - 2) + "┘" + RESET]


def account_card(W, acct, selected, fresh):
    """Two-line card: name + balance over kind + data freshness."""
    inner = W - 4
    bal = acct_balance(acct)
    mark = f"{CYAN}{BOLD}›{RESET}" if selected else " "
    name = f"{MAGENTA}{BOLD if selected else ''}{acct_label(acct)}{RESET}"
    kind = f"{DIM}{acct.get('kind', '').capitalize()}{RESET}"
    card = [
        spread(f"{mark} {name}", f"{GREEN}{BOLD}{fmt_bal(bal)}{RESET}", inner),
        spread(f"  {kind}", f"{GREY}{fresh}{RESET}", inner),
    ]
    if selected:
        card = [highlight(c, inner) for c in card]
    return card


def account_section(W, data, name, base=0, empty_msg="no accounts"):
    """Selectable box: one card per account, with a total in the title.

    `base` is the number of accounts preceding this section in selection
    order (the CASH list), so the › marker tracks the global selection.
    Returns the box rows plus the box-relative row of each account card,
    so the list view can scroll the selection into view.
    """
    sel = _ui["sel"]
    fresh = freshness()
    total = sum(acct_balance(a) for a, _ in data)
    title = f"{name} ({GREEN}{fmt_bal(total)}{RESET})"
    if not data:
        return box(title, CYAN, ["", f"{DIM}{empty_msg}{RESET}", ""], W), []
    rows = []
    items = []
    for i, (acct, _txns) in enumerate(data):
        if i:
            rows.append("")  # separate account cards
        items.append(len(rows) + 1)  # +1: the box top border comes first
        rows += account_card(W, acct, base + i == sel, fresh)
    return box(title, CYAN, rows, W), items


def taxes_section(W, data, linked, props):
    """TAXES box: tax-related transactions across all accounts, newest first."""
    matches = [(a, t) for a, txns in data for t in txns if is_tax_related(t)]
    # rental income is taxable, so it belongs here beside tax payments
    matches += properties.taxable_income_txns(props, data)
    matches.sort(key=lambda at: at[1].get("postedAt") or "", reverse=True)
    total = sum(abs(t.get("amount") or 0) for _, t in matches)
    title = f"TAXES ({GREEN}${total:,.2f}{RESET})"
    if not matches:
        return box(title, CYAN,
                   ["", f"{DIM}no tax transactions{RESET}", ""], W)
    desc_w = max(16, W - 4 - DATE_W - CAT_W - AMT_W - 2 - 8 - 3 - 2)
    body = [""]
    for a, t in matches[:8]:
        body.append(txn_line(t, desc_w,
                             linked=(a.get("id"), t.get("id")) in linked))
    if len(matches) > 8:
        body.append(f"{DIM}… and {len(matches) - 8} more{RESET}")
    body.append("")
    return box(title, CYAN, body, W)


def connect_view(W, data):
    """CONNECT tab: the Plaid Link prompt — ⏎ (or a) starts the flow."""
    body = ["",
            f"  {DIM}Connect a credit-card account via Plaid Link.{RESET}",
            "",
            f"  {CYAN}{BOLD}⏎{RESET} or {CYAN}{BOLD}a{RESET}   open the Link window",
            f"  {DIM}the access token stays on this machine (.plaid_token){RESET}",
            ""]
    return (top_bar(W, data, None, _ui["page"]) + [""]
            + box("CONNECT ACCOUNT", CYAN, body, W)
            + ["", footer("⏎ connect  ←/→ tabs")])


def linking_view(W, data):
    """Plaid Link in progress: status, or the error with a way back."""
    if _link["error"]:
        body = ["", f"  {RED}{_link['error'][:W - 8]}{RESET}", "",
                f"  {DIM}press esc to go back{RESET}", ""]
        hint = "esc back"
    else:
        status = _link["status"] or "Opening Plaid Link\u2026"
        body = ["", f"  {status[:W - 8]}", "",
                f"  {DIM}finish in the browser window · esc cancels{RESET}", ""]
        hint = "esc cancel"
    return (top_bar(W, data, None, _ui["page"]) + [""]
            + box("CONNECT ACCOUNT", CYAN, body, W)
            + ["", footer(hint)])


def real_estate_section(W, properties_list, base=0, data=None):
    """REAL ESTATE box: hand-entered properties, in file order.

    Property rows take part in list selection (`base` is the number of
    selectable rows before this section), so ↓ walks from the last
    account straight onto the properties. Returns the box rows plus the
    box-relative row of each property.
    """
    sel = _ui["sel"]
    inner = W - 4
    title = f"REAL ESTATE ({len(properties_list)})"
    rows = []
    items = []
    for i, p in enumerate(properties_list):
        if i:
            rows.append("")  # separate property rows
        items.append(len(rows) + 1)  # +1: the box top border comes first
        selected = base + i == sel
        mark = f"{CYAN}{BOLD}›{RESET}" if selected else " "
        addr = f"{MAGENTA}{BOLD if selected else ''}{p['address']}{RESET}"
        # the right-hand figure is the monthly balance — rent in, costs
        # out, so a rental reads positive and an owner-occupied home
        # negative — falling back to a hand-entered property value
        mb = properties.monthly_balance(p, data) if data is not None else None
        value = p.get("value")
        if mb is not None:
            sign = "+" if mb >= 0 else "-"
            color = GREEN if mb >= 0 else GREY
            val = f"{color}{BOLD}{sign}${abs(mb):,.2f}/mo{RESET}"
            line = spread(f"{mark} {addr}", val, inner)
        elif isinstance(value, (int, float)):
            val = f"{GREEN}{BOLD}${value:,.0f}{RESET}"
            line = spread(f"{mark} {addr}", val, inner)
        else:
            line = f"{mark} {addr}"
        if selected:
            line = highlight(line, inner)
        rows.append(line)
        if p.get("label"):
            # address is the primary row, label the dim subline — the
            # same name-over-kind order as the account cards
            lab = f"  {DIM}{p['label']}{RESET}"
            rows.append(highlight(lab, inner) if selected else lab)
    return box(title, CYAN, rows, W), items


def list_view(W, H, cash, credit, properties_list, data):
    cash_box, cash_items = account_section(W, cash, "CASH")
    sections = [(cash_box, cash_items)]
    credit_box, credit_items = account_section(
        W, credit, "CREDIT CARDS", base=len(cash),
        empty_msg="no credit cards")
    sections.append((credit_box, credit_items))
    if properties_list:
        # tracked properties are opt-in: the section appears only when
        # .properties.json has entries
        re_box, re_items = real_estate_section(
            W, properties_list, base=len(cash) + len(credit), data=data)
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
    off = _ui["list_off"]
    # keep the selected row on screen: ↓ walks accounts into the real
    # estate rows, and the view follows the selection
    if 0 <= _ui["sel"] < len(item_rows):
        row = item_rows[_ui["sel"]]
        if row < off:
            off = row
        elif row > off + avail - 1:
            off = row - avail + 1
    req = _ui["scroll"]
    if req:
        # nothing left to select: jump a full page in the requested
        # direction (clamped to the content below)
        _ui["scroll"] = 0
        off += req * avail
    off = max(0, min(off, max_off))
    _ui["list_off"] = off
    return (top_bar(W, cash, None, _ui["page"]) + [""]
            + body[off:off + avail]
            + ["", footer("↑/↓ select  ⏎ open  ←/→ tabs", refresh=True)])


def taxes_view(W, cash, data, linked, props):
    return (top_bar(W, cash, None, _ui["page"]) + [""]
            + taxes_section(W, data, linked, props)
            + ["", footer("←/→ tabs", refresh=True)])


def detail_view(W, H, data, linked):
    """Transactions for the selected account, scrollable."""
    sel = min(max(_ui["sel"], 0), max(len(data) - 1, 0))
    acct, txns = data[sel]
    # rows for txns: screen - topbar(3) - blanks(2) - box borders(2)
    #               - summary(1) - header(1) - legend(1)
    max_rows = max(H - 10, 3)
    off = max(0, min(_ui["offset"], max(len(txns) - max_rows, 0)))
    _ui["offset"] = off

    bal = acct_balance(acct)
    end = min(off + max_rows, len(txns))
    inner = W - 4
    left = (f"{DIM}TRANSACTIONS{RESET} {GREY}{len(txns)}{RESET}   "
            f"{DIM}SHOWING{RESET} {GREY}{off + 1}-{end}{RESET}")
    right = f"{DIM}BALANCE{RESET} {GREEN}{BOLD}{fmt_bal(bal)}{RESET}"
    summary = spread(left, right, inner)
    desc_w = max(16, W - 4 - DATE_W - CAT_W - AMT_W - 2 - 8 - 3 - 2)
    body = ["", summary, "", txn_header(desc_w)]
    window = txns[off:end]
    acct_id = acct.get("id")
    if window:
        for t in window:
            body.append(txn_line(t, desc_w,
                                 linked=(acct_id, t.get("id")) in linked))
    else:
        body.append(f"{DIM}no transactions{RESET}")
    tail = acct_tail(acct)
    title = f"ACCOUNT · {acct_label(acct)}" + (f" {tail}" if tail else "") + " · TRANSACTIONS"
    return (top_bar(W, data, None, _ui["page"]) + [""]
            + box(title, MAGENTA, body, W)
            + ["", footer("↑/↓ scroll  esc/← back", refresh=True)])


def property_detail_view(W, H, prop, data, linked):
    """Transactions matched to one property, across every account.

    A property carries regex patterns in .properties.json (e.g. an HOA's
    name); every transaction whose description matches one of them shows
    up here, newest first, with the pattern's category label (HOA fee,
    insurance, …) in the category column.
    """
    matches = properties.matched_txns(prop, data)
    # same row budget as detail_view: topbar, blanks, borders, summary, header
    max_rows = max(H - 10, 3)
    off = max(0, min(_ui["offset"], max(len(matches) - max_rows, 0)))
    _ui["offset"] = off
    end = min(off + max_rows, len(matches))
    inner = W - 4
    left = (f"{DIM}MATCHED TRANSACTIONS{RESET} {GREY}{len(matches)}{RESET}   "
            f"{DIM}SHOWING{RESET} {GREY}{off + 1}-{end}{RESET}")
    total = sum(t.get("amount") or 0 for _, t, _ in matches)
    sign = "+" if total >= 0 else "-"
    right = (f"{DIM}TOTAL{RESET} {GREEN if total >= 0 else GREY}{BOLD}"
             f"{sign}{abs(total):,.2f}{RESET}")
    summary = spread(left, right, inner)
    desc_w = max(16, W - 4 - DATE_W - CAT_W - AMT_W - 2 - 8 - 3 - 2)
    # the shared header: an inline copy once drifted a column from the
    # rows, so titles no longer sat above their values
    body = ["", summary, "", txn_header(desc_w)]
    for acct, t, category in matches[off:end]:
        body.append(txn_line(dict(t, categoryData={"name": category or "—"}),
                             desc_w,
                             linked=(acct.get("id"), t.get("id")) in linked))
    if not matches:
        body.append(f"{DIM}no matching transactions{RESET}")
    label = prop.get("label") or "Property"
    title = f"PROPERTY · {label} · TRANSACTIONS"
    return (top_bar(W, data, None, _ui["page"]) + [""]
            + box(title, MAGENTA, body, W)
            + ["", footer("↑/↓ scroll  esc/← back", refresh=True)])


def build_screen():
    W, H = screen_size()

    with _state_lock:
        data = _state["data"]
        error = _state["error"]
    if data is None and error is None:
        data, error = [], "loading\u2026"

    if error and not data:
        title = "ERROR" if error != "loading\u2026" else "LOADING"
        color = RED if error != "loading\u2026" else DIM
        return (top_bar(W, data, error) + [""]
                + box(title, color, ["", f"{error[:W - 8]}", ""], W))
    # local renames apply at render time so .plaid_names.json edits show
    # up on the next redraw instead of the next fetch (up to an hour away)
    renames = load_names()
    if renames:
        data = [(dict(a, display_name=renames[a["id"]])
                 if a.get("id") in renames else a, txns)
                for a, txns in data]
    # transfers between accounts: both sides flagged, once per frame
    linked = links.link_map(data)
    cash = apply_order([d for d in data if is_cash(d[0])])
    credit = apply_order([d for d in data if is_credit(d[0])])
    props = properties.load()
    # selection spans CASH, CREDIT, then tracked properties; hidden kinds
    # (loans, investments) are not navigable at all
    _ui["sel"] = min(_ui["sel"],
                     max(len(cash) + len(credit) + len(props) - 1, 0))
    if _ui["view"] == "linking":
        return linking_view(W, data)  # the flow wins over any page
    if _ui["page"] == "connect":
        return connect_view(W, data)
    if _ui["page"] == "taxes":
        return taxes_view(W, cash, data, linked, props)
    if _ui["view"] == "detail":
        # the selection spans accounts first, then properties: route the
        # detail view by where the selection sits
        n = len(cash) + len(credit)
        if _ui["sel"] < n:
            if n:
                return detail_view(W, H, cash + credit, linked)
        elif _ui["sel"] - n < len(props):
            return property_detail_view(W, H, props[_ui["sel"] - n], data,
                                        linked)
    return list_view(W, H, cash, credit, props, data)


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
