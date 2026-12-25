"""Originality vetting of a commit or branch against other people's work, to catch copying before it becomes a legal liability.

Method (shingling, as in plagiarism detection): cut the text into overlapping windows of 8 words, hash each window (one-way), and count how many of a
commit's windows also appear in someone else's committed report. overlap = shared windows / this commit's windows.
Tag:   +1 original or properly attributed     0 check attribution     -1 possible copying
A screening aid, not a legal finding: short quotations and shared official wording raise the overlap, and an editor decides."""
from __future__ import annotations

import hashlib
import re

K = 8
CAP = 6000
LABEL = {1: "Original", 0: "Check attribution", -1: "Possible copying"}
WORD = re.compile(r"[^\W_]+", re.UNICODE)


def shingles(text: str, k: int = K, cap: int = CAP) -> list:
    words = [w.lower() for w in WORD.findall(text or "")]
    out, seen = [], set()
    for i in range(max(0, len(words) - k + 1)):
        h = int.from_bytes(hashlib.blake2b(" ".join(words[i:i + k]).encode(), digest_size=8).digest(), "big") & 0x7FFFFFFFFFFFFFFF
        if h not in seen:
            seen.add(h); out.append(h)
            if len(out) >= cap:
                break
    return out


def attributed(other: dict, doc: dict) -> bool:
    """Does the report credit the other work? Its title or address appears among the report's sources, links or evidence."""
    hay = " ".join([*(f"{s['title']} {s['url']} {s['author']}" for s in doc.get("sources", [])), *(f"{c['url']} {c['evidence']}" for c in doc.get("cards", [])),
                    *doc.get("conclusion", {}).get("evidence", [])]).lower()
    title, slug = (other.get("title") or "").lower().strip(), (other.get("slug") or "").lower()
    return bool((title and len(title) > 8 and title in hay) or (slug and slug in hay))


def tag(overlap: float, credited: bool) -> int:
    if overlap < 0.15:
        return 1
    if overlap < 0.40:
        return 1 if credited else 0
    return 0 if credited else -1


def verdict(total: int, matches: list, doc: dict, others: dict) -> dict:
    """matches: [{"rid", "n"}] from the fingerprint index; others: rid -> {"title", "slug", "state"} for display. Returns the tag and the worst overlap."""
    if total < 20:                                                    # too short to compare fairly
        return {"tag": 1, "label": LABEL[1], "overlap": 0.0, "with": [], "note": "too short to compare"}
    worst = {"tag": 1, "overlap": 0.0}
    rows = []
    for m in matches:
        o = round(m["n"] / total, 3)
        info = others.get(m["rid"], {})
        t = tag(o, attributed(info, doc))
        rows.append({"report": m["rid"], "title": info.get("title", ""), "state": info.get("state", ""), "overlap": o, "credited": attributed(info, doc), "tag": t})
        if (t, -o) < (worst["tag"], -worst["overlap"]):
            worst = {"tag": t, "overlap": o}
    return {"tag": worst["tag"], "label": LABEL[worst["tag"]], "overlap": worst["overlap"], "with": rows, "note": ""}
