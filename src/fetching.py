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
    """One fetch cycle: Mercury (+ optional Plaid) into state.

    A Plaid failure never drops the cards: the last known snapshot stays
    on screen with an error flag, fetched_at and the local cache keep
    pointing at the last fully good fetch, and the raised error lets
    fetch_loop retry in 30s instead of waiting a full hour.
    """
    accts = mercury.accounts()  # all kinds; split into sections below
    data = []
    for a in accts:
        txns = list(mercury.transactions(a["id"], limit=40))
        txns.reverse()  # API returns oldest-first; show newest first
        data.append((a, txns))
    # Plaid (credit cards etc.) — optional; never take down Mercury data
    plaid_error = None
    if plaid.configured():
        try:
            for a in plaid.normalized_accounts():
                data.append((a, plaid.normalized_transactions(a["id"])))
        except Exception as e:
            plaid_error = f"plaid: {e}"
    with _state_lock:
        if plaid_error:
            # keep the last known accounts (the startup cache lands here
            # too) instead of silently dropping every Plaid card; leave
            # fetched_at and the cache on the last fully good fetch so
            # the age readout and restart data stay honest
            prev = _state["data"]
            if prev:
                data = prev
            _state["data"] = data
            _state["error"] = plaid_error
            raise RuntimeError(plaid_error)  # fetch_loop: retry in 30s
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
