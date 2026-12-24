"""Persistent state for Plaid's incremental /transactions/sync feed.

/transactions/sync is cursor-based: the first call for an item returns
its full history in `added`, and every call after that returns only what
changed since the cursor you pass back. To keep deep history cheap — a
year of transactions costs one small delta call per item per cycle, not
a recursive re-pull — the raw transactions and each item's cursor are
persisted here, so a restart resumes with deltas instead of a full
re-fetch.

This module is pure state: it never calls the API. src.plaid drives the
sync and folds each page in with `apply()`. Like the other financial
caches it lives at the repo root next to the secrets, is written with
owner-only permissions, and is gitignored.
"""

import sys

from src.jsonfile import read_json, write_private_json
from src.paths import app_root

SYNC_FILE = app_root() / ".plaid_sync.json"


class SyncStore:
    """Per-item sync state: a cursor plus the transactions synced so far.

    `data` maps access_token -> {"cursor": str | None,
    "txns": {transaction_id: raw_txn}}. Transactions are keyed by id so
    added/modified pages overwrite in place and removed pages drop out,
    keeping the store idempotent no matter how many deltas arrive.
    """

    def __init__(self, path=SYNC_FILE):
        self.path = path
        self.data = {}
        self._loaded = False

    def load(self):
        """Read the persisted state once; missing or corrupt starts empty."""
        if self._loaded:
            return
        self._loaded = True
        self.data = read_json(self.path, dict)

    def save(self):
        """Persist the state; a failed write is non-fatal but never silent.

        Losing the sync state means the next run re-pulls full history
        instead of cheap deltas, so a disk that fills up deserves a
        visible warning rather than a quiet pass.
        """
        try:
            write_private_json(self.path, self.data)
        except OSError as e:
            print(f"warning: sync state not saved: {e}", file=sys.stderr)

    def entry(self, token):
        """The item's mutable state dict, created on first sight."""
        self.load()
        return self.data.setdefault(token, {"cursor": None, "txns": {}})

    def cursor(self, token):
        """The stored cursor for an item, or None when never synced."""
        self.load()
        ent = self.data.get(token)
        return ent.get("cursor") if ent else None

    def set_cursor(self, token, cursor):
        self.entry(token)["cursor"] = cursor

    def apply(self, token, added, modified, removed):
        """Fold one sync page's changes into the stored transactions."""
        txns = self.entry(token)["txns"]
        for t in list(added or []) + list(modified or []):
            tid = t.get("transaction_id")
            if tid:
                txns[tid] = t
        for r in removed or []:
            tid = r.get("transaction_id")
            if tid:
                txns.pop(tid, None)

    def all_transactions(self, tokens):
        """Every stored transaction for the given items, newest first.

        An item can appear under more than one token in theory; the id
        key keeps each transaction once across the whole set.
        """
        self.load()
        seen, out = set(), []
        for token in tokens:
            ent = self.data.get(token)
            if not ent:
                continue
            for t in ent.get("txns", {}).values():
                tid = t.get("transaction_id")
                if tid in seen:
                    continue
                seen.add(tid)
                out.append(t)
        out.sort(key=lambda t: t.get("date") or "", reverse=True)
        return out