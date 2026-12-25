"""Terminal looks for the scripts: aligned tables, colour that carries the same meaning as the website (green go, amber wait, red stop), small bars.
Colour is used only on a real terminal and never when NO_COLOR is set, so pipes and logs stay plain text."""
from __future__ import annotations

import os
import re
import shutil
import sys

CODES = {"ok": "32", "warn": "33", "bad": "31", "info": "34", "muted": "90", "bold": "1", "head": "1;37;44", "brand": "1;31"}
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def color_on() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"


def paint(text: str, kind: str) -> str:
    return f"\x1b[{CODES[kind]}m{text}\x1b[0m" if color_on() else str(text)


def chip(tag) -> str:
    """The +1 / 0 / -1 vetting tag, in the website's colours."""
    return paint({1: " +1", 0: "  0", -1: " -1"}.get(tag, "  ."), {1: "ok", 0: "warn", -1: "bad"}.get(tag, "muted"))


def bar(value, top: float = 100, width: int = 10) -> str:
    n = 0 if not top else max(0, min(width, round(width * (value or 0) / top)))
    kind = "ok" if (value or 0) / (top or 1) >= .7 else "warn" if (value or 0) / (top or 1) >= .4 else "bad"
    return paint("\u2588" * n, kind) + paint("\u2591" * (width - n), "muted")


def width(s) -> int:
    return len(ANSI.sub("", str(s)))


def table(headers: list, rows: list, title: str = "", right: tuple = ()) -> str:
    """A box-drawn table that fits the terminal: long cells are cut with an ellipsis, numbers (the columns in `right`) align right."""
    cols = shutil.get_terminal_size((100, 24)).columns
    cells = [[str(c) for c in r] for r in rows]
    w = [max([width(h)] + [width(r[i]) for r in cells]) for i, h in enumerate(headers)]
    spare = cols - (sum(w) + 3 * len(w) + 1)
    if spare < 0:                                              # shrink the widest column first
        i = w.index(max(w)); w[i] = max(8, w[i] + spare)

    def cut(s, n):
        return s if width(s) <= n else ANSI.sub("", s)[:max(1, n - 1)] + "\u2026"

    def line(vals, bold=False):
        out = []
        for i, v in enumerate(vals):
            v = cut(v, w[i]); pad = " " * (w[i] - width(v))
            out.append((pad + v) if i in right else (v + pad))
        text = " \u2502 ".join(out)
        return "\u2502 " + (paint(text, "bold") if bold else text) + " \u2502"
    rule = lambda a, b, c: a + b.join("\u2500" * (n + 2) for n in w) + c  # noqa: E731
    parts = ([paint(title, "bold")] if title else []) + [rule("\u250c", "\u252c", "\u2510"), line(headers, True), rule("\u251c", "\u253c", "\u2524")]
    parts += [line(r) for r in cells] or [line(["nothing to show"] + [""] * (len(headers) - 1))]
    return "\n".join(parts + [rule("\u2514", "\u2534", "\u2518")])


def heading(text: str, kind: str = "brand") -> str:
    return paint(text, kind)
