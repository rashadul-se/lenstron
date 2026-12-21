from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections import deque

_MISS = object()


class TTLCache:
    """Small thread-safe cache with expiry and a size cap (least recently used goes first)."""
    def __init__(self, max_items: int = 2048, ttl: float = 30.0, clock=time.monotonic):
        self._d, self._max, self._ttl, self._clock = OrderedDict(), max_items, ttl, clock
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            item = self._d.get(key)
            if item is None:
                return default
            if item[0] < self._clock():
                del self._d[key]
                return default
            self._d.move_to_end(key)
            return item[1]

    def set(self, key, value, ttl: float | None = None):
        with self._lock:
            self._d[key] = (self._clock() + (self._ttl if ttl is None else ttl), value)
            self._d.move_to_end(key)
            while len(self._d) > self._max:
                self._d.popitem(last=False)

    def get_or_set(self, key, make, ttl: float | None = None):
        value = self.get(key, _MISS)
        if value is _MISS:
            value = make()
            self.set(key, value, ttl)
        return value

    def clear(self):
        with self._lock:
            self._d.clear()

    def __len__(self):
        return len(self._d)


class RateLimiter:
    """Sliding-window limiter: at most `limit` events per `window` seconds for each key (for example an IP address)."""
    def __init__(self, limit: int, window: float = 60.0, max_keys: int = 50_000, clock=time.monotonic):
        self._limit, self._window, self._max, self._clock = limit, window, max_keys, clock
        self._hits: dict = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - self._window:
                q.popleft()
            if len(q) >= self._limit:
                return False
            q.append(now)
            if len(self._hits) > self._max:
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - self._window][: self._max // 2]:
                    del self._hits[k]
            return True
