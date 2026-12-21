"""Turns text into a 256-number vector (hashed unigrams and bigrams, L2-normalised) and packs it into one byte per number
for storage. Hashing is deterministic across processes and needs no model download."""
from __future__ import annotations

import hashlib
import math
from collections import Counter
from functools import lru_cache

import numpy as np

from .text_analysis import STOP, WORD

DIM = 256


@lru_cache(maxsize=200_000)
def _slot(token: str) -> tuple:
    h = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "big")
    return h % DIM, 1.0 if (h >> 63) else -1.0


class Vectorizer:
    def embed(self, text: str) -> np.ndarray:
        toks = [w.lower() for w in WORD.findall(text) if len(w) > 2 and w.lower() not in STOP]
        grams = Counter(toks) + Counter(f"{a}_{b}" for a, b in zip(toks, toks[1:]))
        v = np.zeros(DIM, dtype=np.float32)
        for token, n in grams.items():
            i, sign = _slot(token)
            v[i] += sign * (1.0 + math.log(n))
        norm = float(np.linalg.norm(v))
        return v / norm if norm else v

    def embed_article(self, title: str, summary: str, body: str) -> np.ndarray:
        return self.embed(f"{title} {title} {title} {summary} {body}")      # the headline counts triple

    @staticmethod
    def pack(vec: np.ndarray) -> bytes:
        peak = float(np.abs(vec).max()) or 1.0
        return np.clip(np.round(vec / peak * 127), -127, 127).astype(np.int8).tobytes()

    @staticmethod
    def to_wire(vec: np.ndarray) -> bytes:
        return np.asarray(vec, dtype="<f4").tobytes()
