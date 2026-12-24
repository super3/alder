"""Minimal .env parsing plus the env-over-file lookup both clients need.

`get()` layers the process environment over the .env file: a real
environment variable always wins, and the file is the fallback for
running from a shell without exports.
"""

import os
from pathlib import Path

from src.paths import app_root

ENV_FILE = app_root() / ".env"


def read(path=None):
    """Parse a .env file into a dict; a missing file reads as {}.

    KEY=VALUE lines, '#' comments, no interpolation or quoting rules.
    """
    path = ENV_FILE if path is None else Path(path)
    try:
        text = path.read_text()
    except OSError:
        return {}
    vals = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            if k:
                vals[k] = v.strip()
    return vals


def get(name, default=""):
    """One setting: the environment variable first, then the .env file."""
    value = os.environ.get(name)
    if value:
        return value
    return read().get(name) or default