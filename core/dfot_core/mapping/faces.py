"""Real Faces: the people, places, organisations and other entities in a story with their Shannon scores.

The entities are counted together as one distribution. For each entity, p = its share of all mentions and its Shannon score is -p ln p, the part it
contributes to the story's entity diversity H (shown as a share of H). No pictures and no face recognition: each entity gets a monogram, never a photo."""
from __future__ import annotations

import re
from collections import Counter

from . import entities, shannon

KINDS = ("person", "organisation", "place", "date", "money", "percent", "quantity", "other")
LABEL = {"person": "Person", "organisation": "Organisation", "place": "Place", "date": "Date", "money": "Money", "percent": "Percent", "quantity": "Quantity", "other": "Other"}


def monogram(name: str, kind: str) -> str:
    if kind in ("money", "percent", "quantity"):
        return {"money": "$", "percent": "%", "quantity": "#"}[kind]
    if kind == "date":
        return "D"
    words = [w for w in re.findall(r"[^\W\d_]+", name) if w[0].isupper()] or re.findall(r"[^\W_]+", name)
    return "".join(w[0] for w in words[:2]).upper() or "?"


def build(text: str, kind: str = "") -> dict:
    skip = {m.lower() for m in entities.MONTHS.split("|")} | {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "tk", "usd", "bdt"}
    found = {**{n: v for n, v in entities.find(text).items() if n.lower().strip(".") not in skip}, **entities.find_extra(text)}
    counts = Counter({n: v["count"] for n, v in found.items()})
    contrib = shannon.contributions(counts)
    h = sum(contrib.values()) or 1.0
    rows = [{"name": n, "kind": v["kind"], "label": LABEL.get(v["kind"], "Other"), "mentions": v["count"], "shannon": round(contrib[n], 4), "share": round(100 * contrib[n] / h, 1),
             "initials": monogram(n, v["kind"])} for n, v in found.items()]
    rows.sort(key=lambda r: (-r["shannon"], r["name"]))
    kinds = {k: sum(1 for r in rows if r["kind"] == k) for k in KINDS if any(r["kind"] == k for r in rows)}
    if kind in KINDS:
        rows = [r for r in rows if r["kind"] == kind]
    return {"rows": rows, "kinds": kinds, "total": sum(counts.values()), "distinct": len(counts), "H": round(sum(contrib.values()), 3), "filter": kind if kind in KINDS else ""}
