"""Shared fixtures and helpers for the test suite."""

import json

from src import state


def reset_ui():
    state._ui["sel"] = 0
    state._ui["view"] = "list"
    state._ui["offset"] = 0
    state._ui["list_off"] = 0
    state._ui["scroll"] = 0
    state._ui["page"] = "finance"
    state._link.update(status="", error=None, done=False,
                       cancelled=False, cancel=None)


def set_state(data=None, error=None, fetched_at=None):
    with state._state_lock:
        state._state["data"] = data
        state._state["error"] = error
        state._state["fetched_at"] = fetched_at


SAMPLE_ACCT = {
    "id": "acct-1",
    "nickname": "Checking • 0000",
    "accountNumber": "000000000000",
    "availableBalance": 9752.81,
    "currentBalance": 9752.81,
    "kind": "checking",
    "status": "active",
    "createdAt": "2026-08-06T17:46:01Z",
}

SAMPLE_TXN = {
    "amount": -50.0,
    "postedAt": "2026-12-01T12:00:00Z",
    "status": "sent",
    "bankDescription": "TEST MERCHANT",
}


def sample_data():
    return [(SAMPLE_ACCT, [SAMPLE_TXN])]


def datetime_year():
    from datetime import datetime
    return str(datetime.now().year)


class FakeSelect:
    """Mimics the select module: .select(...) returns (r, _, _)."""

    def __init__(self, readable=False):
        self.readable = readable

    def select(self, *a, **kw):
        return ([1] if self.readable else []), [], []


class FakeResponse:
    """Stands in for the urllib response context manager."""

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class FakeStop:
    """Stands in for threading.Event: lets fetch_loop run exactly once."""

    def __init__(self):
        self.iterations = 0
        self.wait_time = None

    def is_set(self):
        return self.iterations >= 1

    def wait(self, t):
        self.iterations += 1
        self.wait_time = t
