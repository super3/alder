"""Shared UI state and the data-freshness readout.

_ui / _link are mutated by the main thread only (views read them, keys
writes them). _state is written by the background fetcher thread under
_state_lock and read by the renderer.
"""

import threading
import time

_ui = {"sel": 0, "view": "list", "offset": 0, "list_off": 0,
       "scroll": 0, "page": "finance"}
_PAGES = ["finance", "taxes", "connect"]
# in-app Plaid Link progress (written by the worker thread, read by the UI)
_link = {"status": "", "error": None, "done": False,
         "cancelled": False, "cancel": None}

_state = {"data": None, "error": None, "fetched_at": None}
_state_lock = threading.Lock()


def cycle_page(delta):
    """←/→ move between top-level pages (Accounts <-> Taxes <-> Connect)."""
    _ui["page"] = _PAGES[(_PAGES.index(_ui["page"]) + delta) % len(_PAGES)]
    _ui["view"] = "list"
    _ui["offset"] = 0
    _ui["list_off"] = 0
    _ui["scroll"] = 0


def freshness():
    """'1m ago' / '14m ago' / '3h ago' / '5d ago' since the last
    successful fetch; '—' before the first. The readout starts at 1m and
    never counts seconds up — a ticking seconds counter is distracting.
    The local cache can be old, so every age bucket gets a readable unit.
    """
    with _state_lock:
        fetched_at = _state["fetched_at"]
    if not fetched_at:
        return "—"
    secs = max(int(time.time() - fetched_at), 0)
    if secs < 60:
        return "1m ago"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"
