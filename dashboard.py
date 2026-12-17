#!/usr/bin/env python3
"""Terminal dashboard: live Mercury checking accounts.

- List view: one selectable row per account.
- Detail view: transactions for the selected account (↑/↓ scroll).
- Auto-reloads when this file or mercury.py changes on disk.
"""

import os
import re
import sys
import threading
import time
from datetime import datetime

import mercury
import plaid

# --- colors (256 palette, from design.md) ---
CYAN = "\x1b[38;5;44m"
GREY = "\x1b[38;5;252m"
DIM = "\x1b[38;5;242m"
MAGENTA = "\x1b[38;5;170m"
GREEN = "\x1b[38;5;71m"
YELLOW = "\x1b[38;5;178m"
RED = "\x1b[38;5;196m"
BOLD = "\x1b[1m"
REV = "\x1b[7m"
RESET = "\x1b[0m"
# subtle selection: dark grey background instead of full reverse video
BG = "\x1b[48;5;236m"

HIDE_CURSOR = "\x1b[?25l"
SHOW_CURSOR = "\x1b[?25h"
HOME = "\x1b[H"

DATE_W = 13   # 'Aug 10, 2026'
CAT_W = 22    # category column width


def screen_size():
    """Current terminal size, queried from the tty directly.

    Never force a width larger than the real terminal: that makes lines
    wrap, which scrolls the screen and mixes old frames into the view.
    """
    try:
        cols, rows = os.get_terminal_size(sys.stdout.fileno())
    except OSError:
        cols, rows = 80, 24
    return max(cols, 20), max(rows, 5)


def strip(s):
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


def fit(s, n):
    """Truncate s to n visible characters, keeping ANSI codes intact."""
    if len(strip(s)) <= n:
        return s
    out = []
    visible = 0
    i = 0
    while i < len(s):
        if s[i] == "\x1b":
            j = s.find("m", i)
            j = len(s) if j == -1 else j
            out.append(s[i:j + 1])
            i = j + 1
        else:
            if visible >= n:
                break
            out.append(s[i])
            visible += 1
            i += 1
    out.append(RESET)
    return "".join(out)


def money(v):
    if v >= 1000:
        return f"${v/1000:.1f}k" if v % 1000 else f"${v/1000:.0f}k"
    return f"${v:,.2f}" if v < 10 else f"${v:.1f}"


def box(title, color, lines, width):
    """Draw a box with title set into the top border."""
    out = []
    inner = width - 4  # content width between side padding
    t = fit(f"─ {title} ", max(width - 4, 1))
    # re-apply the border color after the title: the title may contain its
    # own colors and a trailing RESET, which would otherwise kill the border
    top = (color + "┌" + t + color
           + "─" * max(width - 2 - len(strip(t)), 0) + "┐" + RESET)
    out.append(top)
    for ln in lines:
        ln = fit(ln, inner)
        pad = " " * max(inner - len(strip(ln)), 0)
        out.append(color + "│" + RESET + " " + ln + pad + " " + color + "│" + RESET)
    out.append(color + "└" + "─" * (width - 2) + "┘" + RESET)
    return out


def parse_dt(iso):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None


def date_str(iso):
    """Actual date with year: 'Aug 10, 2026'."""
    dt = parse_dt(iso)
    if dt is None:
        return "?"
    return dt.strftime("%b %d, %Y")


def age_secs(iso):
    dt = parse_dt(iso)
    if dt is None:
        return None
    return (datetime.now(dt.tzinfo) - dt).total_seconds()


def age_color(iso):
    secs = age_secs(iso)
    if secs is None:
        return GREY
    if secs < 86400:
        return GREEN
    if secs < 7 * 86400:
        return YELLOW
    return RED


def _highlight(line, inner):
    """Dark-grey background across the row, keeping the line's own colors."""
    vis = len(strip(line))
    body = BG + line.replace(RESET, RESET + BG)
    return body + " " * max(inner - vis, 0) + RESET


def acct_label(acct):
    """'Checking • 0000' -> 'Mercury Checking' (first word, provider prefix)."""
    nick = (acct.get("nickname") or acct.get("name") or "ACCOUNT").strip()
    words = nick.split()
    first = words[0].capitalize() if words else "Account"
    provider = acct.get("provider") or "Mercury"
    return f"{provider} {first}"


