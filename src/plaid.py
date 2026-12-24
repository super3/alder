"""Plaid API client for credit-card data, with a TTL cache.

Config (environment or .env):
    PLAID_CLIENT_ID   from the Plaid Dashboard
    PLAID_SECRET      sandbox / development / production secret
    PLAID_ENV         sandbox | development | production (default: sandbox)
    PLAID_ACCESS_TOKEN optional (single token); otherwise every token
                       in .plaid_token is used — one per linked item
                       (created by src.plaid_setup)

Account and transaction data is normalized into the same shape
mercury.py returns, so the dashboard can render both sources
side by side (checking -> CASH, credit -> CREDIT).

The browser Link handshake lives in plaid_link.py.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request

from src import plaid_sync
from src.cache import TTLCache
from src.envfile import read as read_env_file
from src.paths import app_root

ENVS = {
    "sandbox": "https://sandbox.plaid.com",
    "development": "https://development.plaid.com",
    "production": "https://production.plaid.com",
}
CACHE_TTL = 3600          # seconds between API refreshes (1 hour)
SYNC_TTL = 300            # min seconds between /transactions/sync passes
TOKEN_FILE = app_root() / ".plaid_token"
ENV_FILE = app_root() / ".env"
NAMES_FILE = app_root() / ".plaid_names.json"

_cache = TTLCache(CACHE_TTL)
_sync_store = plaid_sync.SyncStore()   # persisted cursors + transactions
_sync_lock = threading.Lock()          # guards the store and _synced_at
_synced_at = 0.0                       # when the last sync pass ran


def config():
    """Return (client_id, secret, base_url); raise RuntimeError if unset."""
    file_vals = read_env_file(ENV_FILE)

    def get(name):
        return os.environ.get(name) or file_vals.get(name) or ""

    client_id = get("PLAID_CLIENT_ID")
    secret = get("PLAID_SECRET")
    env = get("PLAID_ENV") or "sandbox"
    if not client_id or not secret:
        raise RuntimeError(
            "PLAID_CLIENT_ID / PLAID_SECRET not set (environment or .env)")
    if env not in ENVS:
        raise RuntimeError(f"PLAID_ENV must be one of {sorted(ENVS)}")
    return client_id, secret, ENVS[env]


def _saved_tokens():
    """Tokens currently in .plaid_token, as a list.

    The file holds the JSON list written by save_token(); a bare token
    string is the legacy single-token format and is accepted as-is.
    """
    if not TOKEN_FILE.exists():
        return []
    raw = TOKEN_FILE.read_text().strip()
    if not raw:
        return []
    if raw.startswith("["):
        try:
            return [t for t in json.loads(raw)
                    if isinstance(t, str) and t.strip()]
        except ValueError:
            return []
    return [raw]


def load_tokens():
    """Every access token to query: env override, else all saved tokens.

    Each Plaid Link connection is its own item with its own access
    token, so several cards can be linked side by side.
    """
    env = os.environ.get("PLAID_ACCESS_TOKEN") or ""
    if env:
        return [env]
    tokens = _saved_tokens()
    if not tokens:
        raise RuntimeError(
            "no Plaid access token — run python3 -m src.plaid_setup first")
    return tokens


def configured():
    """True when Plaid is ready to use (keys + access token present)."""
    try:
        config()
        load_tokens()
        return True
    except RuntimeError:
        return False


def _post(path, payload):
    """POST JSON to the Plaid API; client_id/secret injected automatically."""
    client_id, secret, base = config()
    body = dict(payload, client_id=client_id, secret=secret)
    req = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode())
            msg = (f"Plaid {path}: {detail.get('error_code')}: "
                   f"{detail.get('error_message')}")
            if detail.get("error_code") == "INVALID_API_KEYS":
                msg += (" — check PLAID_ENV: sandbox and production "
                        "keys are not interchangeable")
            raise RuntimeError(msg) from None
        except (ValueError, AttributeError, UnicodeDecodeError):
            raise RuntimeError(f"Plaid {path}: HTTP {e.code}") from None


def exchange_public_token(public_token):
    """Swap a Link public_token for a durable access_token."""
    data = _post("/item/public_token/exchange",
                 {"public_token": public_token})
    return data["access_token"]


def save_token(token):
    """Add an access token to .plaid_token, keeping every linked item.

    Each Link connection is its own item with its own access token, so
    linking another card appends instead of replacing. A legacy file
    holding a bare token is migrated into the JSON list.
    """
    tokens = _saved_tokens()
    if token and token not in tokens:
        tokens.append(token)
    TOKEN_FILE.write_text(json.dumps(tokens))
    os.chmod(TOKEN_FILE, 0o600)


def load_names():
    """Local display-name overrides: account_id -> name.

    Plaid account names come from the institution and can't be changed
    there, so renames live in a local JSON file keyed by account id.
    """
    if not NAMES_FILE.exists():
        return {}
    try:
        data = json.loads(NAMES_FILE.read_text())
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items()
            if isinstance(v, str) and v.strip()}


def reset_cache():
    """Drop cached API data (call after linking a new item).

    The sync store keeps its cursors, so already-linked items resume
    with cheap deltas; the freshly linked item has no cursor yet and is
    pulled in full on the next pass.
    """
    global _synced_at
    _cache.clear()
    with _sync_lock:
        _synced_at = 0.0   # force a sync pass on the next transactions()


def _accounts_for(token):
    """Raw accounts for one linked item, cached for CACHE_TTL seconds."""
    return _cache.get_or_fetch(
        f"plaid:accounts:{token}",
        lambda: _post("/accounts/get", {"access_token": token})["accounts"])


def accounts():
    """Raw Plaid accounts across every linked item."""
    return [a for token in load_tokens() for a in _accounts_for(token)]


def transactions():
    """Raw Plaid transactions across every linked item, newest first.

    Backed by Plaid's /transactions/sync. The first pass for an item
    pulls its full history; later passes fetch only the delta since the
    stored cursor, so a year of transactions costs one small call per
    item per cycle and a restart resumes with deltas instead of a full
    re-pull. The store persists between runs (see plaid_sync).
    """
    global _synced_at
    tokens = load_tokens()
    with _sync_lock:
        now = time.time()
        if now - _synced_at >= SYNC_TTL:
            for token in tokens:
                _sync_pages(token, _sync_store.cursor(token))
            _sync_store.save()
            _synced_at = now
        return _sync_store.all_transactions(tokens)


def _sync_pages(token, cursor):
    """Pull one item's transactions from /transactions/sync, fully paged.

    With no cursor this is the full history (delivered as `added` pages);
    with a cursor it is the delta since that cursor. Each page is folded
    into the store as it arrives and the cursor advances per page, so an
    interrupted pull resumes exactly where it left off.
    """
    while True:
        payload = {"access_token": token}
        if cursor:
            payload["cursor"] = cursor
        resp = _post("/transactions/sync", payload)
        # /transactions/sync returns the changed transactions as top-level
        # added/modified/removed lists — siblings of next_cursor and
        # has_more, NOT nested under a "transactions" object
        _sync_store.apply(token, resp.get("added"), resp.get("modified"),
                          resp.get("removed"))
        cursor = resp.get("next_cursor") or cursor
        _sync_store.set_cursor(token, cursor)
        if not resp.get("has_more"):
            return


def _fetch_institution(token):
    item = _post("/item/get", {"access_token": token}).get("item") or {}
    if not item.get("institution_id"):
        return ""
    data = _post("/institutions/get_by_id",
                 {"institution_id": item["institution_id"],
                  "country_codes": ["US"]})  # country_codes is required
    return (data.get("institution") or {}).get("name") or ""


def institution_name(token):
    """A linked item's institution display name (e.g. 'Chase'); ''."""
    key = f"plaid:institution:{token}"
    try:
        return _cache.get_or_fetch(key, lambda: _fetch_institution(token))
    except RuntimeError:
        # cache the fallback so a failing lookup isn't retried every cycle
        _cache[key] = (time.time(), "")
        return ""


