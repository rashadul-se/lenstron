"""The photo-journalism album: what is recorded about each photo and about the album, the milestones, and the link board.

The milestones follow the working order of an investigation (scope, collect, code, cross-reference, verify, review), grouped into the report's three passes:
    Pass 1   scope the mission, collect the photos, label and code them (event, people, colour caption)
    Pass 2   provenance and rights for each photo, then link the photos on the board
    Pass 3   verify each photo, then conclude: findings, connection, audiences, confidence, and carry the findings into the report"""
from __future__ import annotations

from dfot_common import report_choices as rc

from ..mapping import photoboard
from .policy import PolicyError

COMPUTED = ("palette", "tone", "lean", "harmony", "suggested", "taken", "had_gps", "size")


def _s(v, cap: int, name: str) -> str:
    v = "" if v is None else str(v).replace("\x00", "").strip()
    if len(v) > cap:
        raise PolicyError(f"{name} is too long (limit {cap} characters)")
    return v


def _pick(v, allowed: tuple, name: str) -> str:
    v = _s(v, 120, name)
    if v and v not in allowed:
        raise PolicyError(f"choose {name} from the list")
    return v


def clean_photo(raw: dict, old: dict | None = None) -> dict:
    old = old or {}
    people = [p for p in (_s(x, 60, "a name") for x in (raw.get("people") if isinstance(raw.get("people"), list) else str(raw.get("people") or "").replace(",", "\n").split("\n"))) if p]
    if len(people) > 8:
        raise PolicyError("name at most eight people per photo")
    out = {"label": _s(raw.get("label"), 80, "the label"), "event": _s(raw.get("event"), 120, "the event"), "purpose": _pick(raw.get("purpose"), rc.PHOTO_PURPOSES, "a purpose"),
           "people": people, "no_people": bool(raw.get("no_people")), "caption": _s(raw.get("caption"), 240, "the caption"),
           "publisher_kind": _pick(raw.get("publisher_kind"), rc.PUBLISHER_KINDS, "a publisher type"), "publisher_name": _s(raw.get("publisher_name"), 120, "the publisher"),
           "rights": _pick(raw.get("rights"), rc.RIGHTS, "a rights status"), "tier": _pick(raw.get("tier"), rc.SOURCE_TIERS, "a source tier"), "claim": _pick(raw.get("claim"), rc.CLAIM_TYPES, "a claim type"),
           "verification": _pick(raw.get("verification"), rc.VERIFICATION, "a verification status") or rc.VERIFICATION[0], "coi": _pick(raw.get("coi"), rc.COI_FLAGS, "a stake flag") or rc.COI_FLAGS[2]}
    out.update({k: old.get(k) for k in COMPUTED if k in old})
    return out


def clean_info(raw: dict, old: dict | None = None) -> dict:
    old = old or {}
    custom = [c for c in (_s(x, 60, "an audience") for x in old.get("custom_audiences", [])) if c]
    picked = raw.get("audiences") if isinstance(raw.get("audiences"), list) else []
    chosen = []
    for a in (_s(x, 60, "an audience") for x in picked):
        if a and a not in rc.AUDIENCES and a not in custom:
            if len(custom) >= 20:
                raise PolicyError("too many audiences of your own")
            custom.append(a)
        if a and a not in chosen:
            chosen.append(a)
    if len(chosen) > 12:
        raise PolicyError("choose at most twelve audiences")
    return {"mission": _s(raw.get("mission"), 400, "the mission"), "key_findings": _s(raw.get("key_findings"), 2000, "the key findings"), "connection": _s(raw.get("connection"), 1000, "the connection"),
            "missing_voices": _s(raw.get("missing_voices"), 600, "the missing voices"), "audiences": chosen, "custom_audiences": custom, "confidence": _pick(raw.get("confidence"), rc.CONFIDENCE, "a confidence level"),
            "no_links": bool(raw.get("no_links")), "carried": bool(old.get("carried"))}


def milestones(photos: list, info: dict, board: dict) -> dict:
    filled = lambda p, *keys: all(p.get(k) for k in keys)  # noqa: E731
    n = len(photos)
    items = [
        (1, "scope", "Scope: the mission is written", len(info.get("mission", "")) >= 20, "Say what the photos are meant to show and why."),
        (1, "collect", "Collect: at least one photo, at most five", 1 <= n <= rc.PHOTO_LIMIT, "Add photos to the album."),
        (1, "label", "Code: every photo has a label, an event and a purpose", n > 0 and all(filled(p, "label", "event", "purpose") for p in photos), "Label each photo and say what event it shows."),
        (1, "people", "Code: people named (or marked none) and a caption kept", n > 0 and all((p.get("people") or p.get("no_people")) and p.get("caption") for p in photos), "List who is in each photo, or tick no identifiable people."),
        (2, "provenance", "Provenance: publisher, rights and source tier for each photo", n > 0 and all(filled(p, "publisher_kind", "rights", "tier") for p in photos), "Say who published each photo and whether you may use it."),
        (2, "links", "Cross-reference: the board has a string, or you noted there is none", bool(board["strings"]) or bool(info.get("no_links")), "Name a shared person, event or publisher, or tick that nothing connects."),
        (3, "verify", "Verify: every photo checked, and what kind of claim it supports", n > 0 and all(p.get("verification") != rc.VERIFICATION[0] and p.get("claim") for p in photos), "Check each photo with an independent source."),
        (3, "conclude", "Conclude: findings, connection, audiences and confidence", len(info.get("key_findings", "")) >= 40 and len(info.get("connection", "")) >= 20 and bool(info.get("audiences")) and bool(info.get("confidence")), "Write what the photos show together."),
        (3, "carry", "Report: the findings are carried into the report", bool(info.get("carried")), "Use the button to add the findings to the report text."),
    ]
    rows = [{"pass": a, "key": k, "label": label, "done": bool(done), "hint": hint} for a, k, label, done, hint in items]
    return {"items": rows, "done": sum(r["done"] for r in rows), "total": len(rows)}


def summary(photos: list, info: dict) -> str:
    """The album's findings as plain text for the report. Photos themselves never leave the album."""
    idx = photoboard.people_index(photos)
    people = ", ".join(f"{e['name']} ({len(e['photos'])} photo{'s' if len(e['photos']) != 1 else ''})" for e in sorted(idx.values(), key=lambda e: -len(e["photos"])))
    lines = [f"Photo journalism notes (an album of {len(photos)} photo{'s' if len(photos) != 1 else ''}, confidence {info.get('confidence') or 'not stated'}).", f"Mission: {info.get('mission', '')}", f"Key findings: {info.get('key_findings', '')}"]
    if people:
        lines.append(f"Key people: {people}.")
    if info.get("connection"):
        lines.append(f"Connection: {info['connection']}")
    if info.get("audiences"):
        lines.append(f"Possible audiences: {', '.join(info['audiences'])}.")
    if info.get("missing_voices"):
        lines.append(f"Missing voices: {info['missing_voices']}")
    lines += [f"Photo {i}: {p['label']} ({p.get('publisher_name') or p.get('publisher_kind') or 'publisher unknown'}; {p.get('rights') or 'rights not stated'})." for i, p in enumerate(photos, 1)]
    return "\n".join(lines)
