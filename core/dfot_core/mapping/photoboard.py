"""The investigation board: photos pinned to a corkboard, people hung as paper tags, and strings between them.

A string joins things that share something, in the layers investigators use to link evidence:
    people      a person tag is strung to every photo they appear in            (who connects to whom)
    event       two photos of the same event are strung together                (when and where)
    publisher   two photos from the same publisher are strung together          (provenance and chain of custody)
Only layout and facts are computed here; the web tier draws the board as SVG."""
from __future__ import annotations

import re

W, H = 1000, 560
PHOTO_W, PHOTO_H = 150, 110
TILT = (-4, 3, -2, 4, -3)


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", (text or "").lower())).strip()


def _sag(x1, y1, x2, y2, extra: float = 0.0) -> str:
    """A string hangs under gravity: a quadratic curve whose middle drops below the straight line."""
    dist = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2 + 28 + 0.12 * dist + extra
    return f"M {x1:.0f} {y1:.0f} Q {mx:.0f} {my:.0f} {x2:.0f} {y2:.0f}"


def people_index(photos: list) -> dict:
    out: dict = {}
    for i, p in enumerate(photos, 1):
        for name in p.get("people", []):
            key = norm(name)
            if key:
                e = out.setdefault(key, {"name": name, "photos": []})
                if i not in e["photos"]:
                    e["photos"].append(i)
    return out


def build(photos: list) -> dict:
    k = len(photos)
    if not k:
        return {"width": W, "height": H, "photos": [], "people": [], "strings": [], "connections": []}
    nodes = []
    for i, p in enumerate(photos):
        x, y = W * (i + 1) / (k + 1), 130 + (16 if i % 2 else -8)
        nodes.append({"n": i + 1, "id": p["id"], "label": p.get("label") or f"Photo {i + 1}", "x": round(x), "y": round(y), "w": PHOTO_W, "h": PHOTO_H, "rot": TILT[i % len(TILT)], "pin": (round(x), round(y - PHOTO_H / 2))})
    idx = people_index(photos)
    tags = []
    for j, (key, e) in enumerate(sorted(idx.items(), key=lambda kv: (-len(kv[1]["photos"]), kv[0]))):
        tags.append({"name": e["name"], "photos": e["photos"], "x": 0, "y": 440 + (14 if j % 2 else 0)})
    for j, t in enumerate(tags):
        t["x"] = round(W * (j + 1) / (len(tags) + 1))
    strings, connections = [], []
    by = {n["n"]: n for n in nodes}
    for t in tags:
        for n in t["photos"]:
            ph = by[n]
            x1, y1, x2, y2 = t["x"], t["y"] - 14, ph["x"], ph["y"] + PHOTO_H / 2
            strings.append({"kind": "people", "label": t["name"], "d": _sag(x1, y1, x2, y2, -20), "lx": round((x1 + x2) / 2), "ly": round((y1 + y2) / 2 + 12)})
        if len(t["photos"]) > 1:
            connections.append({"kind": "people", "text": f"{t['name']} appears in photos {', '.join(map(str, t['photos']))}."})
    for kind, field in (("event", "event"), ("publisher", "publisher_name")):
        groups: dict = {}
        for i, p in enumerate(photos, 1):
            key = norm(p.get(field, ""))
            if key:
                groups.setdefault(key, {"text": p.get(field, ""), "photos": []})["photos"].append(i)
        for g in groups.values():
            ns = g["photos"]
            for a, b in zip(ns, ns[1:], strict=False):
                x1, y1 = by[a]["pin"]; x2, y2 = by[b]["pin"]
                strings.append({"kind": kind, "label": g["text"][:24], "d": _sag(x1, y1, x2, y2, 10 if kind == "publisher" else 0), "lx": round((x1 + x2) / 2), "ly": round((y1 + y2) / 2 + 40 + (22 if kind == "publisher" else 0))})
            if len(ns) > 1:
                connections.append({"kind": kind, "text": f"Photos {', '.join(map(str, ns))} share the {'event' if kind == 'event' else 'publisher'}: {g['text']}."})
    return {"width": W, "height": H, "photos": nodes, "people": tags, "strings": strings, "connections": connections}
