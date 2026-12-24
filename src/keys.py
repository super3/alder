"""Keypress handling: escape sequences, enter, and single-key shortcuts."""

import os

from src import selection
from src import state
from src.linking import end_linking, start_linking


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
        if state.ui()["view"] == "list":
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
    ui = state.ui()
    if ui["page"] == "connect" and ui["view"] == "list":
        start_linking()  # Connect tab: ⏎ kicks off Plaid Link
    elif ui["view"] == "list" and ui["page"] == "finance":
        data, _, _ = state.snapshot()
        if ui["sel"] < selection.count(data or []):
            # accounts and real-estate rows both open a detail view
            state.set_view("detail")
            state.set_offset(0)


def _move_up():
    view = state.ui()["view"]
    if view == "list":
        # the list view scrolls to keep the selection on screen
        state.adjust_sel(-1)
    elif view == "detail":
        state.adjust_offset(-1)


def _move_down():
    view = state.ui()["view"]
    if view == "list":
        data, _, _ = state.snapshot()
        n = selection.count(data or [])
        if state.ui()["sel"] < n - 1:
            state.adjust_sel(1)
        else:
            # bottom of the list: request a page scroll. The view consumes
            # the request and clamps it to the content.
            state.set_scroll(1)
    elif view == "detail":
        state.adjust_offset(1)


def _page_right():
    if state.ui()["view"] != "list":
        return  # right does nothing inside detail or linking views
    state.cycle_page(1)


def _back():
    """Left arrow or bare esc: back out of detail, cancel linking, page back."""
    view = state.ui()["view"]
    if view == "detail":
        state.set_view("list")
    elif view == "linking":
        end_linking()
    else:
        state.cycle_page(-1)