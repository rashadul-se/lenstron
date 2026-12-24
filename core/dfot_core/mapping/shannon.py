"""Word statistics and Shannon's diversity score. Pure functions: text in, numbers out; no graphs, no storage, no drawing.

For the content words of a text, with p(w) the share of word w:
    H  = -sum p(w) ln p(w)        Shannon diversity (nats): how varied the vocabulary is
    J  = H / ln(S)                evenness, 0 to 1, S = number of different words
    D  = exp(H)                   the effective number of equally common words
    c(w) = -p(w) ln p(w)          the contribution of one word to H: the weight of that word"""
from __future__ import annotations

import math
import re
from collections import Counter

STOP = frozenset("""a about above after again against all also am an and any are as at be because been before being below between both but by can could did do does doing
down during each few for from further had has have having he her here hers him his how i if in into is it its just me more most my no nor not now of off on once only or
other our out over own same she should so some such than that the their them then there these they this those through to too under until up very was we were what when
where which while who whom why will with would you your said says say also one two new""".split())
WORD = re.compile(r"[^\W\d_][\w'\u2019-]*")


def tokens(text: str) -> list:
    """Lower-case content words: no stop words, nothing shorter than three letters."""
    out = []
    for w in WORD.findall(text or ""):
        w = w.lower().strip("'\u2019-").replace("\u2019", "'")
        if len(w) > 2 and w not in STOP:
            out.append(w)
    return out


def contributions(counts: Counter) -> dict:
    total = sum(counts.values())
    return {w: -(n / total) * math.log(n / total) for w, n in counts.items()} if total else {}


def diversity(counts: Counter) -> dict:
    total, distinct = sum(counts.values()), len(counts)
    if not total:
        return {"total": 0, "distinct": 0, "H": 0.0, "evenness": 0.0, "effective": 0.0, "simpson": 0.0}
    h = sum(contributions(counts).values())
    return {"total": total, "distinct": distinct, "H": round(h, 3), "evenness": round(h / math.log(distinct), 3) if distinct > 1 else 0.0,
            "effective": round(math.exp(h), 1), "simpson": round(1 - sum((n / total) ** 2 for n in counts.values()), 3)}


def sentences(text: str) -> list:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [p.strip() for p in parts if len(p.strip()) > 2]
