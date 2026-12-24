"""Discrete-mathematics argument forms and the dispatcher that checks a reporter's formal argument the way they chose:
truth table (classical logic), fuzzy logic (degrees of truth), or informal reasoning (not machine-checked)."""
from __future__ import annotations

from dfot_common.report_choices import ARGUMENT_FORMS

from . import fuzzy, logic

# form -> (premises, conclusion) with P, Q, R, S as the placeholders; None where the form is not propositional (induction, pigeonhole, ...)
TEMPLATES = {
    "Modus ponens": (["P -> Q", "P"], "Q"), "Modus tollens": (["P -> Q", "not Q"], "not P"),
    "Hypothetical syllogism": (["P -> Q", "Q -> R"], "P -> R"), "Disjunctive syllogism": (["P or Q", "not P"], "Q"),
    "Resolution": (["P or Q", "not P or R"], "Q or R"), "Constructive dilemma": (["(P -> Q) and (R -> S)", "P or R"], "Q or S"),
    "Contrapositive": (["P -> Q"], "not Q -> not P"), "Proof by cases": (["P or Q", "P -> R", "Q -> R"], "R"),
    "Proof by contradiction": (["not P -> (Q and not Q)"], "P"), "Conjunction": (["P", "Q"], "P and Q"), "Addition": (["P"], "P or Q"),
    "Biconditional elimination": (["P <-> Q", "P"], "Q"),
    "Fallacy to test: affirming the consequent": (["P -> Q", "Q"], "P"), "Fallacy to test: denying the antecedent": (["P -> Q", "not P"], "not Q"),
}
assert set(TEMPLATES) <= set(ARGUMENT_FORMS)


def template(form: str):
    return TEMPLATES.get(form)


def evaluate(c: dict) -> dict:
    """c is the conclusion part of a report. Returns {"mode": truth|fuzzy|informal, ...result}."""
    premises, concl, kind = c.get("formal_premises", []), c.get("formal_conclusion", ""), c.get("reasoning", "")
    if not premises and not concl:
        return {"mode": "informal", "status": "empty"}
    if kind.startswith("Fuzzy"):
        try:
            degrees = fuzzy.parse_degrees(c.get("degrees", []))
        except logic.LogicError as e:
            return {"mode": "fuzzy", "status": "error", "error": str(e)}
        return {"mode": "fuzzy", **fuzzy.check(premises, concl, degrees, c.get("fuzzy_system", "lukasiewicz"))}
    if kind.startswith("Informal"):
        return {"mode": "informal", "status": "informal"}
    return {"mode": "truth", **logic.check(premises, concl)}


def verdict(res: dict) -> str:
    """One line for people: what the check found."""
    if res["mode"] == "truth":
        return {"valid": "Valid by truth table" + ("" if res.get("consistent", True) else ", but the premises contradict each other"),
                "invalid": "Invalid: a counter-example exists", "error": res.get("error", ""), "empty": "Not formalised"}.get(res["status"], "")
    if res["mode"] == "fuzzy":
        if res["status"] in ("error", "empty"):
            return res.get("error", "Not formalised")
        base = "Degree-preserving (valid) on the grid" if res.get("valid") else "Not degree-preserving: a counter-example exists"
        if "verdict" in res:
            return f"{base}. With your degrees: premises {res['premise_degree']}, conclusion {res['conclusion_degree']} ({res['verdict']})."
        return f"{base}. Give a degree for {', '.join(res['missing'])} to evaluate your own numbers."
    return "Informal reasoning: not machine-checked"
