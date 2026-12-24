"""Transaction rows: category resolution, rendering, and tax matching."""

import re

from src.formatting import date_str, fmt_signed
from src.terminal import BOLD, CYAN, DIM, GREEN, GREY, RESET, YELLOW

DATE_W = 13   # 'Aug 10, 2026'
CAT_W = 22    # category column width
# wide enough for a signed, comma-grouped seven-figure amount (e.g.
# "-9,999,999.99"); a narrower column let big wires overflow and shift
# the amount and status columns out of line
AMT_W = 14
LINK_MARK = "⚭ "   # marks rows whose transaction links another account
LINK_BLANK = "  "  # unlinked rows keep the same width


def txn_category(t):
    """Mercury category name, falling back to mercuryCategory/kind."""
    return ((t.get("categoryData") or {}).get("name")
            or t.get("mercuryCategory")
            or t.get("kind")
            or "")


def desc_width(W):
    """Description column width for the shared row layout at width W.

    A row is: date, description, link mark, category, amount, status,
    inside the box borders and padding — whatever is left over is the
    description's. The constants are the other columns (DATE_W, CAT_W,
    AMT_W, the 8-wide status) plus the box chrome (borders, padding,
    separators, and the margins around the row).
    """
    return max(16, W - 4 - DATE_W - CAT_W - AMT_W - 2 - 8 - 3 - 2)


def txn_line(t, desc_w=25, cat_w=CAT_W, linked=False, category=None):
    """One transaction row. `category` overrides the transaction's own
    category label (the property view shows the matched pattern's label)."""
    iso = t.get("postedAt") or t.get("createdAt", "")
    amt = t.get("amount") or 0
    # To/From: counterparty (nickname preferred). Direction lives in the
    # amount's sign and color — a leading arrow glyph pushed the name off
    # the column start, out of alignment with the TO / FROM header.
    cp = (t.get("counterpartyNickname") or t.get("counterpartyName")
          or t.get("merchant_name") or t.get("bankDescription")
          or t.get("note") or "")
    desc = cp[:desc_w]
    cat = (category if category is not None else txn_category(t))[:cat_w]
    amt_str = fmt_signed(amt)
    amt_color = GREEN if amt >= 0 else GREY
    status = t.get("status", "?")
    status_color = GREEN if status in ("sent", "posted", "completed") else YELLOW
    # explicit separator between every column: without one, a description
    # that fills its column ran straight into the next field. The link
    # marker sits just right of the name and keeps the same width whether
    # or not it is set, so the columns never drift.
    mark = f"{CYAN}{LINK_MARK}{RESET}" if linked else LINK_BLANK
    return (f"{date_str(iso):<{DATE_W}} {GREY}{desc:<{desc_w}}{RESET} {mark}"
            f"{CYAN}{cat:<{cat_w}}{RESET} "
            f"{amt_color}{amt_str:>{AMT_W}}{RESET}  "
            f"{status_color}{status:<8}{RESET}")


def txn_header(desc_w=25, cat_w=CAT_W):
    return (f"{DIM}{BOLD}{'DATE':<{DATE_W}} {'TO / FROM':<{desc_w}} {LINK_BLANK}"
            f"{'CATEGORY':<{cat_w}} {'AMOUNT':>{AMT_W}}  {'STATUS':<8}{RESET}")


_TAX_RE = re.compile(r"\b(?:tax|taxes|irs)\b")


def is_tax_related(t):
    """True when a transaction looks tax-related (category or counterparty).

    Uses word boundaries so unrelated words like 'taxi' or 'first' don't match.
    """
    cat = txn_category(t).lower()
    cp = " ".join(str(t.get(k) or "") for k in
                  ("counterpartyName", "counterpartyNickname", "note",
                   "bankDescription", "merchant_name")).lower()
    return bool(_TAX_RE.search(cat) or _TAX_RE.search(cp))
