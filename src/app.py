"""Main loop: signals, raw terminal mode, redraw cadence, and hot reload."""

import os
import sys
import threading
import time
from pathlib import Path

from src import localcache
from src import state
from src.fetching import fetch_loop
from src.keys import handle_key
from src.linking import check_link
from src.terminal import DIM, GREEN, HIDE_CURSOR, HOME, RED, RESET, SHOW_CURSOR
from src.views import render


def restore_terminal(old_attr, fd):
    """Always put the terminal back, however we exit."""
    try:
        if old_attr is not None:
            import termios
            termios.tcsetattr(fd, termios.TCSADRAIN, old_attr)
    except Exception:
        pass
    try:
        sys.stdout.write("\x1b[2J\x1b[H" + SHOW_CURSOR + "\n")
        sys.stdout.flush()
    except Exception:
        pass


def watched_sources():
    """Every source .py file; any change triggers a reload.

    Watches the whole src/ package plus the dashboard.py entry point.
    """
    pkg = Path(__file__).resolve().parent       # src/
    root = pkg.parent                           # repo root
    paths = list(pkg.glob("*.py")) + [root / "dashboard.py"]
    return sorted(str(p) for p in paths)


def source_mtimes():
    result = {}
    for path in watched_sources():
        try:
            result[path] = os.path.getmtime(path)
        except OSError:
            pass
    return result


def main():
    import signal
    import termios
    import tty

    fd = sys.stdin.fileno()
    is_tty = sys.stdin.isatty()
    old_attr = termios.tcgetattr(fd) if is_tty else None
    start_mtimes = source_mtimes()

    stop = False

    def on_signal(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGHUP, on_signal)

    # instant start: render the last successful fetch right away; the
    # background fetch below replaces it as soon as the providers answer
    cached = localcache.load()
    if cached:
        with state._state_lock:
            state._state["data"], state._state["fetched_at"] = cached

    # background data fetching; UI stays responsive no matter what the API does
    fetch_stop = threading.Event()
    threading.Thread(target=fetch_loop, args=(fetch_stop,), daemon=True).start()

    sys.stdout.write(HIDE_CURSOR + HOME + "\x1b[2J")
    sys.stdout.flush()
    if is_tty:
        tty.setraw(fd)  # raw mode ONCE, restored in finally

    import select
    try:
        while not stop:
            check_link()
            try:
                render()
            except Exception as e:
                # never die silently: show the error on screen instead
                try:
                    sys.stdout.write("\x1b[2J\x1b[H" +
                                     f"{RED}dashboard error: {e}{RESET}\n" +
                                     f"{DIM}press any key or ctrl-c to quit{RESET}")
                    sys.stdout.flush()
                except Exception:
                    pass
                break

            # auto-reload: if the source files changed on disk, re-exec self
            if source_mtimes() != start_mtimes:
                fetch_stop.set()
                restore_terminal(old_attr, fd)
                try:
                    sys.stdout.write(f"{GREEN}source changed — reloading…{RESET}\n")
                    sys.stdout.flush()
                except Exception:
                    pass
                time.sleep(0.4)
                os.execv(sys.executable, [sys.executable] + sys.argv)

            # wait up to 10s for a keypress (keys are still answered instantly);
            # the redraw cadence matches the refresh cadence. Until the first
            # data arrives, poll fast so LOADING doesn't linger for 10s.
            with state._state_lock:
                loaded = state._state["data"] is not None
            timeout = 10.0 if loaded else 0.5
            if state._ui["view"] == "linking":
                timeout = 0.5   # keep Link status/completion updates snappy
            r, _, _ = select.select([sys.stdin], [], [], timeout)
            if not r:
                continue
            try:
                ch = os.read(fd, 1).decode("utf-8", "replace")
            except Exception:
                ch = ""
            if not ch:  # stdin closed
                break
            if ch in ("q", "Q", "\x03", "\x04"):
                break
            handle_key(ch, fd, select)
    finally:
        fetch_stop.set()
        restore_terminal(old_attr, fd)
