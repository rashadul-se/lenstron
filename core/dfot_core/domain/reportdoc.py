"""The investigation report document (version 2): one JSON-able structure that is committed, diffed and merged.

    Basics        title, sponsor, key image, key text, key wave
    First pass    sources (kind, privacy mode, Likert strength), evidence cards, summary, finding, validity, overall strength
    Second pass   competitors, compare and contrast lists, and the rewritten report text (body)
    Third pass    impact, mass media, crisis, criminology and penology perspectives, and a summary
    Conclusion    story-map settings, propositions, argument forms, reasoning and validity, evidence, scope, images, sound, video
    Submission    payout and focused-group poll requests
Every dropdown has a starting list plus the reporter's own additions (kept in `custom`)."""
from __future__ import annotations

import hashlib
import re
import secrets

from dfot_common import report_choices as rc

from .policy import PolicyError

SOURCE_KINDS = tuple(k for k, _ in rc.SOURCE_KINDS)
PRIVACY = tuple(k for k, _ in rc.PRIVACY_MODES)
MAP_MODES = tuple(k for k, _ in rc.MAP_MODES)
MEDIA_KINDS = tuple(k for k, _ in rc.MEDIA_URL_KINDS)
LISTS = {"competitors": rc.COMPETITORS, "compare": rc.COMPARE_ITEMS, "contrast": rc.CONTRAST_ITEMS, "impact": rc.IMPACT_PERSPECTIVES, "media_theory": rc.MEDIA_THEORIES,
         "crisis_theory": rc.CRISIS_THEORIES, "crim_theory": rc.CRIM_THEORIES, "arg_forms": rc.ARGUMENT_FORMS, "reasoning": rc.REASONING_TYPES, "validity": rc.VALIDITY_TYPES}
LIMITS = {"title": 160, "key_text": 800, "body": 50_000, "sponsor": 120, "cards": 30, "sources": 40, "list": 40, "line": 300, "long": 4000, "pick": 80, "custom": 30}
ID = re.compile(r"^[a-z0-9]{4,12}$")
SYSTEMS = ("lukasiewicz", "godel")


def new_id() -> str:
    return secrets.token_hex(4)


def blank_source() -> dict:
    return {"id": new_id(), "kind": "book", "privacy": "public", "title": "", "author": "", "year": "", "container": "", "detail": "", "url": "", "accessed": "", "note": "", "strength": 0}


def blank_card() -> dict:
    return {"title": "", "category": "", "url": "", "evidence": "", "findings": [], "summary": "", "refs": []}


def blank(title: str = "", section: str = rc.GLOBE) -> dict:
    return {"v": 2, "title": title, "section": section, "sponsor": "", "sponsored_amount": 0, "key_image": "", "key_text": "", "key_wave": "", "body": "", "location": "",
            "sources": [], "cards": [blank_card()],
            "first": {"summary": "", "finding": "", "validity": "", "strength": 0},
            "second": {"competitors": [], "compare": [], "contrast": [], "notes": ""},
            "third": {"impact": [], "media_theory": [], "crisis_theory": [], "crim_theory": [], "summary": ""},
            "conclusion": {"map_mode": "weight", "map_words": [], "propositions": [], "argument_types": [], "arg_forms": [], "reasoning": "", "fuzzy_system": "lukasiewicz",
                           "degrees": [], "validity": "", "formal_premises": [], "formal_conclusion": "", "scope": "Full report", "evidence": [], "support": [], "media_urls": []},
            "custom": {k: [] for k in LISTS},
            "requests": {"payout": 0, "poll_question": "", "poll_options": [], "focus_group": []},
            "progress": {"first": False, "second": False, "third": False, "conclusion": False}}


def _s(v, cap: int, name: str) -> str:
    v = "" if v is None else str(v).replace("\x00", "").strip()
    if len(v) > cap:
        raise PolicyError(f"{name} is too long (limit {cap} characters)")
    return v


def _lines(v, name: str, cap: int = LIMITS["line"], most: int = LIMITS["list"]) -> list:
    items = v if isinstance(v, list) else str(v or "").replace("\r", "").split("\n")
    out = [i for i in (_s(x, cap, name) for x in items) if i]
    if len(out) > most:
        raise PolicyError(f"{name} has too many lines (limit {most})")
    return out


