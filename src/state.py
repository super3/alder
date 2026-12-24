"""Shared UI state: the data snapshot, UI navigation, and Link progress.

Every cross-thread read and write goes through this module's functions,
so no caller reaches into the storage directly:

* the data snapshot is written by the background fetcher thread and read
  by the renderer, under `_state_lock`;
* `_ui` is owned by the main thread (key handling) plus the layout patch
  build_screen applies;
* `_link` is written by the Plaid Link worker thread and read by the UI,
  guarded by its own lock.
"""

import threading
import time

_state_lock = threading.Lock()
_state = {"data": None, "error": None, "fetched_at": None}

_ui = {"sel": 0, "view": "list", "offset": 0, "list_off": 0,
       "scroll": 0, "page": "finance"}
_PAGES = ["finance", "taxes", "connect"]


class LinkState:
    """Plaid Link progress, safe to read while the worker thread writes."""

    def __init__(self):
        self._lock = threading.Lock()
        self._fields = {"status": "", "error": None, "done": False,
                        "cancelled": False, "cancel": None}

    def update(self, **fields):
        with self._lock:
            self._fields.update(fields)

    def snapshot(self):
        """A copy of the progress fields, consistent as of now."""
        with self._lock:
            return dict(self._fields)


_link = LinkState()


def link():
    """The LinkState object: update() from the worker, snapshot() in the UI."""
    return _link


# --- data snapshot ----------------------------------------------------

def snapshot():
    """(data, error, fetched_at) as the fetcher thread last left them."""
    with _state_lock:
        return _state["data"], _state["error"], _state["fetched_at"]


def commit(data, fetched_at):
    """Record a fully successful fetch: new data, no error, fresh time."""
    with _state_lock:
        _state["data"] = data
        _state["error"] = None
        _state["fetched_at"] = fetched_at


def set_data(data):
    """Replace the data snapshot only (error and timestamp untouched)."""
    with _state_lock:
        _state["data"] = data


def set_error(msg):
    """Flag an error; the last good data and timestamp stay put."""
    with _state_lock:
        _state["error"] = msg


def has_data():
    """True once any data (fresh or cached) has been loaded."""
    with _state_lock:
        return _state["data"] is not None


def freshness():
    """'1m ago' / '14m ago' / '3h ago' / '5d ago' since the last
    successful fetch; '—' before the first. The readout starts at 1m and
    never counts seconds up — a ticking seconds counter is distracting.
    The local cache can be old, so every age bucket gets a readable unit.
    """
    _, _, fetched_at = snapshot()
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


# --- UI navigation state (main thread) --------------------------------

def ui():
    """A copy of the navigation state: sel, view, offset, list_off, …"""
    return dict(_ui)


def cycle_page(delta):
    """←/→ move between top-level pages (Accounts <-> Taxes <-> Connect)."""
    _ui["page"] = _PAGES[(_PAGES.index(_ui["page"]) + delta) % len(_PAGES)]
    _ui["view"] = "list"
    _ui["offset"] = 0
    _ui["list_off"] = 0
    _ui["scroll"] = 0


def set_page(page):
    _ui["page"] = page


def set_view(view):
    _ui["view"] = view


def set_sel(sel):
    _ui["sel"] = max(sel, 0)


def adjust_sel(delta):
    _ui["sel"] = max(_ui["sel"] + delta, 0)


def set_offset(offset):
    _ui["offset"] = max(offset, 0)


def adjust_offset(delta):
    _ui["offset"] = max(_ui["offset"] + delta, 0)


def set_scroll(delta):
    """Queue a page-scroll the next layout consumes (0 clears it)."""
    _ui["scroll"] = delta


def set_list_off(off):
    _ui["list_off"] = max(off, 0)