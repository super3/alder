"""Shared UI state and the data-freshness readout.

_ui / _link are mutated by the main thread only (views read them, keys
writes them). _state is written by the background fetcher thread under
_state_lock and read by the renderer.
"""

import threading
import time

_ui = {"sel": 0, "view": "list", "offset": 0, "page": "finance",
       "dsel": 0}  # account open in detail view; survives top-bar focus
_PAGES = ["finance", "taxes"]
# in-app Plaid Link progress (written by the worker thread, read by the UI)
_link = {"status": "", "error": None, "done": False,
         "cancelled": False, "cancel": None}

_state = {"data": None, "error": None, "fetched_at": None}
_state_lock = threading.Lock()


def cycle_page(delta):
    """←/→ move between top-level pages (finance monitor <-> taxes)."""
    _ui["page"] = _PAGES[(_PAGES.index(_ui["page"]) + delta) % len(_PAGES)]
    _ui["view"] = "list"
    _ui["offset"] = 0


def freshness():
    """'14m ago' since the last successful fetch; '—' before the first."""
    with _state_lock:
        fetched_at = _state["fetched_at"]
    return (f"{int((time.time() - fetched_at) // 60)}m ago"
            if fetched_at else "—")
