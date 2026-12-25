"""What an impression score means, in plain words. The score (0 to 100) comes from decided reports: evidence verified 30, variety of sources 15,
sources that answered outreach 15, editor rating 20, low risk 15, argument form 5."""
from __future__ import annotations

BANDS = ((85, "Outstanding", "Readers and editors can rely on this work. Keep the evidence habits behind it."),
         (70, "Strong", "Well sourced and carefully checked. Small gains remain in source variety or wording."),
         (55, "Solid", "Dependable, with some weaker evidence or rushed checks. Look at the lowest part of each score."),
         (40, "Mixed", "Several reports needed heavy editing or lacked verified evidence. Slow down at the first pass."),
         (0, "Needs work", "Evidence, sourcing or risk are holding the work back. Review the rejected cases together."))


def interpret(score) -> dict:
    if score is None:
        return {"score": None, "band": "No score yet", "note": "The score appears after the first report is decided."}
    s = int(round(score))
    band, note = next((b, n) for limit, b, n in BANDS if s >= limit)
    return {"score": s, "band": band, "note": note}


def mean(values: list):
    v = [x for x in values if x is not None]
    return round(sum(v) / len(v)) if v else None