def acct_tail(acct):
    num = acct.get("accountNumber", "")
    return f"••{num[-4:]}" if num else ""


# --- UI state (main thread only) ---
_ui = {"sel": 0, "view": "list", "offset": 0, "page": "finance",
       "dsel": 0}  # account open in detail view; survives top-bar focus
_PAGES = ["finance", "taxes"]
# in-app Plaid Link progress (written by the worker thread, read by the UI)
_link = {"status": "", "error": None, "done": False,
         "cancelled": False, "cancel": None}


def txn_category(t):
    """Mercury category name, falling back to mercuryCategory/kind."""
    return ((t.get("categoryData") or {}).get("name")
            or t.get("mercuryCategory")
            or t.get("kind")
            or "")


def txn_line(t, desc_w=25, cat_w=CAT_W):
    iso = t.get("postedAt") or t.get("createdAt", "")
    amt = t.get("amount") or 0
    # To/From: counterparty (nickname preferred), arrow shows direction
    cp = (t.get("counterpartyNickname") or t.get("counterpartyName")
          or t.get("merchant_name") or t.get("bankDescription")
          or t.get("note") or "")
    desc = (f"{'→ ' if amt < 0 else '← '}{cp}")[:desc_w]
    cat = txn_category(t)[:cat_w]
    amt_str = f"{'-' if amt < 0 else '+'}{abs(amt):,.2f}"
    amt_color = GREEN if amt >= 0 else GREY
    status = t.get("status", "?")
    status_color = GREEN if status in ("sent", "posted", "completed") else YELLOW
    return (f"{age_color(iso)}{date_str(iso):<{DATE_W}}{RESET}"
            f"{GREY}{desc:<{desc_w}}{RESET}"
            f"{CYAN}{cat:<{cat_w}}{RESET}"
            f"{amt_color}{amt_str:>12}{RESET}  "
            f"{status_color}{status:<8}{RESET}")


def txn_header(desc_w=25, cat_w=CAT_W):
    return (f"{DIM}{BOLD}{'DATE':<{DATE_W}}{'TO / FROM':<{desc_w}}"
            f"{'CATEGORY':<{cat_w}}{'AMOUNT':>12}  {'STATUS':<8}{RESET}")


# --- background fetcher: API calls never block the keypress loop ---
_state = {"data": None, "error": None, "fetched_at": None}
_state_lock = threading.Lock()


def fetch_data():
    """One fetch cycle: Mercury (+ optional Plaid) into _state."""
    accts = mercury.accounts()  # all kinds; split into sections below
    data = []
    for a in accts:
        txns = list(mercury.transactions(a["id"], limit=40))
        txns.reverse()  # API returns oldest-first; show newest first
        data.append((a, txns))
    # Plaid (credit cards etc.) — optional; never take down Mercury data
    if plaid.configured():
        try:
            for a in plaid.normalized_accounts():
                data.append((a, plaid.normalized_transactions(a["id"])))
        except Exception:
            pass
    with _state_lock:
        _state["data"], _state["error"] = data, None
        _state["fetched_at"] = time.time()


def fetch_loop(stop):
    while not stop.is_set():
        try:
            fetch_data()
            stop.wait(mercury.CACHE_TTL)      # success: wait a full cache TTL
        except Exception as e:
            with _state_lock:
                _state["error"] = str(e)
            stop.wait(30)                     # failure: retry soon, not in an hour


def start_linking():
    """Begin Plaid Link in a background thread; the TUI shows progress."""
    cancel = threading.Event()
    _link.update(status="requesting link token\u2026", error=None, done=False,
                 cancelled=False, cancel=cancel)
    _ui["view"] = "linking"
    _ui["offset"] = 0
    threading.Thread(target=_link_worker, args=(cancel,),
                     daemon=True).start()


def _link_worker(cancel):
    try:
        plaid.link_access_token(status=lambda m: _link.update(status=m),
                                cancel=cancel)
        plaid.reset_cache()
        try:
            fetch_data()      # show the new card without waiting an hour
        except Exception:
            pass
        _link["done"] = True
    except RuntimeError as e:
        if cancel.is_set():
            _link["cancelled"] = True
        else:
            _link["error"] = str(e)


