"""The report document: the sketch's three parts as one JSON-able structure that is committed, diffed and merged.

A  Develop report      title, sponsored amount estimate, key image, key text, key wave (audio/video), report text
B  Chartered accountability   cards: evidence (category, link, summary), sources (text books, field, corporate, industry), findings, summary
C  Defending the report       three passes, then the conclusion (propositions, argument type, validity, evidence, support) and requests"""
from __future__ import annotations

import re

from .policy import PolicyError

from dfot_common.report_choices import (ARGUMENT_TYPES, CRIM_THEORIES, CRISIS_THEORIES, EVIDENCE_CATEGORIES, FORMS, MEDIA_THEORIES,  # noqa: F401
                                         VALIDITY_TYPES)

SOURCE_KINDS = ("textbooks", "field", "corporate", "industry")
LIMITS = {"title": 160, "key_text": 800, "body": 50_000, "sponsor": 120, "cards": 30, "list": 40, "line": 300, "long": 4000}


def _s(v, cap: int, name: str) -> str:
    v = "" if v is None else str(v).replace("\x00", "").strip()
    if len(v) > cap:
        raise PolicyError(f"{name} is too long (limit {cap} characters)")
    return v


def _lines(v, name: str, cap: int = LIMITS["line"]) -> list:
    items = v if isinstance(v, list) else str(v or "").replace("\r", "").split("\n")
    out = [_s(i, cap, name) for i in items]
    out = [i for i in out if i]
    if len(out) > LIMITS["list"]:
        raise PolicyError(f"{name} has too many lines (limit {LIMITS['list']})")
    return out


def _pick(v, allowed, name: str) -> list:
    items = v if isinstance(v, list) else [v] if v else []
    bad = [i for i in items if i not in allowed]
    if bad:
        raise PolicyError(f"unknown {name}")
    return [i for i in allowed if i in items]


def _money(v, name: str) -> int:
    try:
        n = int(v or 0)
    except (TypeError, ValueError):
        raise PolicyError(f"{name} must be a whole number of cents") from None
    if not 0 <= n < 10**11:
        raise PolicyError(f"{name} must be zero or a positive amount")
    return n


def blank_card() -> dict:
    return {"title": "", "category": "", "url": "", "evidence": "", "textbooks": [], "field": [], "corporate": [], "industry": [], "findings": [], "summary": ""}


def blank(title: str = "", section: str = "National") -> dict:
    return {"title": title, "section": section, "sponsor": "", "sponsored_amount": 0, "key_image": "", "key_text": "", "key_wave": "", "body": "",
            "cards": [blank_card()],
            "defence": {"summary": "", "sources": "", "strength": "", "competitors": "", "contrast": "", "impact": "",
                        "media_theory": [], "crisis_theory": [], "crim_theory": []},
            "conclusion": {"propositions": [], "argument_types": [], "validity": "", "form": "Full report", "evidence": [], "support": [],
                           "formal_premises": [], "formal_conclusion": ""},
            "requests": {"payout": 0, "poll_question": "", "poll_options": [], "focus_group": []}}


