"""Risk score for the editor: stress of the words + mass sentiment, plus evidence gaps and legal exposure.

Every part is a transparent 0-100 number with a note, and the weights are shown, so an editor can see why a report scored as it did.
It rates WORDING and the state of the checks, not the reporter and not whether the claims are true."""
from __future__ import annotations

import re

from ..insights import EMOTIONS, NEG, POS
from .lean import LeanModel
from .text_analysis import TextAnalyzer

STRESS = frozenset("""shocking shocked outrage outrageous devastating devastated crisis disaster catastrophe catastrophic scandal explosive horrific horrifying
brutal massacre slaughter terror terrifying nightmare chaos panic fury furious rage disgusting disgrace betrayal betrayed exposed cover-up coverup
corrupt corruption criminal fraud lies liar liars traitor evil monstrous tragedy deadly bloodbath meltdown collapse""".split())
ABSOLUTE = frozenset("always never everyone nobody everything nothing all none every impossible certainly undeniably obviously clearly".split())
ALLEGATION = frozenset("alleged allegedly accused accuses accusation fraud bribe bribery corrupt corruption murder rape abuse embezzle embezzlement scam theft stole criminal".split())
WEIGHTS = {"stress": 0.35, "sentiment": 0.25, "evidence": 0.25, "legal": 0.15}
BANDS = ((34, "Low"), (60, "Moderate"), (101, "High"))


def _clip(x: float) -> int:
    return int(max(0, min(100, round(x))))


class RiskScorer:
    def __init__(self, lean: LeanModel | None = None):
        self._lean, self._text = lean or LeanModel(""), TextAnalyzer()

    def stress(self, text: str, lang: str = "en") -> tuple:
        words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", text)]
        n = max(len(words), 1)
        hits = sum(w in STRESS for w in words)
        absolutes = sum(w in ABSOLUTE for w in words)
        shouting = sum(1 for w in re.findall(r"\b[A-Z]{4,}\b", text))
        bangs = text.count("!")
        density = (hits * 1000 / n) + (absolutes * 400 / n) + (shouting * 600 / n) + (bangs * 500 / n)
        loaded = self._lean.estimate(text)["loaded"]["score"] if lang == "en" and len(words) >= 30 else 0
        value = _clip(100 * density / (density + 25) * 0.6 + loaded * 0.4)
        return value, f"{hits} stress words, {absolutes} absolutes, {shouting} shouted words, {bangs} exclamation marks; loaded-language level {loaded}"

    def sentiment(self, text: str) -> tuple:
        words = re.findall(r"[a-z]+", text.lower())
        n = max(len(words), 1)
        pos, neg = sum(w in POS for w in words), sum(w in NEG for w in words)
        hot = sum(w in set(" ".join((EMOTIONS["Anger"], EMOTIONS["Fear"])).split()) for w in words)
        negativity = 50 + 50 * (neg - pos) / (neg + pos) if neg + pos else 30
        reaction = 100 * (hot * 1000 / n) / ((hot * 1000 / n) + 15)
        return _clip(0.5 * negativity + 0.5 * reaction), f"{neg} negative and {pos} positive words; {hot} anger or fear words (how strongly the public may react)"

    def evidence_gap(self, doc: dict, desk: dict | None) -> tuple:
        cards = doc.get("cards", [])
        good = [(i, c) for i, c in enumerate(cards) if c["evidence"] and (c["url"] or c["category"] or c.get("refs"))]
        if not good:
            return 100, "no usable evidence cards"
        by_id = {s["id"]: s for s in doc.get("sources", [])}
        gap = 50.0 * (1 - min(len(good), 4) / 4)
        kinds = {c["category"] for _, c in good if c["category"]} | {by_id[r]["kind"] for _, c in good for r in c.get("refs", []) if r in by_id}
        gap += 15 * (1 - min(len(kinds), 4) / 4)
        strengths = [s["strength"] for s in by_id.values() if s["strength"]]
        gap += 10 * (1 - (sum(strengths) / len(strengths)) / 5) if strengths else 10
        if desk is None:
            note = "editor checks not started"; gap += 25
        else:
            verdicts = desk.get("card_verdicts", {})
            ver = sum(verdicts.get(str(i)) == "verified" for i, _ in good)
            part = sum(verdicts.get(str(i)) == "partly" for i, _ in good)
            bad = sum(verdicts.get(str(i)) in (None, "unverified", "disputed") for i, _ in good)
            gap += 25 * (1 - (ver + 0.5 * part) / len(good))
            note = f"{ver} cards verified, {part} partly, {bad} unverified, disputed or unchecked"
        avg = f", sources rated {sum(strengths) / len(strengths):.1f} of 5 on average" if strengths else ""
        return _clip(gap), f"{len(good)} usable cards, {len(kinds)} kinds of source{avg}; {note}"

    def legal(self, text: str, doc: dict, desk: dict | None) -> tuple:
        words = re.findall(r"[a-z]+", text.lower())
        flags = sum(w in ALLEGATION for w in words)
        named = len(re.findall(r"(?<![.!?]\s)(?<!^)\b[A-Z][a-z]+ [A-Z][a-z]+\b", text))
        exposure = min(60, flags * 12) + (15 if flags and named else 0) + (10 if doc.get("sponsored_amount") else 0)
        issues = sum(v == "issue" for v in ((desk or {}).get("legal") or {}).values() if isinstance(v, str))
        done = len([v for v in ((desk or {}).get("legal") or {}).values() if v in ("ok", "na")])
        exposure += 25 * min(issues, 2) / 2 + (10 if desk is not None and done < 6 else 0 if desk is not None else 10)
        return _clip(exposure), f"{flags} allegation words, {named} possible named people, {issues} legal issues open"

    def score(self, doc: dict, text: str, desk: dict | None = None, lang: str = "en") -> dict:
        parts = []
        for name, (value, note) in (("stress", self.stress(text, lang)), ("sentiment", self.sentiment(text)),
                                    ("evidence", self.evidence_gap(doc, desk)), ("legal", self.legal(text, doc, desk))):
            parts.append({"name": {"stress": "Stress of the words", "sentiment": "Mass sentiment", "evidence": "Evidence gap", "legal": "Legal exposure"}[name],
                          "key": name, "value": value, "weight": WEIGHTS[name], "note": note})
        total = _clip(sum(p["value"] * p["weight"] for p in parts))
        return {"score": total, "band": next(b for limit, b in BANDS if total < limit), "parts": parts}
