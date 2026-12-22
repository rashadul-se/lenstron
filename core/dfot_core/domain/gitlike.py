"""Git-style history for report documents: content hashes, diffs, merge bases and three-way merges.

Commits are immutable and identified by a SHA-256 of their content, parents, author, time and message, so a changed
document or message gives a different hash and history cannot be rewritten quietly."""
from __future__ import annotations

import difflib
import hashlib
import json
import re

BRANCH = re.compile(r"^[a-z0-9][a-z0-9._-]{0,38}$")
ZERO = None


def commit_hash(doc: dict, parent, parent2, author: int, at: str, message: str) -> str:
    blob = json.dumps({"doc": doc, "parent": parent, "parent2": parent2, "author": author, "at": at, "message": message},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode()).hexdigest()[:40]


def field_text(value) -> str:
    """A stable, readable text form of any field so that it can be compared line by line."""
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=1, sort_keys=True, ensure_ascii=False)


def diff(a: dict | None, b: dict | None) -> list:
    """Field-level changes between two documents, with a unified line diff for each changed field."""
    a, b, out = a or {}, b or {}, []
    for key in list(dict.fromkeys([*a, *b])):
        if a.get(key) == b.get(key):
            continue
        lines = list(difflib.unified_diff(field_text(a.get(key, "")).splitlines(), field_text(b.get(key, "")).splitlines(), lineterm="", n=1))
        out.append({"field": key, "added": sum(l.startswith("+") and not l.startswith("+++") for l in lines),
                    "removed": sum(l.startswith("-") and not l.startswith("---") for l in lines), "lines": lines[2:][:200]})
    return out


def ancestors(commits: dict, head: str | None) -> list:
    """Every commit reachable from head, newest first by walk order (breadth first through both parents)."""
    seen, order, todo = set(), [], [head] if head else []
    while todo:
        h = todo.pop(0)
        if h in seen or h not in commits:
            continue
        seen.add(h); order.append(h)
        todo += [p for p in (commits[h].get("parent"), commits[h].get("parent2")) if p]
    return order


def is_ancestor(commits: dict, maybe: str | None, head: str | None) -> bool:
    return bool(maybe) and maybe in ancestors(commits, head)


def merge_base(commits: dict, a: str | None, b: str | None) -> str | None:
    theirs = set(ancestors(commits, b))
    return next((h for h in ancestors(commits, a) if h in theirs), None)


def merge3(base: dict | None, ours: dict, theirs: dict):
    """Field-level three-way merge. A field changed on one side only is taken; changed identically on both is taken;
    changed differently on both is a conflict (the reporter picks). Returns (merged, conflicts)."""
    base, merged, conflicts = base or {}, {}, {}
    for key in dict.fromkeys([*ours, *theirs, *base]):
        b, o, t = base.get(key), ours.get(key), theirs.get(key)
        if o == t or t == b:
            merged[key] = o
        elif o == b:
            merged[key] = t
        else:
            merged[key] = o
            conflicts[key] = {"ours": o, "theirs": t}
    return merged, conflicts
