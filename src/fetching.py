"""Background data fetching: Mercury (+ optional Plaid) into shared state.

API calls run on a worker thread so the keypress loop never blocks;
results land in state._state under state._state_lock.
"""

import time

from src import localcache
from src import mercury
from src import plaid

from src.state import _state, _state_lock


def fetch_data():
    """One fetch cycle: Mercury (+ optional Plaid) into state."""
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
        fetched = _state["fetched_at"]
    # keep the last good fetch for the next instant start (never fatal)
    localcache.save(data, fetched)


def fetch_loop(stop):
    """Run fetch cycles until `stop` is set; retries fast on failure."""
    while not stop.is_set():
        try:
            fetch_data()
            stop.wait(mercury.CACHE_TTL)      # success: wait a full cache TTL
        except Exception as e:
            with _state_lock:
                _state["error"] = str(e)
            stop.wait(30)                     # failure: retry soon, not in an hour
