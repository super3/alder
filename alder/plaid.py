"""Plaid API client for credit-card data, with a TTL cache.

Config (environment or .env):
    PLAID_CLIENT_ID   from the Plaid Dashboard
    PLAID_SECRET      sandbox / development / production secret
    PLAID_ENV         sandbox | development | production (default: sandbox)
    PLAID_ACCESS_TOKEN optional; otherwise read from .plaid_token
                       (created by alder.plaid_setup)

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

from alder.cache import TTLCache
from alder.envfile import read as read_env_file
from alder.paths import app_root

ENVS = {
    "sandbox": "https://sandbox.plaid.com",
    "development": "https://development.plaid.com",
    "production": "https://production.plaid.com",
}
CACHE_TTL = 3600          # seconds between API refreshes (1 hour)
TXN_DAYS = 90             # transaction window pulled from Plaid
TXN_PAGE_CAP = 100        # /transactions/get silently caps results at this
TOKEN_FILE = app_root() / ".plaid_token"
ENV_FILE = app_root() / ".env"

_cache = TTLCache(CACHE_TTL)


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


def load_access_token():
    token = os.environ.get("PLAID_ACCESS_TOKEN") or ""
    if not token and TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text().strip()
    if not token:
        raise RuntimeError(
            "no Plaid access token — run python3 -m alder.plaid_setup first")
    return token


def configured():
    """True when Plaid is ready to use (keys + access token present)."""
    try:
        config()
        load_access_token()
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
    """Persist an access token with owner-only permissions."""
    TOKEN_FILE.write_text(token)
    os.chmod(TOKEN_FILE, 0o600)


def reset_cache():
    """Drop cached API data (call after linking a new item)."""
    _cache.clear()


def accounts():
    """Raw Plaid accounts, cached for CACHE_TTL seconds."""
    return _cache.get_or_fetch(
        "plaid:accounts",
        lambda: _post("/accounts/get",
                      {"access_token": load_access_token()})["accounts"])


def transactions():
    """Raw Plaid transactions (last TXN_DAYS), cached, fully paginated."""
    end = date.today()
    start = end - timedelta(days=TXN_DAYS)
    return _cache.get_or_fetch(
        f"plaid:txns:{start}:{end}",
        lambda: _fetch_all_transactions(start.isoformat(), end.isoformat()))


def _fetch_all_transactions(start, end):
    """Every transaction in [start, end].

    /transactions/get silently returns only the ~100 most recent results
    (count/offset are documented but rejected by the live API), so any
    range that hits the cap is split in half and fetched recursively.
    """
    token = load_access_token()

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


def _fetch_institution():
    item = _post("/item/get",
                 {"access_token": load_access_token()}).get("item") or {}
    if not item.get("institution_id"):
        return ""
    data = _post("/institutions/get_by_id",
                 {"institution_id": item["institution_id"],
                  "country_codes": ["US"]})  # country_codes is required
    return (data.get("institution") or {}).get("name") or ""


def institution_name():
    """Linked institution's display name (e.g. 'Chase'); '' when unknown."""
    try:
        return _cache.get_or_fetch("plaid:institution", _fetch_institution)
    except RuntimeError:
        # cache the fallback so a failing lookup isn't retried every cycle
        _cache["plaid:institution"] = (time.time(), "")
        return ""


def normalized_accounts():
    """Plaid accounts in the shape the dashboard expects."""
    provider = institution_name() or "Plaid"
    out = []
    for a in accounts():
        bal = a.get("balances") or {}
        name = a.get("name") or ""
        # sandbox data is prefixed "Plaid " — strip it for nicer labels
        nick = name[len("Plaid "):] if name.startswith("Plaid ") else name
        available = bal.get("available")
        current = bal.get("current")
        limit = bal.get("limit")
        if available is None and limit is not None and current is not None:
            # cards sometimes report no available figure: derive it
            available = limit - current
        out.append({
            "id": a.get("account_id"),
            "provider": provider,
            "name": f"{nick} ••{a.get('mask', '')}",
            "nickname": nick,
            "kind": a.get("type") or "",          # "credit" -> CREDIT section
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
