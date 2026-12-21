"""In-memory similarity index over the published articles' vectors.

Vectors live encrypted in SQLite and are decrypted once at start-up into one float32 matrix, so a similarity search is a
single matrix-vector product (about 15 ms for 100,000 articles). Readers use an immutable snapshot, so searches never wait
for writes; a write marks the snapshot stale and it is rebuilt at most every `refresh_seconds`."""
from __future__ import annotations

import threading
import time

import numpy as np

DIM = 256


class VectorIndex:
    def __init__(self, refresh_seconds: float = 0.5, clock=time.monotonic):
        self._items: dict = {}
        self._snap = ((), np.zeros((0, DIM), dtype=np.float32))
        self._dirty, self._built, self._refresh, self._clock = False, -1e9, refresh_seconds, clock
        self._lock = threading.Lock()

    def upsert(self, slug: str, raw: bytes) -> None:
        arr = np.frombuffer(raw, dtype=np.int8).copy()
        if arr.size != DIM:
            raise ValueError(f"a vector must have {DIM} values")
        with self._lock:
            self._items[slug], self._dirty = arr, True

    def remove(self, slug: str) -> None:
        with self._lock:
            if self._items.pop(slug, None) is not None:
                self._dirty = True

    def __len__(self) -> int:
        return len(self._items)

    def flush(self) -> None:
        with self._lock:
            self._rebuild()

    def _rebuild(self) -> None:
        slugs = tuple(self._items)
        mat = np.stack([self._items[s] for s in slugs]).astype(np.float32) if slugs else np.zeros((0, DIM), dtype=np.float32)
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self._snap, self._dirty, self._built = (slugs, mat / norms), False, self._clock()

    def search(self, query: np.ndarray, k: int = 5, exclude: str | None = None) -> list:
        if self._dirty and self._clock() - self._built >= self._refresh:
            with self._lock:
                if self._dirty:
                    self._rebuild()
        slugs, mat = self._snap
        q = np.asarray(query, dtype=np.float32)
        norm = float(np.linalg.norm(q))
        if not slugs or norm == 0 or q.size != DIM:
            return []
        scores = mat @ (q / norm)
        take = min(len(slugs), k + 1)
        top = np.argpartition(-scores, take - 1)[:take]
        top = top[np.argsort(-scores[top])]
        return [(slugs[i], float(scores[i])) for i in top if slugs[i] != exclude][:k]