def clean(raw: dict, sections: tuple, media_ids: set | None = None) -> dict:
    """Validates and normalises a document. Unknown keys are dropped; over-long or malformed values are refused, never cut."""
    if not isinstance(raw, dict):
        raise PolicyError("the report must be a document")
    L, d = LIMITS, blank()
    d["title"] = _s(raw.get("title"), L["title"], "title")
    sec = raw.get("section") or "National"
    if sec not in sections:
        raise PolicyError("unknown section")
    d["section"] = sec
    d["sponsor"] = _s(raw.get("sponsor"), L["sponsor"], "sponsor")
    d["sponsored_amount"] = _money(raw.get("sponsored_amount"), "sponsored amount")
    d["key_text"] = _s(raw.get("key_text"), L["key_text"], "key text")
    d["body"] = _s(raw.get("body"), L["body"], "report text")
    for key in ("key_image", "key_wave"):
        v = _s(raw.get(key), 40, key.replace("_", " "))
        if v and media_ids is not None and v not in media_ids:
            raise PolicyError(f"the {key.replace('_', ' ')} file does not belong to this report")
        d[key] = v
    cards = raw.get("cards") or []
    if not isinstance(cards, list) or len(cards) > L["cards"]:
        raise PolicyError(f"a report can have at most {L['cards']} cards")
    d["cards"] = []
    for i, c in enumerate(cards, 1):
        c = c if isinstance(c, dict) else {}
        url = _s(c.get("url"), 500, f"card {i} link")
        if url and not re.match(r"^https?://\S+$", url):
            raise PolicyError(f"card {i}: the link must start with http:// or https://")
        cat = _s(c.get("category"), 60, f"card {i} category")
        if cat and cat not in EVIDENCE_CATEGORIES:
            raise PolicyError(f"card {i}: unknown evidence category")
        card = {"title": _s(c.get("title"), 160, f"card {i} title"), "category": cat, "url": url, "evidence": _s(c.get("evidence"), L["long"], f"card {i} evidence summary"),
                "findings": _lines(c.get("findings"), f"card {i} findings"), "summary": _s(c.get("summary"), L["long"], f"card {i} summary")}
        for k in SOURCE_KINDS:
            card[k] = _lines(c.get(k), f"card {i} {k}")
        d["cards"].append(card)
    df = raw.get("defence") or {}
    for k in ("summary", "sources", "strength", "competitors", "contrast", "impact"):
        d["defence"][k] = _s(df.get(k), L["long"], k)
    d["defence"]["media_theory"] = _pick(df.get("media_theory"), MEDIA_THEORIES, "media theory")
    d["defence"]["crisis_theory"] = _pick(df.get("crisis_theory"), CRISIS_THEORIES, "crisis theory")
    d["defence"]["crim_theory"] = _pick(df.get("crim_theory"), CRIM_THEORIES, "criminology or penology theory")
    cn = raw.get("conclusion") or {}
    c2 = d["conclusion"]
    c2["propositions"] = _lines(cn.get("propositions"), "propositions", 500)
    c2["argument_types"] = _pick(cn.get("argument_types"), ARGUMENT_TYPES, "argument type")
    c2["validity"] = _s(cn.get("validity"), 60, "validity")
    if c2["validity"] and c2["validity"] not in VALIDITY_TYPES:
        raise PolicyError("unknown validity type")
    c2["form"] = cn.get("form") or "Full report"
    if c2["form"] not in FORMS:
        raise PolicyError("choose statements or full report")
    c2["evidence"] = _lines(cn.get("evidence"), "evidence", 500)
    support = _lines(cn.get("support"), "support")
    if media_ids is not None and any(s not in media_ids for s in support):
        raise PolicyError("a support file does not belong to this report")
    c2["support"] = support
    c2["formal_premises"] = _lines(cn.get("formal_premises"), "formal premises")
    c2["formal_conclusion"] = _s(cn.get("formal_conclusion"), L["line"], "formal conclusion")
    rq = raw.get("requests") or {}
    d["requests"]["payout"] = _money(rq.get("payout"), "payout")
    d["requests"]["poll_question"] = _s(rq.get("poll_question"), 200, "poll question")
    d["requests"]["poll_options"] = [o[:80] for o in _lines(rq.get("poll_options"), "poll options", 80)]
    if d["requests"]["poll_question"] and not 2 <= len(d["requests"]["poll_options"]) <= 6:
        raise PolicyError("a community poll needs 2 to 6 options")
    d["requests"]["focus_group"] = _lines(rq.get("focus_group"), "focus group", 120)
    return d


def full_text(d: dict) -> str:
    """All the words the report says, for analysis."""
    parts = [d.get("title", ""), d.get("key_text", ""), d.get("body", "")]
    for c in d.get("cards", []):
        parts += [c["title"], c["evidence"], c["summary"], *c["findings"]]
    df, cn = d.get("defence", {}), d.get("conclusion", {})
    parts += [df.get("summary", ""), df.get("strength", ""), df.get("impact", ""), *cn.get("propositions", [])]
    return "\n".join(p for p in parts if p)


def problems_for_submission(d: dict) -> list:
    """What is still missing before a report can go to the editors."""
    out = []
    if len(d["title"]) < 5:
        out.append("Add a title (at least 5 characters).")
    if len(d["key_text"]) + len(d["body"]) < 80:
        out.append("Write the key text or report text (at least 80 characters).")
    ok = [c for c in d["cards"] if c["evidence"] and (c["url"] or c["category"])]
    if not ok:
        out.append("Add at least one accountability card with evidence and either a category or a link.")
    if not d["defence"]["summary"]:
        out.append("Fill in the first pass: summary of the defence.")
    if not d["conclusion"]["propositions"]:
        out.append("List at least one proposition in the conclusion.")
    if d["sponsored_amount"] and not d["sponsor"]:
        out.append("Name the sponsor: sponsored reports must be disclosed.")
    return out