def check_link():
    """Main-loop hook: leave the linking view when the flow settles."""
    if _ui["view"] != "linking":
        return
    if _link["done"] or _link["cancelled"]:
        _ui["view"] = "list"
    # errors stay on screen until esc dismisses them


def end_linking():
    """esc/left in the linking view: cancel a running flow, or leave it."""
    if _link["error"] or _link["done"] or _link["cancelled"]:
        _ui["view"] = "list"
    else:
        _link["cancel"].set()


def top_bar(W, data, error, page=None, connect=False):
    data = data or []
    left = f"{CYAN}FINANCE{RESET}"
    if page is not None:
        # tabs: active one bright, the other dim
        tabs = "  ".join(
            f"{CYAN}{BOLD}[{lbl}]{RESET}" if p == page else f"{DIM}{lbl}{RESET}"
            for p, lbl in (("finance", "Accounts"), ("taxes", "Taxes")))
        left = f"{left}  {tabs}"
    if error and error != "loading\u2026":
        right = f"{RED}♦ ERROR{RESET}"
    elif error == "loading\u2026":
        right = f"{DIM}○ loading…{RESET}"
    elif data:
        right = f"{GREEN}● all ok{RESET}"
    else:
        right = f"{DIM}○ no data{RESET}"
    if connect:
        # selectable option at the far right; up-arrow from the first
        # account lands here (sel == -1) and enter activates it
        if _ui["sel"] == -1:
            conn = f"{BG}{BOLD}{CYAN}[+ Connect]{RESET}"
        else:
            conn = f"{CYAN}[+ Connect]{RESET}"
        right = f"{right}  {conn}"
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


def is_credit(acct):
    kind = str(acct.get("kind", "")).lower()
    typ = str(acct.get("type", "")).lower()
    return "credit" in kind or "credit" in typ


def is_cash(acct):
    """Cash-equivalent accounts only — loans/investments stay out of CASH."""
    kind = str(acct.get("kind", "")).lower()
    return kind in ("checking", "depository", "savings")


def acct_balance(acct):
    """Balance to display: credit cards → what you owe (current balance,
    negative after a refund), cash accounts → available balance."""
    if is_credit(acct):
        bal = acct.get("currentBalance")
        return bal if bal is not None else (acct.get("availableBalance") or 0)
    return acct.get("availableBalance") or acct.get("currentBalance") or 0


def fmt_bal(bal):
    """'$1,234.56' / '-$600.33' — sign before the dollar sign."""
    return f"-${-bal:,.2f}" if bal < 0 else f"${bal:,.2f}"


def freshness():
    """'14m ago' since the last successful fetch; '—' before the first."""
    with _state_lock:
        fetched_at = _state["fetched_at"]
    return (f"{int((time.time() - fetched_at) // 60)}m ago"
            if fetched_at else "—")


def cash_section(W, data):
    """Selectable CASH box: one two-line card per checking account."""
    sel = _ui["sel"]  # clamped to the full cash+credit range by build_screen
    rows = []
    for i, (acct, txns) in enumerate(data):
        if i:
            rows.append("")  # separate account cards
        bal = acct_balance(acct)
        mark = f"{CYAN}{BOLD}›{RESET}" if i == sel else " "
        name = f"{MAGENTA}{BOLD if i == sel else ''}{acct_label(acct)}{RESET}"
        kind = f"{DIM}{acct.get('kind', '').capitalize()}{RESET}"
        # spread across the full width:
        #   left: name                       right: big balance
        #   left: type                       right: data freshness
        fresh = freshness()
        inner = W - 4

        def spread(left, right):
            gap = inner - len(strip(left)) - len(strip(right))
            return left + " " * max(gap, 1) + right

        card = [
            spread(f"{mark} {name}",
                   f"{GREEN}{BOLD}{fmt_bal(bal)}{RESET}"),
            spread(f"  {kind}",
                   f"{GREY}{fresh}{RESET}"),
        ]
        if i == sel:
            inner = W - 4
            card = [_highlight(c, inner) for c in card]
        rows += card
    body = rows if rows else [f"{DIM}no accounts{RESET}"]
    total = sum(acct_balance(a) for a, _ in data)
    title = f"CASH ({GREEN}{fmt_bal(total)}{RESET})" if data else "CASH"
    return box(title, CYAN, body, W)


