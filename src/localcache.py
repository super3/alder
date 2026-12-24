"""Last successful fetch persisted on disk so cold starts are instant.

The dashboard renders the last known data immediately and lets the
background fetch replace it when the providers answer, so startup never
waits on the network. The cache holds financial data: it lives at the
repo root next to the secrets, is written with owner-only permissions,
and is gitignored.
"""

import sys

from src.jsonfile import read_json, write_private_json
from src.paths import app_root

CACHE_FILE = app_root() / ".alder_cache.json"


def save(data, fetched_at):
    """Persist one successful fetch cycle; never raises."""
    try:
        write_private_json(CACHE_FILE,
                           {"fetched_at": fetched_at,
                            "accounts": [[acct, txns] for acct, txns in data]})
    except Exception as e:
        # a failed cache write must never take down a good fetch, but a
        # silently broken cache would cost every future cold start
        print(f"warning: local cache not saved: {e}", file=sys.stderr)


def load():
    """The last saved (data, fetched_at), or None when missing/unusable."""
    payload = read_json(CACHE_FILE, dict)
    try:
        return ([(acct, txns) for acct, txns in payload["accounts"]],
                payload["fetched_at"])
    except (KeyError, TypeError, ValueError):
        return None