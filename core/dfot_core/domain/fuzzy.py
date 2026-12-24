"""Fuzzy-logic reasoning: statements have a degree of truth from 0 to 1 instead of just true or false.

Two standard systems (the reporter picks; Lukasiewicz is the default):
    Lukasiewicz  not a = 1-a   a and b = max(0, a+b-1)   a or b = min(1, a+b)   a implies b = min(1, 1-a+b)
    Goedel       not a = 1 if a=0 else 0   a and b = min(a,b)   a or b = max(a,b)   a implies b = 1 if a<=b else b
An argument is degree-preserving (valid) when, for every way of assigning degrees to its variables, the combined truth of the premises
never exceeds the truth of the conclusion. Checked on a grid of degrees (0, 0.25, 0.5, 0.75, 1) for up to 5 variables, and on (0, 0.5, 1) above that."""
from __future__ import annotations

import itertools

from .logic import LogicError, parse

SYSTEMS = ("lukasiewicz", "godel")
EPS = 1e-9


def _ops(system: str):
    if system == "godel":
        return (lambda a: 1.0 if a == 0 else 0.0), min, max, (lambda a, b: 1.0 if a <= b else b)
    return (lambda a: 1 - a), (lambda a, b: max(0.0, a + b - 1)), (lambda a, b: min(1.0, a + b)), (lambda a, b: min(1.0, 1 - a + b))


def value(n, env: dict, system: str = "lukasiewicz") -> float:
    neg, conj, disj, imp = _ops(system)
    k = n[0]
    if k == "var":
        return env[n[1]]
    if k == "const":
        return 1.0 if n[1] else 0.0
    if k == "not":
        return neg(value(n[1], env, system))
    a, b = value(n[1], env, system), value(n[2], env, system)
    return conj(a, b) if k == "and" else disj(a, b) if k == "or" else imp(a, b) if k == "implies" else min(imp(a, b), imp(b, a))


def parse_degrees(lines) -> dict:
    """'Late=0.8' per line (or a list of such strings) -> {'Late': 0.8}; raises LogicError on a bad line."""
    out = {}
    for line in lines if isinstance(lines, list) else str(lines or "").splitlines():
        line = line.strip()
        if not line:
            continue
        name, _, num = line.partition("=")
        try:
            d = float(num.strip().replace("%", "")) / (100 if "%" in num else 1)
        except ValueError:
            raise LogicError(f"'{line}': write a degree like Late=0.8") from None
        if not 0 <= d <= 1 or not name.strip().isidentifier():
            raise LogicError(f"'{line}': a degree is from 0 to 1 and the name is a single word")
        out[name.strip()] = d
    return out


def check(premises: list, conclusion: str, degrees: dict, system: str = "lukasiewicz") -> dict:
    premises = [p for p in (x.strip() for x in premises) if p]
    if not premises and not conclusion.strip():
        return {"status": "empty"}
    system = system if system in SYSTEMS else "lukasiewicz"
    try:
        trees, names = [], set()
        for p in premises:
            t, v = parse(p); trees.append(t); names |= v
        ct, cv = parse(conclusion); names |= cv
    except LogicError as e:
        return {"status": "error", "error": str(e)}
    order = sorted(names)
    if len(order) > 8:
        return {"status": "error", "error": "use at most 8 different variables"}
    _, conj, _, imp = _ops(system)

    def premise_degree(env):
        d = 1.0
        for t in trees:
            d = conj(d, value(t, env, system))
        return d
    out = {"status": "ok", "system": system, "vars": order}
    missing = [v for v in order if v not in degrees]
    if not missing:
        pd, cd = premise_degree(degrees), value(ct, degrees, system)
        out.update(premise_degree=round(pd, 3), conclusion_degree=round(cd, 3), support=round(imp(pd, cd), 3),
                   verdict="holds" if cd >= pd - EPS else ("partly" if cd >= pd - 0.25 else "fails"))
    else:
        out["missing"] = missing
    grid = (0, 0.25, 0.5, 0.75, 1) if len(order) <= 5 else (0, 0.5, 1)
    counter = None
    for combo in itertools.product(grid, repeat=len(order)):
        env = dict(zip(order, combo, strict=True))
        if premise_degree(env) > value(ct, env, system) + EPS:
            counter = env
            break
    out.update(valid=counter is None, counter=counter, grid=len(grid))
    return out
