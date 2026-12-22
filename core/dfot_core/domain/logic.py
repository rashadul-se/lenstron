"""Propositional-logic validity checker for the "list of propositional arguments".

Write each premise and the conclusion with short variable names and these connectives:
    not  !  ~        and  &  &&        or  |  ||        implies  ->  =>        iff  <->  <=>        true  false  ( )
An argument is VALID when no row of the truth table makes every premise true and the conclusion false. Validity is about form
only: an editor still has to check that the premises are TRUE before the argument is sound."""
from __future__ import annotations

import itertools
import re

MAX_VARS = 10
_TOKEN = re.compile(r"\s*(<->|<=>|->|=>|&&|\|\||[()!~&|¬∧∨→↔]|[A-Za-z_][A-Za-z0-9_]*)")
_SYN = {"¬": "not", "!": "not", "~": "not", "∧": "and", "&": "and", "&&": "and", "∨": "or", "|": "or", "||": "or",
        "→": "implies", "->": "implies", "=>": "implies", "↔": "iff", "<->": "iff", "<=>": "iff"}


class LogicError(ValueError):
    pass


def _tokens(src: str) -> list:
    out, pos, src = [], 0, src.strip()
    while pos < len(src):
        m = _TOKEN.match(src, pos)
        if not m:
            raise LogicError(f"unexpected character {src[pos:pos + 1]!r}")
        t = m.group(1)
        out.append(_SYN.get(t, t.lower() if t.lower() in ("not", "and", "or", "implies", "iff", "true", "false") else t))
        pos = m.end()
    return out


class _Parser:
    def __init__(self, toks):
        self.t, self.i, self.vars = toks, 0, set()

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, want=None):
        tok = self.peek()
        if tok is None or (want and tok != want):
            raise LogicError(f"expected {want or 'more'}")
        self.i += 1
        return tok

    def parse(self):
        node = self.iff()
        if self.peek() is not None:
            raise LogicError(f"unexpected {self.peek()!r}")
        return node

    def iff(self):
        node = self.imp()
        while self.peek() == "iff":
            self.take(); node = ("iff", node, self.imp())
        return node

    def imp(self):
        node = self.orr()
        if self.peek() == "implies":
            self.take(); return ("implies", node, self.imp())          # right associative
        return node

    def orr(self):
        node = self.andd()
        while self.peek() == "or":
            self.take(); node = ("or", node, self.andd())
        return node

    def andd(self):
        node = self.nott()
        while self.peek() == "and":
            self.take(); node = ("and", node, self.nott())
        return node

    def nott(self):
        if self.peek() == "not":
            self.take(); return ("not", self.nott())
        return self.atom()

    def atom(self):
        tok = self.take()
        if tok == "(":
            node = self.iff(); self.take(")"); return node
        if tok in ("true", "false"):
            return ("const", tok == "true")
        if tok in ("and", "or", "implies", "iff", ")", "not"):
            raise LogicError(f"unexpected {tok!r}")
        self.vars.add(tok)
        return ("var", tok)


def parse(src: str):
    if not src.strip():
        raise LogicError("empty statement")
    p = _Parser(_tokens(src))
    return p.parse(), p.vars


def _eval(n, env) -> bool:
    k = n[0]
    if k == "var":
        return env[n[1]]
    if k == "const":
        return n[1]
    if k == "not":
        return not _eval(n[1], env)
    a, b = _eval(n[1], env), _eval(n[2], env)
    return (a and b) if k == "and" else (a or b) if k == "or" else ((not a) or b) if k == "implies" else (a == b)


def check(premises: list, conclusion: str) -> dict:
    """status: empty | error | valid | invalid. 'counter' is a row where all premises hold and the conclusion fails."""
    premises = [p for p in (x.strip() for x in premises) if p]
    if not premises and not conclusion.strip():
        return {"status": "empty"}
    try:
        trees, names = [], set()
        for p in premises:
            t, v = parse(p); trees.append(t); names |= v
        ct, cv = parse(conclusion); names |= cv
    except LogicError as e:
        return {"status": "error", "error": str(e)}
    if len(names) > MAX_VARS:
        return {"status": "error", "error": f"use at most {MAX_VARS} different variables"}
    order, consistent, counter = sorted(names), False, None
    for values in itertools.product((True, False), repeat=len(order)):
        env = dict(zip(order, values, strict=True))
        if all(_eval(t, env) for t in trees):
            consistent = True
            if not _eval(ct, env):
                counter = env
                break
    return {"status": "invalid" if counter else "valid", "vars": order, "counter": counter, "consistent": consistent}
