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

from src import envfile
from src import plaid_sync
from src.cache import TTLCache
from src.jsonfile import read_json, write_private_json
from src.paths import app_root

ENVS = {
    "sandbox": "https://sandbox.plaid.com",
    "development": "https://development.plaid.com",
    "production": "https://production.plaid.com",
}
CACHE_TTL = 3600          # seconds between API refreshes (1 hour)
SYNC_TTL = 300            # min seconds between /transactions/sync passes
TOKEN_FILE = app_root() / ".plaid_token"
NAMES_FILE = app_root() / ".plaid_names.json"

_cache = TTLCache(CACHE_TTL)
_sync_store = plaid_sync.SyncStore()   # persisted cursors + transactions
_sync_lock = threading.Lock()          # guards _synced_at and _sync_epoch
_synced_at = 0.0                       # when the last sync pass ran
_sync_epoch = 0                        # bumped by reset_cache; see transactions()
_sync_run_lock = threading.Lock()      # one sync pass at a time


def config():
    """Return (client_id, secret, base_url); raise RuntimeError if unset."""
    client_id = envfile.get("PLAID_CLIENT_ID")
    secret = envfile.get("PLAID_SECRET")
    env = envfile.get("PLAID_ENV") or "sandbox"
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
    try:
        raw = TOKEN_FILE.read_text().strip()
    except OSError:
        return []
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
    write_private_json(TOKEN_FILE, tokens)


def load_names():
    """Local display-name overrides: account_id -> name.

    Plaid account names come from the institution and can't be changed
    there, so renames live in a local JSON file keyed by account id.
    """
    data = read_json(NAMES_FILE, dict)
    return {k: v for k, v in data.items()
            if isinstance(v, str) and v.strip()}


def apply_rename(acct, names):
    """One account dict with its local rename applied, if it has one.

    The single place renames land: views apply them at render time (so
    .plaid_names.json edits show without waiting for a fetch) and the
    setup CLI applies them to what it prints — one implementation, so
    the two can't drift.
    """
    new = names.get(acct.get("id"))
    return dict(acct, display_name=new) if new else acct


def reset_cache():
    """Drop cached API data (call after linking a new item).

    The sync store keeps its cursors, so already-linked items resume
    with cheap deltas; the freshly linked item has no cursor yet and is
    pulled in full on the next pass.
    """
    global _synced_at, _sync_epoch
    _cache.clear()
    with _sync_lock:
        _synced_at = 0.0   # force a sync pass on the next transactions()
        _sync_epoch += 1   # a pass in flight must not stamp _synced_at over it


def create_link_token():
    """Create a short-lived Plaid Link token for the browser handshake."""
    return _post(
        "/link/token/create",
        {"client_name": "Finance Dashboard",
         "country_codes": ["US"],
         "language": "en",
         "products": ["transactions"],  # balances + transaction history
         "user": {"client_user_id": "fintest-dashboard"}})["link_token"]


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

    The network pulls run outside _sync_lock so reset_cache() is never
    blocked by a slow API; _sync_run_lock serializes passes, and the
    epoch check keeps a reset that landed mid-pass from being stamped
    over by the pass finishing.
    """
    global _synced_at
    tokens = load_tokens()
    with _sync_run_lock:
        with _sync_lock:
            due = time.time() - _synced_at >= SYNC_TTL
            epoch = _sync_epoch
        if due:
            for token in tokens:
                _sync_pages(token, _sync_store.cursor(token))
            with _sync_lock:
                if _sync_epoch == epoch:
                    _synced_at = time.time()
    return _sync_store.all_transactions(tokens)


def _sync_pages(token, cursor):
    """Pull one item's transactions from /transactions/sync, fully paged.

    With no cursor this is the full history (delivered as `added` pages);
    with a cursor it is the delta since that cursor. Each page is folded
    into the store and persisted as it arrives, and the cursor advances
    per page, so an interrupted pull resumes exactly where it left off —
    even across a restart.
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
        _sync_store.save()   # durable after every page, not just the last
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
    """A linked item's institution display name (e.g. 'Sample Bank'); ''."""
    key = f"plaid:institution:{token}"
    try:
        return _cache.get_or_fetch(key, lambda: _fetch_institution(token))
    except RuntimeError:
        # cache the fallback so a failing lookup isn't retried every cycle
        _cache[key] = (time.time(), "")
        return ""


def normalized_accounts():
    """Plaid accounts in the shape the dashboard expects.

    Local renames are NOT applied here: views apply them at render time
    (plaid.apply_rename), so a .plaid_names.json edit shows up on the
    next redraw instead of the next fetch.
    """
    out = []
    for token in load_tokens():
        provider = institution_name(token) or "Plaid"
        for a in _accounts_for(token):
            bal = a.get("balances") or {}
            name = a.get("name") or ""
            # sandbox data is prefixed "Plaid " — strip it for nicer labels
            nick = name[len("Plaid "):] if name.startswith("Plaid ") else name
            available = bal.get("available")
            current = bal.get("current")
            limit = bal.get("limit")
            if available is None and limit is not None \
                    and current is not None:
                # cards sometimes report no available figure: derive it
                available = limit - current
            kind = a.get("type") or ""
            subtype = a.get("subtype") or kind
            # Plaid files checking/savings under the broad "depository"
            # type; the card should say which it is
            if kind == "depository":
                kind = subtype
            out.append({
                "id": a.get("account_id"),
                "provider": provider,
                "name": f"{nick} ••{a.get('mask', '')}",
                "nickname": nick,
                # local renames fill this in at render time
                # (see plaid.apply_rename and accounts.acct_label)
                "display_name": "",
                "kind": kind,
                "type": subtype,
                "availableBalance": available,
                "currentBalance": current,
                "creditLimit": limit,
            })
    return out


def normalized_transactions(account_id=None):
    """Plaid transactions in the shape the dashboard expects, newest first.

    transactions() already returns newest first and filtering preserves
    order, so there is no second sort here.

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
    return out
