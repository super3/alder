#!/usr/bin/env python3
"""Tests for terminal.py: ANSI primitives and box drawing."""

import os
import unittest
from unittest import mock

from alder import terminal
from alder.terminal import BG, CYAN, RESET, box, fit, highlight, screen_size, strip


class TestStripAndFit(unittest.TestCase):
    def test_strip_removes_ansi(self):
        self.assertEqual(strip("\x1b[38;5;44mhi\x1b[0m"), "hi")

    def test_fit_no_truncation(self):
        s = "\x1b[31mabc\x1b[0m"
        self.assertEqual(fit(s, 10), s)

    def test_fit_truncates_visible_chars(self):
        s = "\x1b[31mabcdef\x1b[0m"
        out = fit(s, 3)
        self.assertEqual(strip(out), "abc")

    def test_fit_keeps_ansi_valid(self):
        out = fit("\x1b[31mabcdef\x1b[0m", 3)
        self.assertTrue(out.endswith(RESET))


class TestBox(unittest.TestCase):
    def test_all_rows_equal_width(self):
        lines = box("TITLE", CYAN, ["a", "bb", ""], 40)
        widths = {len(strip(l)) for l in lines}
        self.assertEqual(widths, {40})

    def test_title_embedded_in_border(self):
        lines = box("MY BOX", CYAN, ["x"], 30)
        self.assertIn("MY BOX", strip(lines[0]))
        self.assertTrue(strip(lines[0]).startswith("┌─"))

    def test_colored_title_keeps_alignment(self):
        # regression: ANSI in the title (with RESET) must not shorten the border
        title = "CASH (\x1b[38;5;71m$1,234.56\x1b[0m)"
        lines = box(title, CYAN, ["x"], 50)
        widths = {len(strip(l)) for l in lines}
        self.assertEqual(widths, {50})

    def test_long_content_truncated_not_wrapped(self):
        lines = box("T", CYAN, ["x" * 100], 20)
        for l in lines:
            self.assertLessEqual(len(strip(l)), 20)


class TestHighlight(unittest.TestCase):
    def test_highlight_adds_bg_and_keeps_colors(self):
        line = f"\x1b[38;5;170mname{RESET}"
        out = highlight(line, 20)
        self.assertIn(BG, out)
        self.assertIn("\x1b[38;5;170m", out)  # original color preserved
        self.assertEqual(len(strip(out)), 20)


class TestSpread(unittest.TestCase):
    def test_pushes_sides_apart(self):
        out = terminal.spread("left", "right", 20)
        self.assertEqual(len(strip(out)), 20)
        self.assertTrue(strip(out).startswith("left"))
        self.assertTrue(strip(out).endswith("right"))

    def test_measures_visible_width_with_ansi(self):
        colored = f"\x1b[31mabc{RESET}"
        out = terminal.spread(colored, "x", 10)
        self.assertEqual(len(strip(out)), 10)


class TestScreenSize(unittest.TestCase):
    def test_normal(self):
        with mock.patch.object(os, "get_terminal_size",
                               return_value=os.terminal_size((100, 30))):
            self.assertEqual(screen_size(), (100, 30))

    def test_clamps_minimums(self):
        with mock.patch.object(os, "get_terminal_size",
                               return_value=os.terminal_size((5, 2))):
            self.assertEqual(screen_size(), (20, 5))

    def test_oserror_falls_back_to_80x24(self):
        with mock.patch.object(os, "get_terminal_size",
                               side_effect=OSError):
            self.assertEqual(screen_size(), (80, 24))


if __name__ == "__main__":
    unittest.main()
