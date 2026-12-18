"""A dict cache whose entries expire after a fixed TTL."""

import time


class TTLCache(dict):
    """Maps key -> (timestamp, value); a value older than `ttl` is refetched.

    Subclasses dict so callers can inspect and prime entries directly.
    """

    def __init__(self, ttl):
        super().__init__()
        self.ttl = ttl

    def get_or_fetch(self, key, fetch):
        """Return the cached value for `key`, or call `fetch()` and cache it."""
        now = time.time()
        hit = self.get(key)
        if hit is not None and now - hit[0] < self.ttl:
            return hit[1]
        value = fetch()
        self[key] = (now, value)
        return value