def credit_section(W, data, base=0):
    """CREDIT CARDS box: cards if any credit accounts exist, blank otherwise.

    `base` is the number of accounts preceding this section in selection
    order (the CASH list), so the › marker tracks the global selection.
    """
    if not data:
        title = f"CREDIT CARDS ({GREEN}$0.00{RESET})"
        return box(title, CYAN,
                   ["", f"{DIM}no credit cards{RESET}", ""], W)
    sel = _ui["sel"]
    fresh = freshness()
    rows = []
    for i, (acct, txns) in enumerate(data):
        if i:
            rows.append("")
        idx = base + i
        bal = acct_balance(acct)
        mark = f"{CYAN}{BOLD}›{RESET}" if idx == sel else " "
        name = f"{MAGENTA}{BOLD if idx == sel else ''}{acct_label(acct)}{RESET}"
        kind = f"{DIM}{acct.get('kind', '').capitalize()}{RESET}"
        inner = W - 4

        def spread(left, right):
            gap = inner - len(strip(left)) - len(strip(right))
            return left + " " * max(gap, 1) + right

        card = [
            spread(f"{mark} {name}", f"{GREEN}{BOLD}{fmt_bal(bal)}{RESET}"),
            spread(f"  {kind}", f"{GREY}{fresh}{RESET}"),
        ]
        if idx == sel:
            card = [_highlight(c, inner) for c in card]
        rows += card
    total = sum(acct_balance(a) for a, _ in data)
    title = f"CREDIT CARDS ({GREEN}{fmt_bal(total)}{RESET})"
    return box(title, CYAN, rows, W)


def is_tax_related(t):
    """True when a transaction looks tax-related (category or counterparty)."""
    cat = txn_category(t).lower()
    cp = " ".join(str(t.get(k) or "") for k in
                  ("counterpartyName", "counterpartyNickname", "note",
                   "bankDescription", "merchant_name")).lower()
    return ("tax" in cat or "irs" in cat
            or "tax" in cp or "irs" in cp)


def taxes_section(W, data):
    """TAXES box: tax-related transactions across all accounts, newest first."""
    matches = [(a, t) for a, txns in data for t in txns if is_tax_related(t)]
    matches.sort(key=lambda at: at[1].get("postedAt") or "", reverse=True)
    total = sum(abs(t.get("amount") or 0) for _, t in matches)
    title = f"TAXES ({GREEN}${total:,.2f}{RESET})"
    if not matches:
        return box(title, CYAN,
                   ["", f"{DIM}no tax transactions{RESET}", ""], W)
    desc_w = max(16, W - 4 - DATE_W - CAT_W - 14 - 2 - 10)
    body = [""]
    for _, t in matches[:8]:
        body.append(txn_line(t, desc_w))
    if len(matches) > 8:
        body.append(f"{DIM}… and {len(matches) - 8} more{RESET}")
    body.append("")
    return box(title, CYAN, body, W)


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
    legend = f"{DIM}{hint}  q quit{RESET}"
    return (top_bar(W, data, None, _ui["page"]) + [""]
            + box("CONNECT ACCOUNT", CYAN, body, W)
            + ["", legend])


def list_view(W, H, cash, credit):
    legend = (f"{DIM}↑/↓ select  ⏎ open  ←/→ tabs  q quit"
              f" · refresh 10s · data cached 1h{RESET}")
    return (top_bar(W, cash, None, _ui["page"], connect=True) + [""]
            + cash_section(W, cash)
            + [""]
            + credit_section(W, credit, len(cash))
            + ["", legend])


def taxes_view(W, cash, data):
    legend = (f"{DIM}←/→ tabs  q quit · refresh 10s · data cached 1h{RESET}")
    return (top_bar(W, cash, None, _ui["page"], connect=True) + [""]
            + taxes_section(W, data)
            + ["", legend])


def cycle_page(delta):
    """←/→ move between top-level pages (finance monitor <-> taxes)."""
    _ui["page"] = _PAGES[(_PAGES.index(_ui["page"]) + delta) % len(_PAGES)]
    _ui["view"] = "list"
    _ui["offset"] = 0


