"""Plaid API client for credit-card data, with TTL cache.

Config (environment or .env):
    PLAID_CLIENT_ID   from the Plaid Dashboard
    PLAID_SECRET      sandbox / development / production secret
    PLAID_ENV         sandbox | development | production (default: sandbox)
    PLAID_ACCESS_TOKEN optional; otherwise read from .plaid_token
                       (created by plaid_setup.py)

Account and transaction data is normalized into the same shape
mercury.py returns, so the dashboard can render both sources
side by side (checking -> CASH, credit -> CREDIT).
"""

import http.server
import json
import os
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import date, timedelta
from pathlib import Path

ENVS = {
    "sandbox": "https://sandbox.plaid.com",
    "development": "https://development.plaid.com",
    "production": "https://production.plaid.com",
}
CACHE_TTL = 3600          # seconds between API refreshes (1 hour)
TXN_DAYS = 90             # transaction window pulled from Plaid
TXN_PAGE_CAP = 100        # /transactions/get silently caps results at this
TOKEN_FILE = Path(__file__).parent / ".plaid_token"
ENV_FILE = Path(__file__).parent / ".env"

_cache = {}  # key -> (timestamp, value)


def _env_file_values():
    if not ENV_FILE.exists():
        return {}
    vals = {}
    for line in ENV_FILE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            vals[k.strip()] = v.strip()
    return vals


def config():
    """Return (client_id, secret, base_url); raise RuntimeError if unset."""
    file_vals = _env_file_values()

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
        raise RuntimeError("no Plaid access token — run plaid_setup.py first")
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


LINK_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Plaid setup</title></head>
<body style="font-family:sans-serif;padding:40px">
<h2>Connect your account</h2>
<p id="status">Opening Plaid Link&hellip;</p>
<script src="https://cdn.plaid.com/link/v2/stable/link-initialize.js"></script>
<script>
var handler = Plaid.create({
  token: __LINK_TOKEN__,
  onSuccess: function (public_token, metadata) {
    document.getElementById('status').textContent = 'Connecting\u2026';
    fetch('/public-token', {
      method: 'POST',
      body: JSON.stringify({public_token: public_token})
    }).then(function (r) { return r.json(); }).then(function (d) {
      document.getElementById('status').textContent =
        d.ok ? 'Connected! You can close this page.' : ('Error: ' + d.error);
    });
  },
  onExit: function () {
    document.getElementById('status').textContent = 'Link closed.';
  }
});
handler.open();
</script>
</body></html>
"""


def save_token(token):
    """Persist an access token with owner-only permissions."""
    TOKEN_FILE.write_text(token)
    os.chmod(TOKEN_FILE, 0o600)


def reset_cache():
    """Drop cached API data (call after linking a new item)."""
    _cache.clear()


def link_access_token(port=8765, open_browser=True, status=None,
                      cancel=None, timeout=600):
    """Run the Plaid Link handshake; save and return a fresh access token.

    Serves the Link page on 127.0.0.1, opens the browser, and blocks until
    the user finishes — `status(msg)` reports progress, `cancel` (an Event)
    aborts, `timeout` bounds the wait. Raises RuntimeError on failure.
    """
    link_token = _post(
        "/link/token/create",
        {"client_name": "Finance Dashboard",
         "country_codes": ["US"],
         "language": "en",
         "products": ["transactions"],  # balances + transaction history
         "user": {"client_user_id": "fintest-dashboard"}})["link_token"]
    done = threading.Event()
    exchanged = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path != "/":
                self.send_error(404)
                return
            body = LINK_PAGE.replace("__LINK_TOKEN__",
                                     json.dumps(link_token)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            ok, err = False, "unknown endpoint"
            if self.path == "/public-token":
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    pt = json.loads(self.rfile.read(n))["public_token"]
                    token = exchange_public_token(pt)
                    save_token(token)
                    exchanged["token"] = token
                    ok, err = True, None
                except Exception as e:  # noqa: BLE001 — report to browser
                    err = str(e)
            body = json.dumps({"ok": ok, "error": err}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            if ok:
                done.set()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    if status:
        status(f"Link page at {url} — connect your account in the browser")
    try:
        if open_browser:
            webbrowser.open(url)
        deadline = time.time() + timeout
        while not done.wait(0.2):
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            if time.time() > deadline:
                raise RuntimeError("timed out waiting for Plaid Link")
    finally:
        server.shutdown()
        server.server_close()
    return exchanged.get("token", "")


def cached(key, fetch):
    now = time.time()
    if key in _cache and now - _cache[key][0] < CACHE_TTL:
        return _cache[key][1]
    value = fetch()
    _cache[key] = (now, value)
    return value


def accounts():
    """Raw Plaid accounts, cached for CACHE_TTL seconds."""
    return cached("plaid:accounts",
                  lambda: _post("/accounts/get",
                                {"access_token": load_access_token()})["accounts"])


def transactions():
    """Raw Plaid transactions (last TXN_DAYS), cached, fully paginated."""
    end = date.today()
    start = end - timedelta(days=TXN_DAYS)
    return cached(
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
        return cached("plaid:institution", _fetch_institution)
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