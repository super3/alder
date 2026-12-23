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
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

from src.cache import TTLCache
from src.envfile import read as read_env_file
from src.paths import app_root

ENVS = {
    "sandbox": "https://sandbox.plaid.com",
    "development": "https://development.plaid.com",
    "production": "https://production.plaid.com",
}
CACHE_TTL = 3600          # seconds between API refreshes (1 hour)
TXN_DAYS = 90             # transaction window pulled from Plaid
RECENT_DAYS = 14          # recent slice: pending and new txns live here
TXN_PAGE_CAP = 100        # /transactions/get silently caps results at this
HISTORY_TTL = 86400       # the history slice refreshes once a day
TOKEN_FILE = app_root() / ".plaid_token"
ENV_FILE = app_root() / ".env"
NAMES_FILE = app_root() / ".plaid_names.json"

_cache = TTLCache(CACHE_TTL)
_history_cache = TTLCache(HISTORY_TTL)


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
    """Drop cached API data (call after linking a new item)."""
    _cache.clear()
    _history_cache.clear()


def _accounts_for(token):
    """Raw accounts for one linked item, cached for CACHE_TTL seconds."""
    return _cache.get_or_fetch(
        f"plaid:accounts:{token}",
        lambda: _post("/accounts/get", {"access_token": token})["accounts"])


def accounts():
    """Raw Plaid accounts across every linked item."""
    return [a for token in load_tokens() for a in _accounts_for(token)]


def transactions():
    """Raw Plaid transactions (last TXN_DAYS), cached, fully paginated.

    Fetched as two windows so an hourly refresh stays cheap: the recent
    slice — where pending and brand-new transactions live — refreshes on
    the normal TTL, the older history slice only once a day. The day
    where the windows meet belongs to both; the merge dedupes it.
    """
    end = date.today()
    recent_start = end - timedelta(days=RECENT_DAYS)
    full_start = end - timedelta(days=TXN_DAYS)
    recent = _cache.get_or_fetch(
        f"plaid:txns:recent:{recent_start}:{end}",
        lambda: _fetch_all_transactions(recent_start.isoformat(),
                                        end.isoformat()))
    history = _history_cache.get_or_fetch(
        f"plaid:txns:history:{full_start}:{recent_start}",
        lambda: _fetch_all_transactions(full_start.isoformat(),
                                        recent_start.isoformat()))
    return _merge_transactions(history, recent)


def _merge_transactions(*windows):
    """Combine fetched windows, newest first, deduped by transaction id."""
    seen, out = set(), []
    for txns in windows:
        for t in txns:
            tid = t.get("transaction_id")
            if tid in seen:
                continue
            seen.add(tid)
            out.append(t)
    out.sort(key=lambda t: t.get("date") or "", reverse=True)
    return out


def _fetch_all_transactions(start, end):
    """Every transaction in [start, end] across every linked item."""
    seen, out = set(), []
    for token in load_tokens():
        for t in _fetch_token_transactions(token, start, end):
            tid = t.get("transaction_id")
            if tid in seen:
                continue
            seen.add(tid)
            out.append(t)
    return out


def _fetch_token_transactions(token, start, end):
    """One item's transactions in [start, end], fully paginated.

    /transactions/get silently returns only the ~100 most recent results
    (count/offset are documented but rejected by the live API), so any
    range that hits the cap is split in half and fetched recursively.
    """
    def fetch(lo, hi):
        data = _post("/transactions/get", {
            "access_token": token,
            "start_date": lo,
            "end_date": hi,
        })
        batch = data.get("transactions") or []
        total = data.get("total_transactions")
        # truncate = fewer rows than the API says exist; fall back to the
        # observed 100-row cap when total_transactions is absent
        truncated = (len(batch) < total if total is not None
                     else len(batch) >= TXN_PAGE_CAP)
        lo_d, hi_d = date.fromisoformat(lo), date.fromisoformat(hi)
        if truncated and lo_d < hi_d:
            mid = lo_d + timedelta(days=(hi_d - lo_d).days // 2)
            if lo_d < mid < hi_d:
                return fetch(lo, mid.isoformat()) + fetch(mid.isoformat(), hi)
        return batch

    seen, out = set(), []
    for t in fetch(start, end):
        tid = t.get("transaction_id")
        if tid in seen:
            continue
        seen.add(tid)
        out.append(t)
    return out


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
