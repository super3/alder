"""In-app Plaid Link flow: worker thread plus main-loop coordination.

start_linking() runs plaid_link.link_access_token on a daemon thread and
records progress in state._link; the main loop calls check_link() each
cycle to leave the linking view once the flow settles.
"""

import threading

from src import plaid
from src import plaid_link

from src.fetching import fetch_data
from src.state import _link, _ui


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
        plaid_link.link_access_token(status=lambda m: _link.update(status=m),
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
