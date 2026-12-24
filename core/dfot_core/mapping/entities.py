"""Finds the characters and entities in a text with plain rules (no model, no outside service). It is a heuristic: it reads capital letters,
titles and a few cue words, so it can miss names or label an organisation as a person. The reporter can always map their own words instead."""
from __future__ import annotations

import re
from collections import Counter

TITLES = frozenset("mr mrs ms miss dr prof professor sir madam minister president chief sheikh sheikha justice judge senator mayor captain colonel general officer inspector commissioner secretary".split())
ORG_CUES = frozenset("ministry bank party council commission university company ltd limited inc corp court police army association authority agency department institute committee government parliament union club school hospital foundation".split())
PLACE_CUES = frozenset("river district city street road province division village town island sea lake bay port airport".split())
JOINERS = frozenset("of the and de al bin binti van von la".split())
CAP = re.compile(r"[A-Z][\w'\u2019-]+")
SENT = re.compile(r"(?<=[.!?])\s+|\n+")


def _kind(words: list, before: str) -> str:
    low = {w.lower() for w in words}
    if low & ORG_CUES:
        return "organisation"
    if low & PLACE_CUES or before in ("in", "at", "near", "from", "to") and len(words) <= 2 and before:
        return "place" if (low & PLACE_CUES or len(words) == 1) else "person"
    if before in TITLES or (len(words) >= 2 and words[0].lower() not in JOINERS):
        return "person"
    return "other"


def find(text: str) -> dict:
    """{name: {"count": n, "kind": person|place|organisation|other}} using names of one to four capitalised words."""
    found, kinds = Counter(), {}
    for sent in SENT.split(text or ""):
        toks = re.findall(r"[\w'\u2019-]+", sent)
        i = 0
        while i < len(toks):
            if CAP.fullmatch(toks[i]):
                j = i
                while j + 1 < len(toks) and (CAP.fullmatch(toks[j + 1]) or (toks[j + 1].lower() in JOINERS and j + 2 < len(toks) and CAP.fullmatch(toks[j + 2]))) and j - i < 4:
                    j += 1
                words = [t for t in toks[i:j + 1]]
                before = toks[i - 1].lower().strip(".") if i else ""
                while words and words[0].lower() == "the" and len(words) > 1:
                    words = words[1:]
                while words and words[0].lower() in TITLES:          # "Minister Abdul Karim" is the person Abdul Karim
                    before, words = words[0].lower(), words[1:]
                if words and words[-1].lower() in JOINERS:
                    words = words[:-1]
                name = " ".join(words)
                # a lone capitalised word at the start of a sentence is just a sentence start, unless it looks like a title-led name
                if name and not (i == 0 and len(words) == 1 and before not in TITLES) and len(name) > 2:
                    found[name] += 1
                    kinds.setdefault(name, _kind(words, before))
                i = j + 1
            else:
                i += 1
    return {n: {"count": c, "kind": kinds[n]} for n, c in found.items()}