def normalized_accounts():
    """Plaid accounts in the shape the dashboard expects."""
    names = load_names()
    out = []
    for token in load_tokens():
        provider = institution_name(token) or "Plaid"
        for a in _accounts_for(token):
            bal = a.get("balances") or {}
            name = a.get("name") or ""
            # sandbox data is prefixed "Plaid " — strip it for nicer labels
            nick = name[len("Plaid "):] if name.startswith("Plaid ") else name
            rename = names.get(a.get("account_id"))
            if rename:
                nick = rename
            available = bal.get("available")
            current = bal.get("current")
            limit = bal.get("limit")
            if available is None and limit is not None \
                    and current is not None:
                # cards sometimes report no available figure: derive it
                available = limit - current
            out.append({
                "id": a.get("account_id"),
                "provider": provider,
                "name": f"{nick} ••{a.get('mask', '')}",
                "nickname": nick,
                # local renames render verbatim (see accounts.acct_label)
                "display_name": rename or "",
                "kind": a.get("type") or "",      # "credit" -> CREDIT section
                "type": a.get("subtype") or a.get("type") or "",
                "availableBalance": available,
                "currentBalance": current,
                "creditLimit": limit,
            })
    return out


def normalized_transactions(account_id=None):
    """Plaid transactions in the shape the dashboard expects, newest first.

    Note: Plaid signs amounts opposite to Mercury — positive means money
    leaving the account — so we flip the sign here.
    """
    out = []
    for t in transactions():
        if account_id and t.get("account_id") != account_id:
            continue
        cats = t.get("category") or []
        out.append({
            "id": t.get("transaction_id"),
            "postedAt": t.get("date"),       # "YYYY-MM-DD"
            "createdAt": t.get("date"),
            "amount": -(t.get("amount") or 0),
            "note": t.get("name") or t.get("merchant_name") or "",
            "bankDescription": t.get("name") or "",
            "counterpartyName": t.get("merchant_name") or "",
            "status": "pending" if t.get("pending") else "posted",
            "categoryData": {"name": cats[-1] if cats else ""},
            "kind": "plaidTransaction",
        })
    out.sort(key=lambda t: t["postedAt"] or "", reverse=True)
    return out
