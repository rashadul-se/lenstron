"""Citing the sources like APA 7th edition, and matching each citation in the cards with an entry in the reference list.
Private sources never appear in a public list; friendly sources appear without names or links."""
from __future__ import annotations

import re

ORG_WORDS = frozenset("ministry bank inc ltd limited association university council commission organization organisation agency department institute company press office news group committee government corporation authority".split())
KIND_LABEL = {"book": "Book", "field": "Field source", "journal": "Journal article", "digital": "Digital media", "corporate": "Corporate document", "industry": "Industry report", "other": "Other source"}


def author_apa(name: str) -> str:
    """'Alice B. Surname' -> 'Surname, A. B.'; several authors are separated with ; or ' and '; organisations are kept whole."""
    parts = [p.strip() for p in re.split(r";|\band\b|&", name or "") if p.strip()]
    out = []
    for p in parts:
        words = p.split()
        if "," in p or len(words) < 2 or {w.lower().strip(".,") for w in words} & ORG_WORDS:
            out.append(p)
        else:
            out.append(f"{words[-1]}, " + " ".join(w[0].upper() + "." for w in words[:-1]))
    if len(out) > 2:
        return ", ".join(out[:-1]) + ", & " + out[-1]
    return " & ".join(out)


def _surname(name: str) -> str:
    first = author_apa(name).split(";")[0]
    return first.split(",")[0].strip() or "Anonymous"


def _end(s: str) -> str:
    s = s.strip()
    return s if not s or s[-1] in ".?!" else s + "."


def reference(src: dict, public: bool = True) -> str | None:
    """The reference-list entry, with *asterisks* around italics. None when a private source must stay out of a public list."""
    privacy, kind = src.get("privacy", "public"), src.get("kind", "other")
    if privacy == "private" and public:
        return None
    year = src.get("year") or "n.d."
    title, container, detail, url = src.get("title", ""), src.get("container", ""), src.get("detail", ""), src.get("url", "")
    if privacy == "friendly" and public:
        return f"{KIND_LABEL.get(kind, 'Source')} (details withheld by agreement). ({year}). *{_end(title)}*" if kind != "field" else f"Field source (name withheld by agreement). ({year}). {_end(title)}"
    who = _end(author_apa(src.get("author", ""))) or ""
    head = f"{who} ({year}). " if who else f"*{_end(title)}* ({year}). "
    body = ""
    if kind == "book":
        body = f"*{_end(title)}* " + (_end(container) if container else "")
    elif kind == "journal":
        body = f"{_end(title)} " + (f"*{container}*" + (f", {detail}" if detail else "") + "." if container else "")
    elif kind == "digital":
        body = f"*{title}*" + (f" [{detail}]" if detail else "") + ". " + (_end(container) if container else "")
    elif kind == "field":
        body = f"{_end(title)} " + (f"[{detail or 'Field source'}]. " + (_end(container) if container else ""))
    else:                                                              # corporate, industry, other
        body = f"*{title}*" + (f" ({detail})" if detail else "") + ". " + (_end(container) if container else "")
    if not who:
        head, body = f"*{_end(title)}* ({year}). ", body.replace(f"*{_end(title)}* ", "", 1) if kind == "book" else ""
    return re.sub(r"\s+", " ", head + body + (f" {url}" if url and kind != "field" else "")).strip()


def in_text(src: dict, public: bool = True) -> str:
    privacy = src.get("privacy", "public")
    year = src.get("year", "n.d.") or "n.d."
    if privacy == "private" and public:
        return "(confidential source)"
    if privacy == "friendly" and public:
        return f"({KIND_LABEL.get(src.get('kind'), 'source').lower()}, {year[:4]})"
    return f"({_surname(src.get('author', '')) if src.get('author') else (src.get('title', '')[:30] or 'Anonymous')}, {year[:4] if year != 'n.d.' else year})"


def match(doc: dict, public: bool = True) -> dict:
    """Matches the citations in the cards with the reference list: what each card cites, what is never cited, what is cited but missing."""
    by_id = {s["id"]: s for s in doc.get("sources", [])}
    cited, missing, cards = set(), [], []
    for i, c in enumerate(doc.get("cards", [])):
        marks = []
        for rid in c.get("refs", []):
            if rid in by_id:
                cited.add(rid); marks.append(in_text(by_id[rid], public))
            else:
                missing.append((i + 1, rid))
        cards.append({"index": i + 1, "cites": marks})
    listed = sorted({r for r in (reference(s, public) for s in doc.get("sources", [])) if r}, key=lambda r: re.sub(r"[^a-z0-9 ]", "", r.lower()))
    return {"cards": cards, "references": listed, "confidential": sum(s.get("privacy") == "private" for s in doc.get("sources", [])) if public else 0,
            "uncited": [s["title"] or s["id"] for s in doc.get("sources", []) if s["id"] not in cited], "missing": missing}
