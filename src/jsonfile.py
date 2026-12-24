"""Defensive JSON helpers for the local, owner-only data files.

Every financial cache (access tokens, sync state, renames, account
ordering, properties, the last-fetch cache) is a JSON file at the repo
root that must survive being missing, corrupt, or hand-edited into the
wrong shape. This module is the single place that policy lives.
"""

import json
import os


def read_json(path, expect):
    """Parse `path` as JSON of type `expect` (list or dict).

    A missing, unreadable, corrupt, or wrongly-typed file yields an empty
    list or dict — never raises — so a bad cache file degrades to "no
    data" instead of taking the dashboard down.
    """
    empty = [] if expect is list else {}
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return empty
    return data if isinstance(data, expect) else empty


def write_private_json(path, data):
    """Write `data` as JSON with owner-only (0600) permissions.

    Raises whatever the write raises (disk full, bad path): callers
    decide whether a failed write is fatal. Financial data never sits in
    a file readable by anyone but the owner.
    """
    path.write_text(json.dumps(data))
    os.chmod(path, 0o600)