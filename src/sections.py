"""Box sections shared by the views: top bar, footer, account, taxes,
and real-estate boxes.

Every section is a pure function of its arguments — selection rows come
in as `sel` rather than being read from shared state — so the views stay
the only place that knows about navigation.
"""

from src import properties
from src.accounts import acct_balance, acct_label
from src.formatting import fmt_bal
from src.state import freshness
from src.terminal import (BOLD, CYAN, DIM, GREEN, GREY, MAGENTA, RED, RESET,
                          box, highlight, spread, strip)
from src.transactions import desc_width, is_tax_related, txn_line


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


def account_section(W, data, name, sel, base=0, empty_msg="no accounts"):
    """Selectable box: one card per account, with a total in the title.

    `sel` is the global selection index and `base` the number of accounts
    preceding this section in selection order (the CASH list), so the ›
    marker tracks the global selection. Returns the box rows plus the
    box-relative row of each account card, so the list view can scroll
    the selection into view.
    """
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


def taxes_section(W, H, data, linked, props):
    """TAXES box: tax payments plus the rental position, newest first.

    The row cap follows the screen height: everything that fits is
    shown, and only a list taller than the box folds behind the
    "… and N more" line.
    """
    matches = [(a, t, None) for a, txns in data
               for t in txns if is_tax_related(t)]
    # rental income and the deductible expenses that offset it, each
    # labelled with the matched pattern's category
    matches += properties.rental_tax_txns(props, data)
    matches.sort(key=lambda at: at[1].get("postedAt") or "", reverse=True)
    # net of everything shown — tax payments and rental costs out,
    # rental income in
    total = sum(t.get("amount") or 0 for _, t, _ in matches)
    title = f"TAXES ({GREEN}{fmt_bal(total)}{RESET})"
    if not matches:
        return box(title, CYAN,
                   ["", f"{DIM}no tax transactions{RESET}", ""], W)
    # rows that fit: screen - topbar(3) - blanks(2) - box borders(2)
    # - the box's leading/trailing blank(2) - legend(1); the "more"
    # line takes one of those when it appears
    cap = max(H - 10, 3)
    overflow = len(matches) > cap
    shown = matches[:cap - 1] if overflow else matches
    desc_w = desc_width(W)
    body = [""]
    for a, t, category in shown:
        body.append(txn_line(t, desc_w,
                             linked=(a.get("id"), t.get("id")) in linked,
                             category=category))
    if overflow:
        body.append(f"{DIM}… and {len(matches) - len(shown)} more{RESET}")
    body.append("")
    return box(title, CYAN, body, W)


def real_estate_section(W, properties_list, sel, base=0, data=None):
    """REAL ESTATE box: hand-entered properties, in file order.

    Property rows take part in list selection (`sel` is the global
    selection index, `base` the number of selectable rows before this
    section), so ↓ walks from the last account straight onto the
    properties. Returns the box rows plus the box-relative row of each
    property.
    """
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