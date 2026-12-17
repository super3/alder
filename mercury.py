"""Mercury API client with simple TTL cache.

Reads MERCURY_API_TOKEN from .env (or the environment).
"""

import json
import os
import time
import urllib.request
from pathlib import Path

API = "https://api.mercury.com/api/v1"
CACHE_TTL = 3600  # seconds between API refreshes (1 hour); UI redraws every 10s


def load_token():
    token = os.environ.get("MERCURY_API_TOKEN")
    if token:
        return token
    env_file = Path(__file__).parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line.startswith("MERCURY_API_TOKEN="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("MERCURY_API_TOKEN not found in environment or .env")


def _get(path, params=""):
    token = load_token()
    url = f"{API}/{path}"
    if params:
        url += "?" + params
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.load(resp)


_cache = {}  # key -> (timestamp, value)


def cached(key, fetch):
    now = time.time()
    if key in _cache and now - _cache[key][0] < CACHE_TTL:
        return _cache[key][1]
    value = fetch()
    _cache[key] = (now, value)
    return value


def accounts():
    """All accounts, cached for CACHE_TTL seconds."""
    return cached("accounts", lambda: _get("accounts")["accounts"])


def transactions(account_id, limit=10):
    return cached(
        f"tx:{account_id}:{limit}",
        lambda: _get("transactions", f"accountId={account_id}&limit={limit}")["transactions"],
    )