"""Minimal .env parsing: KEY=VALUE lines, '#' comments, no interpolation."""

from pathlib import Path


def read(path):
    """Parse a .env file into a dict; a missing file reads as {}."""
    path = Path(path)
    if not path.exists():
        return {}
    vals = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            if k:
                vals[k] = v.strip()
    return vals
