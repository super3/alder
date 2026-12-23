"""Keypress handling: escape sequences, enter, and single-key shortcuts."""

import os

from src.accounts import is_cash, is_credit
from src.linking import end_linking, start_linking
from src import properties
from src.state import _state, _state_lock, _ui, cycle_page


def _navigable():
    """Selectable rows on the finance list: accounts, then properties."""
    with _state_lock:
        data = _state["data"] or []
    n = sum(1 for d in data if is_cash(d[0]) or is_credit(d[0]))
    return n + len(properties.load())


def handle_key(ch, fd, select):
    """Process one keypress; arrow keys arrive as ESC [ A/B/C/D.

    Uses os.read(fd, 1) exclusively: sys.stdin is buffered, and mixing
    buffered reads with select() on the fd swallows arrow-key sequences.
    """
    if ch == "\x1b":
        _dispatch_escape(_escape_sequence(ch, fd, select))
    elif ch in ("\r", "\n"):                 # enter: open / activate
        _activate()
    elif ch in ("a", "A"):                   # a: connect an account (Link)
        if _ui["view"] == "list":
            start_linking()


def _escape_sequence(ch, fd, select):
    """Grab up to 2 more bytes of an escape sequence if they arrive fast."""
    seq = ch
    for _ in range(2):
        r, _, _ = select.select([fd], [], [], 0.03)
        if not r:
            break
        try:
            seq += os.read(fd, 1).decode("utf-8", "replace")
        except Exception:
            break
    return seq


def _dispatch_escape(seq):
    if seq in ("\x1b[A", "\x1bOA"):      # up
        _move_up()
    elif seq in ("\x1b[B", "\x1bOB"):    # down
        _move_down()
    elif seq == "\x1b[C":                # right: next page
        _page_right()
    elif seq in ("\x1b[D", "\x1b"):      # left / bare esc: back or cancel
        _back()


def _activate():
    if _ui["page"] == "connect" and _ui["view"] == "list":
        start_linking()  # Connect tab: ⏎ kicks off Plaid Link
    elif _ui["view"] == "list" and _ui["page"] == "finance":
        with _state_lock:
            data = _state["data"] or []
        accounts = sum(1 for d in data
                       if is_cash(d[0]) or is_credit(d[0]))
        if _ui["sel"] < accounts + len(properties.load()):
            # accounts and real-estate rows both open a detail view
            _ui["view"] = "detail"
            _ui["offset"] = 0


def _move_up():
    if _ui["view"] == "list":
        # the list view scrolls to keep the selection on screen
        _ui["sel"] = max(_ui["sel"] - 1, 0)
    elif _ui["view"] == "detail":
        _ui["offset"] = max(_ui["offset"] - 1, 0)


def _move_down():
    if _ui["view"] == "list":
        n = _navigable()
        if _ui["sel"] < n - 1:
            _ui["sel"] += 1
        else:
            # bottom of the list: request a page scroll. The view consumes
            # the request and clamps it to the content.
            _ui["scroll"] = 1
    elif _ui["view"] == "detail":
        _ui["offset"] += 1


def _page_right():
    if _ui["view"] != "list":
        return  # right does nothing inside detail or linking views
    cycle_page(1)


def _back():
    """Left arrow or bare esc: back out of detail, cancel linking, page back."""
    if _ui["view"] == "detail":
        _ui["view"] = "list"
    elif _ui["view"] == "linking":
        end_linking()
    else:
        cycle_page(-1)
