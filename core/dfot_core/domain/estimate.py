"""How long a decision should take, and whether the person deciding is faster or slower than the newsroom's own history.

Time to decision for a case, in minutes:      T = L x S  +  ( a + b x log2(n + 1) )
    L x S              queueing: L cases ahead of it, each taking the typical service time S (Little, 1961: W = L / throughput, here L x S)
    a + b log2(n + 1)  Hick-Hyman law (Hick 1952, Hyman 1953): choice time grows with the log of the number of open alternatives n
S is the median of the newsroom's past times-to-decision. a and b are conventional starting values (not fitted to this newsroom) and are shown as such.

Delay against history:   delay = waited - typical (minutes)
Tag:  +1 faster than history (waited <= 75% of typical)   0 about the same (within 25%)   -1 slower (waited >= 125% of typical)"""
from __future__ import annotations

import math
import statistics

A_MIN, B_MIN = 2.0, 1.6
DEFAULT_SERVICE = 30.0
TOLERANCE = 0.25
TAG_LABEL = {1: "Faster than history", 0: "On par with history", -1: "Slower than history"}


def hick_hyman(open_checks: int, a: float = A_MIN, b: float = B_MIN) -> float:
    return a + b * math.log2(max(open_checks, 0) + 1)


def typical(minutes: list) -> float | None:
    data = [m for m in minutes if m is not None and m >= 0]
    return statistics.median(data) if data else None


def estimate(open_checks: int, ahead: int, service: float | None) -> dict:
    s = service if service else DEFAULT_SERVICE
    q, d = max(ahead, 0) * s, hick_hyman(open_checks)
    return {"minutes": round(q + d), "queue": round(q), "decision": round(d, 1), "service": round(s), "ahead": max(ahead, 0), "open_checks": open_checks,
            "fitted": bool(service), "formula": "T = L x S + a + b log2(n + 1)"}


def delay_tag(waited: float, typ: float | None) -> dict:
    if not typ:
        return {"tag": 0, "label": "No history yet", "delay": 0, "typical": None, "waited": round(waited)}
    ratio = waited / typ
    tag = 1 if ratio <= 1 - TOLERANCE else -1 if ratio >= 1 + TOLERANCE else 0
    return {"tag": tag, "label": TAG_LABEL[tag], "delay": round(waited - typ), "typical": round(typ), "waited": round(waited)}


def human(minutes: float) -> str:
    m = int(round(abs(minutes)))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"
