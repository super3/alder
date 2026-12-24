"""In-app Plaid Link flow: worker thread plus main-loop coordination.

start_linking() runs plaid_link.link_access_token on a daemon thread and
records progress in state.link() (thread-safe); the main loop calls
check_link() each cycle to leave the linking view once the flow settles.
"""

import threading

from src import plaid
from src import plaid_link
from src import state
from src.fetching import fetch_data


def start_linking():
    """Begin Plaid Link in a background thread; the TUI shows progress."""
    cancel = threading.Event()
    state.link().update(status="requesting link token\u2026", error=None,
                        done=False, cancelled=False, cancel=cancel)
    state.set_view("linking")
    state.set_offset(0)
    threading.Thread(target=_link_worker, args=(cancel,),
                     daemon=True).start()


def _link_worker(cancel):
    try:
        plaid_link.link_access_token(status=lambda m: state.link().update(status=m),
                                     cancel=cancel)
        plaid.reset_cache()
        try:
            fetch_data()      # show the new card without waiting an hour
        except Exception:
            pass
        state.link().update(done=True)
    except RuntimeError as e:
        if cancel.is_set():
            state.link().update(cancelled=True)
        else:
            state.link().update(error=str(e))


def check_link():
    """Main-loop hook: leave the linking view when the flow settles."""
    if state.ui()["view"] != "linking":
        return
    s = state.link().snapshot()
    if s["done"] or s["cancelled"]:
        state.set_view("list")
    # errors stay on screen until esc dismisses them


def end_linking():
    """esc/left in the linking view: cancel a running flow, or leave it."""
    s = state.link().snapshot()
    if s["error"] or s["done"] or s["cancelled"]:
        state.set_view("list")
    else:
        s["cancel"].set()