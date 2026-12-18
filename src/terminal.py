"""ANSI terminal primitives: colors, sizing, and box drawing.

All rendering goes through these helpers; design.md is the style guide
they implement (256-color palette, square-corner boxes, no decoration).
"""

import os
import re
import sys

# --- colors (256 palette, from design.md) ---
CYAN = "\x1b[38;5;44m"
GREY = "\x1b[38;5;252m"
DIM = "\x1b[38;5;242m"
MAGENTA = "\x1b[38;5;170m"
GREEN = "\x1b[38;5;71m"
YELLOW = "\x1b[38;5;178m"
RED = "\x1b[38;5;196m"
BOLD = "\x1b[1m"
RESET = "\x1b[0m"
# subtle selection: dark grey background instead of full reverse video
BG = "\x1b[48;5;236m"

HIDE_CURSOR = "\x1b[?25l"
SHOW_CURSOR = "\x1b[?25h"
HOME = "\x1b[H"


def screen_size():
    """Current terminal size, queried from the tty directly.

    Never force a width larger than the real terminal: that makes lines
    wrap, which scrolls the screen and mixes old frames into the view.
    """
    try:
        cols, rows = os.get_terminal_size(sys.stdout.fileno())
    except OSError:
        cols, rows = 80, 24
    return max(cols, 20), max(rows, 5)


def strip(s):
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


def fit(s, n):
    """Truncate s to n visible characters, keeping ANSI codes intact."""
    if len(strip(s)) <= n:
        return s
    out = []
    visible = 0
    i = 0
    while i < len(s):
        if s[i] == "\x1b":
            j = s.find("m", i)
            j = len(s) if j == -1 else j
            out.append(s[i:j + 1])
            i = j + 1
        else:
            if visible >= n:
                break
            out.append(s[i])
            visible += 1
            i += 1
    out.append(RESET)
    return "".join(out)


def spread(left, right, width):
    """Pad `left` and `right` to opposite ends of a `width`-column row."""
    gap = width - len(strip(left)) - len(strip(right))
    return left + " " * max(gap, 1) + right


def highlight(line, width):
    """Dark-grey background across the row, keeping the line's own colors."""
    vis = len(strip(line))
    body = BG + line.replace(RESET, RESET + BG)
    return body + " " * max(width - vis, 0) + RESET


def box(title, color, lines, width):
    """Draw a box with title set into the top border."""
    out = []
    inner = width - 4  # content width between side padding
    t = fit(f"─ {title} ", max(width - 4, 1))
    # re-apply the border color after the title: the title may contain its
    # own colors and a trailing RESET, which would otherwise kill the border
    top = (color + "┌" + t + color
           + "─" * max(width - 2 - len(strip(t)), 0) + "┐" + RESET)
    out.append(top)
    for ln in lines:
        ln = fit(ln, inner)
        pad = " " * max(inner - len(strip(ln)), 0)
        out.append(color + "│" + RESET + " " + ln + pad + " " + color + "│" + RESET)
    out.append(color + "└" + "─" * (width - 2) + "┘" + RESET)
    return out