def detail_view(W, H, data):
    """Transactions for the selected account, scrollable."""
    # while the top-bar option is focused (sel == -1), keep showing the
    # account that was open before it (remembered in _ui["dsel"])
    idx = _ui["sel"] if _ui["sel"] >= 0 else _ui.get("dsel", 0)
    sel = min(max(idx, 0), max(len(data) - 1, 0))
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
    summary = left + " " * max(inner - len(strip(left)) - len(strip(right)), 1) + right
    desc_w = max(16, W - 4 - DATE_W - CAT_W - 14 - 2 - 10)
    body = ["", summary, "", txn_header(desc_w)]
    window = txns[off:end]
    if window:
        for t in window:
            body.append(txn_line(t, desc_w))
    else:
        body.append(f"{DIM}no transactions{RESET}")
    legend = (f"{DIM}↑/↓ scroll  esc/← back  q quit · refresh 10s · data cached 1h"
              f"{RESET}")
    tail = acct_tail(acct)
    title = f"ACCOUNT · {acct_label(acct)}" + (f" {tail}" if tail else "") + " · TRANSACTIONS"
    box_lines = box(title, MAGENTA, body, W)
    return (top_bar(W, data, None, _ui["page"], connect=True) + [""]
            + box_lines + ["", legend])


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
    cash = [d for d in data if is_cash(d[0])]
    credit = [d for d in data if is_credit(d[0])]
    # selection spans CASH then CREDIT; hidden kinds (loans, investments)
    # are not navigable at all
    _ui["sel"] = min(_ui["sel"], max(len(cash) + len(credit) - 1, 0))
    if _ui["view"] == "linking":
        return linking_view(W, data)  # the flow wins over any page
    if _ui["page"] == "taxes":
        return taxes_view(W, cash, data)
    if _ui["view"] == "detail" and (cash or credit):
        return detail_view(W, H, cash + credit)
    return list_view(W, H, cash, credit)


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


def handle_key(ch, fd, select):
    """Process one keypress; arrow keys arrive as ESC [ A/B/C/D.

    Uses os.read(fd, 1) exclusively: sys.stdin is buffered, and mixing
    buffered reads with select() on the fd swallows arrow-key sequences.
    """
    if ch == "\x1b":
        # maybe an escape sequence: grab up to 2 more bytes if they arrive fast
        seq = ch
        for _ in range(2):
            r, _, _ = select.select([fd], [], [], 0.03)
            if not r:
                break
            try:
                seq += os.read(fd, 1).decode("utf-8", "replace")
            except Exception:
                break
        if seq in ("\x1b[A", "\x1bOA"):      # up
            if _ui["view"] == "list":
                if _ui["sel"] == -1:
                    pass  # already on the top-bar option
                elif _ui["sel"] == 0:
                    _ui["sel"] = -1  # move up into the top bar
                else:
                    _ui["sel"] = max(_ui["sel"] - 1, 0)
            elif _ui["view"] == "detail":
                if _ui["sel"] == -1:
                    pass  # already on the top-bar option
                elif _ui["offset"] == 0:
                    # scrolled to the top: one more up reaches the top bar
                    _ui["dsel"] = _ui["sel"]
                    _ui["sel"] = -1
                else:
                    _ui["offset"] = max(_ui["offset"] - 1, 0)
        elif seq in ("\x1b[B", "\x1bOB"):    # down
            if _ui["view"] == "list":
                if _ui["sel"] == -1:
                    _ui["sel"] = 0  # back down into the list
                else:
                    with _state_lock:
                        data = _state["data"] or []
                        n = sum(1 for d in data
                                if is_cash(d[0]) or is_credit(d[0]))
                    _ui["sel"] = min(_ui["sel"] + 1, max(n - 1, 0))
            elif _ui["view"] == "detail":
                if _ui["sel"] == -1:
                    _ui["sel"] = _ui.get("dsel", 0)  # back to the account
                else:
                    _ui["offset"] += 1
        elif seq == "\x1b[C":                # right: next page
            if _ui["view"] == "list":
                if _ui["sel"] == -1:
                    _ui["sel"] = 0  # leave the top bar; stay on this page
                else:
                    cycle_page(1)
        elif seq == "\x1b[D":                # left: back / cancel link / page
            if _ui["view"] == "detail":
                _ui["view"] = "list"
            elif _ui["view"] == "linking":
                end_linking()
            elif _ui["sel"] == -1:
                _ui["sel"] = 0  # leave the top bar
            else:
                cycle_page(-1)
        elif seq == "\x1b":                  # bare esc: back / cancel link
            if _ui["view"] == "detail":
                _ui["view"] = "list"
            elif _ui["view"] == "linking":
                end_linking()
            elif _ui["sel"] == -1:
                _ui["sel"] = 0  # leave the top bar
    elif ch in ("\r", "\n"):                 # enter: open / activate
        if _ui["sel"] == -1 and _ui["view"] in ("list", "detail"):
            start_linking()  # top-bar option: connect an account
        elif _ui["view"] == "list" and _ui["page"] == "finance":
            _ui["view"] = "detail"
            _ui["offset"] = 0
    elif ch in ("a", "A"):                   # a: connect an account (Link)
        if _ui["view"] == "list":
            start_linking()