def _money(v, name: str) -> int:
    try:
        n = int(v or 0)
    except (TypeError, ValueError):
        raise PolicyError(f"{name} must be a whole number of cents") from None
    if not 0 <= n < 10**11:
        raise PolicyError(f"{name} must be zero or a positive amount")
    return n


def _likert(v, name: str) -> int:
    try:
        n = int(v or 0)
    except (TypeError, ValueError):
        raise PolicyError(f"{name} must be 1 to 5") from None
    if not 0 <= n <= 5:
        raise PolicyError(f"{name} must be 1 to 5")
    return n


def _url(v, name: str) -> str:
    v = _s(v, 500, name)
    if v and not re.match(r"^https?://\S+$", v):
        raise PolicyError(f"{name} must start with http:// or https://")
    return v


def clean(raw: dict, sections: tuple, media_ids: set | None = None, legacy=None) -> dict:
    """Validates and normalises a document. Unknown keys are dropped; over-long or malformed values are refused, never cut."""
    if not isinstance(raw, dict):
        raise PolicyError("the report must be a document")
    raw = upgrade(raw)
    L, d = LIMITS, blank()
    d["title"] = _s(raw.get("title"), L["title"], "title")
    sec = (legacy or (lambda x: x))(raw.get("section") or rc.GLOBE)
    if sec not in sections:
        raise PolicyError("unknown section")
    d["section"] = sec
    d["sponsor"] = _s(raw.get("sponsor"), L["sponsor"], "sponsor")
    d["sponsored_amount"] = _money(raw.get("sponsored_amount"), "sponsored amount")
    d["key_text"] = _s(raw.get("key_text"), L["key_text"], "key text")
    d["body"] = _s(raw.get("body"), L["body"], "report text")
    d["location"] = _s(raw.get("location"), 120, "location")
    for key in ("key_image", "key_wave"):
        v = _s(raw.get(key), 40, key.replace("_", " "))
        if v and media_ids is not None and v not in media_ids:
            raise PolicyError(f"the {key.replace('_', ' ')} file does not belong to this report")
        d[key] = v
    # ---- custom dropdown additions, then every selection (a selection that is not in a starting list is kept as the reporter's own addition)
    custom_in = raw.get("custom") if isinstance(raw.get("custom"), dict) else {}
    custom = {k: [x for x in _lines(custom_in.get(k), f"your own {k} options", L["pick"], L["custom"]) if x not in LISTS[k]] for k in LISTS}

    def pick(v, key, many=True):
        items = v if isinstance(v, list) else ([v] if v else [])
        items = [i for i in (_s(x, L["pick"], key) for x in items) if i]
        if not many and len(items) > 1:
            raise PolicyError(f"choose one {key}")
        for i in items:
            if i not in LISTS[key] and i not in custom[key]:
                if len(custom[key]) >= L["custom"]:
                    raise PolicyError(f"too many of your own {key} options (limit {L['custom']})")
                custom[key].append(i)
        order = list(LISTS[key]) + custom[key]
        items = [i for i in order if i in items]
        return items if many else (items[0] if items else "")
    # ---- first pass
    srcs, seen = [], set()
    if not isinstance(raw.get("sources") or [], list) or len(raw.get("sources") or []) > L["sources"]:
        raise PolicyError(f"a report can have at most {L['sources']} sources")
    for i, s in enumerate(raw.get("sources") or [], 1):
        s = s if isinstance(s, dict) else {}
        sid = _s(s.get("id"), 12, "source id") or new_id()
        if not ID.match(sid) or sid in seen:
            sid = new_id()
        seen.add(sid)
        kind, privacy = s.get("kind") or "book", s.get("privacy") or "public"
        if kind not in SOURCE_KINDS or privacy not in PRIVACY:
            raise PolicyError(f"source {i}: choose a kind and a privacy mode from the lists")
        srcs.append({"id": sid, "kind": kind, "privacy": privacy, "title": _s(s.get("title"), 200, f"source {i} title"), "author": _s(s.get("author"), 200, f"source {i} author"),
                     "year": _s(s.get("year"), 24, f"source {i} year"), "container": _s(s.get("container"), 200, f"source {i} publisher or journal"),
                     "detail": _s(s.get("detail"), 100, f"source {i} detail"), "url": _url(s.get("url"), f"source {i} link"), "accessed": _s(s.get("accessed"), 24, f"source {i} date accessed"),
                     "note": _s(s.get("note"), 500, f"source {i} note"), "strength": _likert(s.get("strength"), f"source {i} strength")})
    d["sources"] = srcs
    cards = raw.get("cards") or []
    if not isinstance(cards, list) or len(cards) > L["cards"]:
        raise PolicyError(f"a report can have at most {L['cards']} cards")
    d["cards"] = []
    for i, c in enumerate(cards, 1):
        c = c if isinstance(c, dict) else {}
        cat = _s(c.get("category"), 60, f"card {i} category")
        if cat and cat not in rc.EVIDENCE_CATEGORIES:
            raise PolicyError(f"card {i}: unknown evidence category")
        findings = _lines(c.get("findings"), f"card {i} findings")
        if len(findings) > 3:
            raise PolicyError(f"card {i}: at most three findings")
        refs = [r for r in _lines(c.get("refs"), f"card {i} sources", 12) if r in seen]
        d["cards"].append({"title": _s(c.get("title"), 160, f"card {i} title"), "category": cat, "url": _url(c.get("url"), f"card {i} link"),
                           "evidence": _s(c.get("evidence"), L["long"], f"card {i} evidence summary"), "findings": findings, "summary": _s(c.get("summary"), L["long"], f"card {i} summary"), "refs": refs})
    f1 = raw.get("first") or {}
    d["first"] = {"summary": _s(f1.get("summary"), L["long"], "first-pass summary"), "finding": _s(f1.get("finding"), L["body"], "first-pass finding"),
                  "validity": _s(f1.get("validity"), 60, "validity"), "strength": _likert(f1.get("strength"), "overall strength")}
    if d["first"]["validity"] and d["first"]["validity"] not in rc.FINDING_VALIDITY:
        raise PolicyError("unknown validity")
    # ---- second and third pass
    s2, s3 = raw.get("second") or {}, raw.get("third") or {}
    d["second"] = {"competitors": pick(s2.get("competitors"), "competitors"), "compare": pick(s2.get("compare"), "compare"), "contrast": pick(s2.get("contrast"), "contrast"),
                   "notes": _s(s2.get("notes"), L["long"], "competitor notes")}
    d["third"] = {"impact": pick(s3.get("impact"), "impact"), "media_theory": pick(s3.get("media_theory"), "media_theory"), "crisis_theory": pick(s3.get("crisis_theory"), "crisis_theory"),
                  "crim_theory": pick(s3.get("crim_theory"), "crim_theory"), "summary": _s(s3.get("summary"), L["long"], "third-pass summary")}
    # ---- conclusion
    cn, c2 = raw.get("conclusion") or {}, d["conclusion"]
    c2["map_mode"] = cn.get("map_mode") or "weight"
    if c2["map_mode"] not in MAP_MODES:
        raise PolicyError("unknown map mode")
    c2["map_words"] = [w[:40] for w in _lines(cn.get("map_words"), "map words", 40, 30)]
    c2["propositions"] = _lines(cn.get("propositions"), "propositions", 500)
    c2["argument_types"] = [a for a in _lines(cn.get("argument_types"), "argument types", 60) if a in rc.ARGUMENT_TYPES]
    c2["arg_forms"] = pick(cn.get("arg_forms"), "arg_forms")
    c2["reasoning"] = pick(cn.get("reasoning"), "reasoning", many=False)
    c2["validity"] = pick(cn.get("validity"), "validity", many=False)
    c2["fuzzy_system"] = cn.get("fuzzy_system") if cn.get("fuzzy_system") in SYSTEMS else "lukasiewicz"
    c2["degrees"] = _lines(cn.get("degrees"), "degrees of truth", 60, 12)
    c2["formal_premises"] = _lines(cn.get("formal_premises"), "formal premises")
    c2["formal_conclusion"] = _s(cn.get("formal_conclusion"), L["line"], "formal conclusion")
    c2["scope"] = cn.get("scope") or "Full report"
    if c2["scope"] not in rc.FORMS:
        raise PolicyError("choose statements or full report")
    c2["evidence"] = _lines(cn.get("evidence"), "evidence", 500)
    support = _lines(cn.get("support"), "support", 40, 12)
    if media_ids is not None and any(s not in media_ids for s in support):
        raise PolicyError("a support file does not belong to this report")
    c2["support"] = support
    urls = cn.get("media_urls") or []
    if not isinstance(urls, list) or len(urls) > 12:
        raise PolicyError("at most 12 media links")
    for m in urls:
        m = m if isinstance(m, dict) else {}
        if m.get("url") or m.get("caption"):
            if m.get("kind") not in MEDIA_KINDS or not m.get("url"):
                raise PolicyError("each media link needs a kind and an https address")
            c2["media_urls"].append({"kind": m["kind"], "url": _url(m["url"], "media link"), "caption": _s(m.get("caption"), 200, "media caption")})
    d["custom"] = custom
    rq = raw.get("requests") or {}
    d["requests"]["payout"] = _money(rq.get("payout"), "payout")
    d["requests"]["poll_question"] = _s(rq.get("poll_question"), 200, "poll question")
    d["requests"]["poll_options"] = _lines(rq.get("poll_options"), "poll options", 80, 6)
    if d["requests"]["poll_question"] and not 2 <= len(d["requests"]["poll_options"]) <= 6:
        raise PolicyError("a focused-group poll needs 2 to 6 options")
    d["requests"]["focus_group"] = _lines(rq.get("focus_group"), "focused group", 120)
    pr = raw.get("progress") if isinstance(raw.get("progress"), dict) else {}
    d["progress"] = {k: bool(pr.get(k)) for k in d["progress"]}
    return d


