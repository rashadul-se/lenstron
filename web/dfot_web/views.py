"""Counts how often each story is opened, as anonymous totals only: a story and a number. No cookie, no address, no user agent is read or kept.
Counts wait in memory and are sent to the core service about once a minute, so reading a story never waits for a database."""
from __future__ import annotations

import threading
import time


class ViewCounter:
    def __init__(self, post, every: float = 60.0, most: int = 200):
        self._post, self._every, self._most = post, every, most
        self._counts: dict = {}
        self._lock, self._last = threading.Lock(), time.monotonic()

    def hit(self, slug: str) -> None:
        with self._lock:
            self._counts[slug] = self._counts.get(slug, 0) + 1
            due = time.monotonic() - self._last >= self._every or len(self._counts) >= self._most
        if due:
            self.flush()

    def flush(self) -> int:
        with self._lock:
            counts, self._counts, self._last = self._counts, {}, time.monotonic()
        if not counts:
            return 0
        try:
            self._post(counts)
        except Exception:                                    # the core is busy or down: keep the counts for the next try, never break a page
            with self._lock:
                for k, v in counts.items():
                    self._counts[k] = self._counts.get(k, 0) + v
            return 0
        return len(counts)
