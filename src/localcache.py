"""Last successful fetch persisted on disk so cold starts are instant.

The dashboard renders the last known data immediately and lets the
background fetch replace it when the providers answer, so startup never
waits on the network. The cache holds financial data: it lives at the
repo root next to the secrets, is written with owner-only permissions,
and is gitignored.
"""

import json
import os

from src.paths import app_root

CACHE_FILE = app_root() / ".alder_cache.json"


def save(data, fetched_at):
    """Persist one successful fetch cycle; never raises."""
    try:
        payload = {"fetched_at": fetched_at,
                   "accounts": [[acct, txns] for acct, txns in data]}
        CACHE_FILE.write_text(json.dumps(payload))
        os.chmod(CACHE_FILE, 0o600)
    except Exception:
        pass  # a failed cache write must never take down a good fetch


def load():
    """The last saved (data, fetched_at), or None when missing/unusable."""
    try:
        payload = json.loads(CACHE_FILE.read_text())
        data = [(acct, txns) for acct, txns in payload["accounts"]]
        return data, payload["fetched_at"]
    except Exception:
        return None