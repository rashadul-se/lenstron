"""The investigation stages and what each must contain before the reporter can move on. Pure rules, no storage."""
from __future__ import annotations

from dfot_common.report_choices import STAGES

from . import reasoning

ORDER = tuple(k for k, _ in STAGES)
LABEL = dict(STAGES) | {"basics": "Basics", "submission": "Submission"}
TABS = ("basics", *ORDER, "submission")


def usable_cards(d: dict) -> list:
    return [c for c in d["cards"] if c["evidence"] and (c["url"] or c["category"] or c["refs"])]


def gate(d: dict, stage: str) -> list:
    """What is still missing before a stage can be committed and the next one opened."""
    out = []
    if stage == "first":
        if len(d["title"]) < 5:
            out.append("Give the report a title (Basics tab).")
        named = [s for s in d["sources"] if s["title"]]
        if not named:
            out.append("Add at least one source with a title.")
        if any(not s["strength"] for s in named):
            out.append("Rate every source's strength on the 1 to 5 scale.")
        if not usable_cards(d):
            out.append("Add at least one evidence card with a summary and a category, link or source.")
        if not d["first"]["strength"]:
            out.append("Rate the overall strength of the first pass.")
        if len(d["first"]["summary"]) < 20:
            out.append("Write the first-pass summary (at least 20 characters).")
        if len(d["first"]["finding"]) < 40:
            out.append("Write your first-pass finding (at least 40 characters).")
        if not d["first"]["validity"]:
            out.append("Choose the validity of the finding.")
    elif stage == "second":
        if not d["second"]["competitors"]:
            out.append("Choose at least one competitor that covered the story (or add your own).")
        if not (d["second"]["compare"] or d["second"]["contrast"]):
            out.append("Choose at least one thing to compare or contrast.")
        if len(d["body"]) < 120:
            out.append("Rewrite the report in the text box (at least 120 characters).")
    elif stage == "third":
        t = d["third"]
        if not (t["impact"] or t["media_theory"] or t["crisis_theory"] or t["crim_theory"]):
            out.append("Choose at least one impact perspective or theory (or add your own).")
        if len(t["summary"]) < 20:
            out.append("Write the third-pass summary (at least 20 characters).")
    elif stage == "conclusion":
        c = d["conclusion"]
        if not c["propositions"]:
            out.append("List at least one proposition.")
        if not c["reasoning"]:
            out.append("Choose how the argument is reasoned (truth table, fuzzy logic or informal).")
        if not c["validity"]:
            out.append("Choose the truth and validity type.")
        res = reasoning.evaluate(c)
        if res.get("status") == "error":
            out.append(f"The formal argument has a mistake: {res.get('error')}")
    return out


def open_tabs(d: dict) -> dict:
    """tab -> 'done' | 'current' | 'open' | 'locked' (the progress tracker)."""
    out, previous_done = {"basics": "open"}, True
    for k in ORDER:
        done = d["progress"][k]
        out[k] = "done" if done else ("current" if previous_done else "locked")
        previous_done = previous_done and done
    out["submission"] = "current" if previous_done else "locked"
    return out


def submission_problems(d: dict) -> list:
    """What is still missing before a report can go to the editors."""
    out = [f"Finish the {LABEL[k].lower()} (commit it to move on)." for k in ORDER if not d["progress"][k]]
    if len(d["title"]) < 5:
        out.append("Add a title (at least 5 characters).")
    if d["sponsored_amount"] and not d["sponsor"]:
        out.append("Name the sponsor: sponsored reports must be disclosed.")
    return out


def current(d: dict) -> str:
    """The pass the reporter is on now: the first one not committed, or 'submission' when all four are."""
    return next((k for k in ORDER if not d["progress"][k]), "submission")
