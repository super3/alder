#!/usr/bin/env python3
"""Tests for app.py: main loop, terminal restore, hot reload."""

import contextlib
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from src import app
import dashboard
from src import localcache
from src import mercury
from src import state
from src import terminal
from src.tests.support import reset_ui, sample_data, set_state


class TestRestoreTerminal(unittest.TestCase):
    def test_no_old_attr_skips_termios(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            app.restore_terminal(None, 0)
        self.assertIn("\x1b[2J", buf.getvalue())
        self.assertIn(terminal.SHOW_CURSOR, buf.getvalue())

    def test_with_old_attr_restores_termios(self):
        with mock.patch("termios.tcsetattr") as m, \
             contextlib.redirect_stdout(io.StringIO()):
            app.restore_terminal([], 0)
        m.assert_called_once()

    def test_termios_failure_is_swallowed(self):
        with mock.patch("termios.tcsetattr", side_effect=OSError("no tty")), \
             contextlib.redirect_stdout(io.StringIO()):
            app.restore_terminal([], 0)  # must not raise

    def test_stdout_failure_is_swallowed(self):
        with mock.patch.object(sys.stdout, "write",
                               side_effect=OSError("dead tty")), \
             mock.patch.object(sys.stdout, "flush",
                               side_effect=OSError("dead tty")):
            app.restore_terminal(None, 0)  # must not raise


class TestSourceMtimes(unittest.TestCase):
    def test_returns_mtime_for_each_watched_file(self):
        result = app.source_mtimes()
        self.assertEqual(set(result), set(app.watched_sources()))
        self.assertTrue(app.watched_sources())  # the app's own modules

    def test_missing_files_are_skipped(self):
        with mock.patch("os.path.getmtime", side_effect=OSError):
            self.assertEqual(app.source_mtimes(), {})


class TestMainLoop(unittest.TestCase):
    """Exercise main() with everything terminal-related mocked out."""

    def setUp(self):
        reset_ui()
        set_state(data=sample_data(), fetched_at=time.time())

    def tearDown(self):
        set_state(data=None, error=None, fetched_at=None)

    def run_main(self, keys_, is_tty=False, render=None,
                 source_mtimes=None, execv=None, stdout=None,
                 select_results=None, read_error=False, signal_hook=None):
        reads = iter(keys_)

        def fake_read(fd, n):
            if read_error:
                raise OSError("stdin gone")
            return next(reads)

        results = list(select_results or [])

        def fake_select(*a, **kw):
            if results:
                return results.pop(0)
            return [1], [], []

        mocks = {}
        with contextlib.ExitStack() as st:
            # never read (or write) the developer's real cache file
            tmp = st.enter_context(tempfile.TemporaryDirectory())
            st.enter_context(mock.patch.object(
                localcache, "CACHE_FILE", Path(tmp) / ".alder_cache.json"))
            st.enter_context(mock.patch.object(
                sys.stdin, "isatty", return_value=is_tty))
            st.enter_context(mock.patch.object(
                sys.stdin, "fileno", return_value=0))
            st.enter_context(mock.patch(
                "signal.signal",
                **({"side_effect": signal_hook} if signal_hook else {})))
            st.enter_context(mock.patch.object(app, "fetch_loop"))
            mocks["restore"] = mock.MagicMock()
            st.enter_context(mock.patch.object(
                app, "restore_terminal", mocks["restore"]))
            mocks["handle_key"] = mock.MagicMock()
            st.enter_context(mock.patch.object(
                app, "handle_key", mocks["handle_key"]))
            st.enter_context(mock.patch.object(
                app, "render",
                **({"side_effect": render} if render else {})))
            st.enter_context(mock.patch.object(
                app, "source_mtimes",
                **({"side_effect": source_mtimes}
                   if source_mtimes else {"return_value": {"a": 1}})))
            st.enter_context(mock.patch("os.read", side_effect=fake_read))
            st.enter_context(mock.patch("select.select", side_effect=fake_select))
            if execv is not None:
                st.enter_context(mock.patch("os.execv", side_effect=execv))
            st.enter_context(mock.patch("time.sleep"))
            out = stdout if stdout is not None else io.StringIO()
            st.enter_context(contextlib.redirect_stdout(out))
            app.main()
            return out, mocks

    def test_cached_data_shows_before_first_fetch(self):
        # instant start: main() seeds state from the local cache before
        # the (mocked) fetch thread could produce anything
        set_state(data=None, fetched_at=None)
        with mock.patch.object(localcache, "load",
                               return_value=(sample_data(), 12345.0)):
            self.run_main([b"q"])
        with state._state_lock:
            self.assertEqual(state._state["data"], sample_data())
            self.assertEqual(state._state["fetched_at"], 12345.0)

    def test_quit_on_q(self):
        out, mocks = self.run_main([b"q"])
        self.assertIn("\x1b[2J", out.getvalue())  # initial screen clear
        mocks["restore"].assert_called_once()  # finally always restores

    def test_ctrl_c_quits(self):
        self.run_main([b"\x03"])

    def test_key_forwarded_to_handle_key(self):
        _, mocks = self.run_main([b"x", b"q"])
        mocks["handle_key"].assert_called_once_with("x", 0, mock.ANY)

    def test_select_timeout_continues_then_quits(self):
        self.run_main([b"q"], select_results=[([], [], []), ([1], [], [])])

    def test_check_link_transitions_when_done(self):
        state._ui["view"] = "linking"
        state._link["done"] = True
        self.run_main([b"q"])
        self.assertEqual(state._ui["view"], "list")

    def test_linking_view_polls_fast(self):
        state._ui["view"] = "linking"
        self.run_main([b"q"])  # covers the fast-timeout branch; quits cleanly

    def test_stdin_closed_breaks(self):
        self.run_main([b""])  # empty read -> ch == "" -> break

    def test_read_error_breaks(self):
        self.run_main([], read_error=True)

    def test_render_error_shown_on_screen(self):
        out, _ = self.run_main([], render=ValueError("boom"))
        self.assertIn("dashboard error: boom", out.getvalue())

    def test_render_error_write_failure_swallowed(self):
        stdout = mock.MagicMock()
        stdout.write.side_effect = [None, OSError("dead tty")]  # clear, error
        self.run_main([], render=ValueError("boom"), stdout=stdout)

    def test_auto_reload_re_execs(self):
        with self.assertRaises(RuntimeError):
            self.run_main([], source_mtimes=[{"a": 1}, {"a": 2}],
                          execv=RuntimeError("exec"))

    def test_auto_reload_write_failure_swallowed(self):
        stdout = mock.MagicMock()
        # write #1: initial clear (ok); write #2: reload message (fails)
        stdout.write.side_effect = [None, OSError("dead tty")]
        with self.assertRaises(RuntimeError):
            self.run_main([], source_mtimes=[{"a": 1}, {"a": 2}],
                          execv=RuntimeError("exec"), stdout=stdout)

    def test_signal_handler_stops_loop(self):
        # handler invoked immediately on registration -> loop never runs
        self.run_main([], signal_hook=lambda sig, h: h(sig, None))

    def test_tty_path_sets_and_restores_raw_mode(self):
        with mock.patch("termios.tcgetattr", return_value=["attrs"]) as tg, \
             mock.patch("tty.setraw") as sr:
            _, mocks = self.run_main([b"q"], is_tty=True)
        tg.assert_called_once_with(0)
        sr.assert_called_once_with(0)
        mocks["restore"].assert_called_once_with(["attrs"], 0)


class TestMainEntry(unittest.TestCase):
    """Cover the `if __name__ == '__main__'` entry point via runpy."""

    def test_module_runs_as_main_and_quits(self):
        import runpy
        reads = iter([b"q"])
        with contextlib.ExitStack() as st:
            # the real fetch thread runs here: keep its cache writes in tmp
            tmp = st.enter_context(tempfile.TemporaryDirectory())
            st.enter_context(mock.patch.object(
                localcache, "CACHE_FILE", Path(tmp) / ".alder_cache.json"))
            st.enter_context(mock.patch.object(
                sys.stdin, "isatty", return_value=False))
            st.enter_context(mock.patch.object(
                sys.stdin, "fileno", return_value=0))
            st.enter_context(mock.patch("signal.signal"))
            st.enter_context(mock.patch(
                "os.read", side_effect=lambda fd, n: next(reads)))
            st.enter_context(mock.patch(
                "select.select", return_value=([1], [], [])))
            st.enter_context(mock.patch.object(
                mercury, "accounts", return_value=[]))
            st.enter_context(mock.patch.object(
                mercury, "transactions", return_value=[]))
            st.enter_context(mock.patch("time.sleep"))
            st.enter_context(mock.patch("os.execv"))
            st.enter_context(contextlib.redirect_stdout(io.StringIO()))
            runpy.run_path(dashboard.__file__, run_name="__main__")


if __name__ == "__main__":
    unittest.main()
