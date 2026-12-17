"""Mercury API client with a TTL cache.

Reads MERCURY_API_TOKEN from .env (or the environment).
"""

import json
import os
import urllib.request

from alder.cache import TTLCache
from alder.envfile import read as read_env_file
from alder.paths import app_root

API = "https://api.mercury.com/api/v1"
CACHE_TTL = 3600  # seconds between API refreshes (1 hour); UI redraws every 10s

_cache = TTLCache(CACHE_TTL)


def _env_file():
    return app_root() / ".env"


def load_token():
    token = os.environ.get("MERCURY_API_TOKEN")
    if token:
        return token
    env_file = _env_file()
    if env_file.exists():
        token = read_env_file(env_file).get("MERCURY_API_TOKEN", "")
        if token:
            return token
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


def accounts():
    """All accounts, cached for CACHE_TTL seconds."""
    return _cache.get_or_fetch("accounts",
                               lambda: _get("accounts")["accounts"])


def transactions(account_id, limit=10):
    return _cache.get_or_fetch(
        f"tx:{account_id}:{limit}",
        lambda: _get("transactions",
                     f"accountId={account_id}&limit={limit}")["transactions"])