def restore_terminal(old_attr, fd):
    """Always put the terminal back, however we exit."""
    try:
        if old_attr is not None:
            import termios
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attr)
    except Exception:
        pass
    try:
        sys.stdout.write("\x1b[2J\x1b[H" + SHOW_CURSOR + "\n")
        sys.stdout.flush()
    except Exception:
        pass


# files whose mtime triggers an auto-reload
_WATCHED = [os.path.abspath(__file__),
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "mercury.py")]


def source_mtimes():
    result = {}
    for path in _WATCHED:
        try:
            result[path] = os.path.getmtime(path)
        except OSError:
            pass
    return result


def main():
    import signal
    import termios
    import tty

    fd = sys.stdin.fileno()
    is_tty = sys.stdin.isatty()
    old_attr = termios.tcgetattr(fd) if is_tty else None
    start_mtimes = source_mtimes()

    stop = False

    def on_signal(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGHUP, on_signal)

    # background data fetching; UI stays responsive no matter what the API does
    fetch_stop = threading.Event()
    threading.Thread(target=fetch_loop, args=(fetch_stop,), daemon=True).start()

    sys.stdout.write(HIDE_CURSOR + HOME + "\x1b[2J")
    sys.stdout.flush()
    if is_tty:
        tty.setraw(fd)  # raw mode ONCE, restored in finally

    import select
    try:
        while not stop:
            check_link()
            try:
                render()
            except Exception as e:
                # never die silently: show the error on screen instead
                try:
                    sys.stdout.write("\x1b[2J\x1b[H" +
                                     f"{RED}dashboard error: {e}{RESET}\n" +
                                     f"{DIM}press any key or ctrl-c to quit{RESET}")
                    sys.stdout.flush()
                except Exception:
                    pass
                break

            # auto-reload: if the source files changed on disk, re-exec self
            if source_mtimes() != start_mtimes:
                fetch_stop.set()
                restore_terminal(old_attr, fd)
                try:
                    sys.stdout.write(f"{GREEN}source changed — reloading…{RESET}\n")
                    sys.stdout.flush()
                except Exception:
                    pass
                time.sleep(0.4)
                os.execv(sys.executable, [sys.executable] + sys.argv)

            # wait up to 10s for a keypress (keys are still answered instantly);
            # the redraw cadence matches the refresh cadence. Until the first
            # data arrives, poll fast so LOADING doesn't linger for 10s.
            with _state_lock:
                loaded = _state["data"] is not None
            timeout = 10.0 if loaded else 0.5
            if _ui["view"] == "linking":
                timeout = 0.5   # keep Link status/completion updates snappy
            r, _, _ = select.select([sys.stdin], [], [], timeout)
            if not r:
                continue
            try:
                ch = os.read(fd, 1).decode("utf-8", "replace")
            except Exception:
                ch = ""
            if not ch:  # stdin closed
                break
            if ch in ("q", "Q", "\x03", "\x04"):
                break
            handle_key(ch, fd, select)
    finally:
        fetch_stop.set()
        restore_terminal(old_attr, fd)


if __name__ == "__main__":
    main()