def upgrade(doc: dict) -> dict:
    """Opens a version-1 report (cards with source lines, a single 'defence' block) as a version-2 report. Version-2 documents pass through."""
    if not isinstance(doc, dict) or doc.get("v") == 2 or "defence" not in doc:      # only version 1 had a "defence" block
        return doc
    d = blank(doc.get("title", ""), doc.get("section", rc.GLOBE))
    for k in ("sponsor", "sponsored_amount", "key_image", "key_text", "key_wave", "body", "requests"):
        if k in doc:
            d[k] = doc[k]
    kinds = {"textbooks": "book", "field": "field", "corporate": "corporate", "industry": "industry"}
    srcs, cards = [], []
    for ci, c in enumerate(doc.get("cards", [])):
        refs = []
        for k, kind in kinds.items():
            for n, line in enumerate(c.get(k, [])):
                s = {**blank_source(), "id": "u" + hashlib.sha256(f"{ci}:{k}:{n}:{line}".encode()).hexdigest()[:7], "kind": kind, "title": line, "strength": 3}
                srcs.append(s); refs.append(s["id"])
        cards.append({**blank_card(), **{k: c.get(k, "") for k in ("title", "category", "url", "evidence", "summary")}, "findings": c.get("findings", [])[:3], "refs": refs})
    d["sources"], d["cards"] = srcs[:LIMITS["sources"]], cards or [blank_card()]
    df, cn = doc.get("defence", {}), doc.get("conclusion", {})
    d["first"].update(summary=df.get("summary", ""), finding=df.get("sources", ""), strength=3 if df.get("strength") else 0)
    d["second"]["notes"] = "\n".join(x for x in (df.get("competitors", ""), df.get("contrast", "")) if x)
    d["third"].update(summary=df.get("impact", ""), media_theory=df.get("media_theory", []), crisis_theory=df.get("crisis_theory", []), crim_theory=df.get("crim_theory", []))
    for k in ("propositions", "argument_types", "validity", "formal_premises", "formal_conclusion", "evidence", "support"):
        if k in cn:
            d["conclusion"][k] = cn[k]
    d["conclusion"]["scope"] = cn.get("form", "Full report")
    d["conclusion"]["reasoning"] = "Truth table (classical logic)" if cn.get("formal_premises") else ""
    d["progress"] = {k: True for k in d["progress"]}              # an old report was already complete when it was written
    return d


def full_text(d: dict) -> str:
    """All the words the report says, for analysis."""
    parts = [d.get("title", ""), d.get("key_text", ""), d.get("body", ""), d.get("first", {}).get("finding", ""), d.get("first", {}).get("summary", "")]
    for c in d.get("cards", []):
        parts += [c["title"], c["evidence"], c["summary"], *c["findings"]]
    parts += [d.get("third", {}).get("summary", ""), *d.get("conclusion", {}).get("propositions", [])]
    return "\n".join(p for p in parts if p)


def article_text(d: dict) -> str:
    """The words that would be published: the report text (or, for statements only, the propositions)."""
    return d.get("body", "") if d["conclusion"]["scope"] == "Full report" else "\n".join(d["conclusion"]["propositions"])
