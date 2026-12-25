"""The Decision tab: an editor checks a submitted report (sources, legal affairs, label, theory, mass reporting and risk), then
publishes it as an article, asks the reporter for changes, or rejects it. The finished report is archived with an impression score."""
from __future__ import annotations

import os
import re
import secrets

from .domain import citations, reasoning, reportdoc, stages
from .domain.policy import Policy, PolicyError
from .domain.risk import BANDS, RiskScorer
from .investigator import Investigator
from .report_service import ReportService, now
from dfot_common import markup
from dfot_common import report_choices as rc

LEGAL_ITEMS = (("defamation", "Defamation: allegations rest on documents and the people named were offered a right of reply"),
               ("privacy", "Privacy: personal data and private lives are protected"),
               ("contempt", "Contempt and sub judice: nothing prejudges a case before a court"),
               ("copyright", "Copyright: permission or fair credit for text, images, audio and video"),
               ("minors", "Minors and victims cannot be identified"),
               ("disclosure", "Sponsorship and conflicts of interest are disclosed"))
LABELS = ("Report", "Analysis", "Investigation", "Opinion", "Explainer", "Sponsored report")
VERDICTS = ("verified", "partly", "unverified", "disputed")
CHANNELS = {"email": "Email", "text": "Text message", "call": "Caller list", "letter": "Letter or guest invitation"}
STATUSES = ("pending", "sent", "confirmed", "partly", "denied", "no_response")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,200}\.[^@\s]{2,}$")
PHONE = re.compile(r"^\+?[0-9 ()-]{6,24}$")
DEWEY = re.compile(r"^\d{3}(\.\d{1,6})?$")
STREAM_KEYS = tuple(k for k, _ in rc.STREAMS)


class DecisionService:
    def __init__(self, reports: ReportService, news, policy: Policy | None = None, risk_max: int = 50, lean_lexicon: str = ""):
        self._r, self._news, self._policy, self._risk_max = reports, news, policy or Policy(), risk_max
        self._risk, self._inv = RiskScorer(), Investigator(news, lean_lexicon)
        self.on_decision = None                                  # the newsroom listens here: changes asked, rejected, published
        self.timing = None                                       # the newsroom's delay-against-history header
        self.publish_gate = None                                 # the newsroom's clock: publishing waits for pick time

    # ---------- helpers ----------
    def _desk_report(self, actor, rid, need_submitted=True) -> dict:
        self._r._need(actor, "decide")
        r = self._r.load(actor, rid)
        if need_submitted and r["state"] != "submitted":
            raise PolicyError(f"this report is {r['state']}, not waiting for a decision")
        if need_submitted and r["owner"] == actor["uid"] and actor["role"] != "admin":
            raise PermissionError("you wrote this report: another editor must decide it")
        return r

    @staticmethod
    def _desk(r) -> dict:
        d = r["meta"].get("desk") or {}
        return {"outreach": d.get("outreach", []), "card_verdicts": d.get("card_verdicts", {}), "legal": d.get("legal", {}), "legal_notes": d.get("legal_notes", ""),
                "label": d.get("label", ""), "theory_ok": bool(d.get("theory_ok")), "theory_notes": d.get("theory_notes", ""), "mass_notes": d.get("mass_notes", ""),
                "sources_ok": bool(d.get("sources_ok")), "rating": int(d.get("rating") or 0), "notes": d.get("notes", ""), "reviewer": d.get("reviewer", ""),
                "meta": {"dewey": "", "stream": "auto", "risk": None, "risk_reason": "", **(d.get("meta") or {})}, "sources": d.get("sources") or {},
                "byline": {"reporters": [], "extra": "", "desk": "", **(d.get("byline") or {})}}

    def _submitted(self, r) -> tuple:
        sub = (r["meta"].get("submissions") or [None])[-1]
        if not sub:
            raise PolicyError("this report was never submitted")
        return sub, self._r.gw.commit(r["id"], sub["hash"])["doc"]

    @staticmethod
    def _usable(doc) -> list:
        return [(i, c) for i, c in enumerate(doc["cards"]) if c["evidence"] and (c["url"] or c["category"] or c["refs"])]

    def draft_message(self, doc: dict, o: dict) -> str:
        site = os.getenv("SITE_NAME", "Daily Flaws of Tomorrow")
        what = o["purpose"] or "a claim in a report we are preparing"
        if o["channel"] == "text":
            return f"{site}: we are checking {what[:160]}. Can you confirm or correct it today? Reply with YES, NO or call us."
        if o["channel"] == "call":
            return f"Call script: introduce yourself from {site}, say we are verifying: {what}. Ask who they are, how they know, and if we may quote them. Note the answer."
        greeting = f"Dear {o['name']}," if o["name"] else "Dear sir or madam,"
        kind = "invitation to a discussion" if o["channel"] == "letter" else "request to confirm a fact"
        return (f"{greeting}\n\n{site} is preparing a report titled \"{doc['title']}\". This is a {kind}.\n\nWe would like to check: {what}\n\n"
                "Please reply with what you can confirm, what is wrong, and whether we may name you. If the report mentions you or your organisation, "
                "this is also your chance to reply before publication.\n\nThank you,\nThe editors")

    # ---------- the queue and the review pack ----------
    def queue(self, actor: dict) -> list:
        self._r._need(actor, "decide")
        out = []
        for i in self._r.list(actor, "desk"):
            r = self._r.gw.get(i["id"])
            sub = (r["meta"].get("submissions") or [{}])[-1]
            i.update(submitted=sub.get("at", ""), version=sub.get("n", 1), own=i["owner"] == actor["uid"])
            out.append(i)
        return out

    def pack(self, actor: dict, rid: str, override_reason: str = "") -> dict:
        r = self._desk_report(actor, rid, need_submitted=False)
        sub, doc = self._submitted(r)
        desk = self._desk(r)
        text = reportdoc.full_text(doc)
        risk = self._risk.score(doc, text, desk)
        integrity = self._r.verify(rid)
        try:
            auto = self._inv.run(f"{doc['title']}. {markup.to_plain(doc['key_text'] or doc['body'])}"[:7900])
        except PolicyError:
            auto = None
        res = reasoning.evaluate(doc["conclusion"])
        pack = {"id": rid, "state": r["state"], "owner": r["owner"], "owner_name": r["meta"].get("owner_name", ""), "doc": doc, "submission": sub, "history": r["meta"].get("submissions", []),
                "desk": desk, "risk": risk, "risk_max": self._risk_max, "integrity": integrity, "auto": auto, "record": self._r.record(actor, r["owner"]),
                "reasoning": res, "reasoning_verdict": reasoning.verdict(res), "archive": r["meta"].get("archive"),
                "auto_meta": self._auto_meta(doc), "streams": rc.STREAMS, "dewey_classes": rc.DEWEY_CLASSES, "desks": rc.DESKS, "staff_names": self._staff_names(r),
                "default_desk": f"{doc['section']} Desk", "refs": self._refs_edit(doc, desk), "matched": citations.match(doc, public=False),
                "focus_group": doc["requests"]["focus_group"], "legal_items": LEGAL_ITEMS, "labels": LABELS, "channels": CHANNELS, "statuses": STATUSES, "verdicts": VERDICTS,
                "usable": [i for i, _ in self._usable(doc)], "own": r["owner"] == actor["uid"], "can_override": actor["role"] == "admin",
                "article_slug": (r["meta"].get("archive") or {}).get("slug")}
        sub_vet = (r["meta"].get("vet") or {}).get(sub["hash"])
        pack["originality"] = {**sub_vet, "with": [{**w, "title": w["title"] if w["state"] not in ("draft", "") else "a draft by another reporter"} for w in sub_vet["with"]]} if sub_vet else None
        pack["outreach"] = [{**o, "draft": self.draft_message(doc, o)} for o in desk["outreach"]]
        pack["blockers"] = self.blockers(actor, r, doc, desk, risk, integrity, override_reason) if r["state"] == "submitted" else []
        pack["timing"] = self.timing(actor, rid, len(pack["blockers"]) + 1) if self.timing and r["state"] == "submitted" else None
        return pack

    # ---------- outreach: email, text, callers, guest letters ----------
    def outreach_add(self, actor, rid, channel, name, contact, purpose) -> str:
        r = self._desk_report(actor, rid)
        channel, name, contact, purpose = channel, str(name or "").strip()[:120], str(contact or "").strip()[:200], str(purpose or "").strip()[:500]
        if channel not in CHANNELS:
            raise PolicyError("choose email, text, caller or letter")
        if channel == "email" and not EMAIL.match(contact):
            raise PolicyError("enter a valid email address")
        if channel in ("text", "call") and not PHONE.match(contact):
            raise PolicyError("enter a phone number (digits, spaces, + ( ) -)")
        if channel == "letter" and not contact:
            contact = "to be arranged"
        if not name or len(purpose) < 5:
            raise PolicyError("enter who this is for and what you need to check (at least 5 characters)")
        desk = self._desk(r)
        if len(desk["outreach"]) >= 60:
            raise PolicyError("too many outreach entries")
        oid = secrets.token_hex(4)
        desk["outreach"].append({"id": oid, "channel": channel, "name": name, "contact": contact, "purpose": purpose, "status": "pending", "note": "", "at": now()})
        self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk})
        self._r._audit(actor, "decision.outreach", rid)
        return oid

    def outreach_update(self, actor, rid, oid, status="", note="", remove=False):
        r = self._desk_report(actor, rid)
        desk, found = self._desk(r), None
        for o in desk["outreach"]:
            if o["id"] == oid:
                found = o
        if not found:
            raise PolicyError("no such entry")
        if remove:
            desk["outreach"] = [o for o in desk["outreach"] if o["id"] != oid]
        else:
            if status not in STATUSES:
                raise PolicyError("unknown status")
            found["status"], found["note"] = status, str(note or "")[:500]
        self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk})
        self._r._audit(actor, "decision.outreach", rid)

    def focus_group_to_letters(self, actor, rid) -> int:
        r = self._desk_report(actor, rid)
        _, doc = self._submitted(r)
        have = {o["name"] for o in self._desk(r)["outreach"]}
        n = 0
        for name in doc["requests"]["focus_group"]:
            if name not in have:
                self.outreach_add(actor, rid, "letter", name, "", "Invitation to the focused-group discussion of this report"); n += 1
        return n

    # ---------- the editor's review ----------
    def review_save(self, actor, rid, data: dict) -> dict:
        r = self._desk_report(actor, rid)
        _, doc = self._submitted(r)
        desk = self._desk(r)
        usable = {str(i) for i, _ in self._usable(doc)}
        verdicts = {k: v for k, v in (data.get("card_verdicts") or {}).items() if k in usable and v in VERDICTS}
        legal = {k: v for k, v in (data.get("legal") or {}).items() if k in dict(LEGAL_ITEMS) and v in ("ok", "issue", "na")}
        label = data.get("label") or ""
        if label and label not in LABELS:
            raise PolicyError("unknown label")
        if doc["sponsored_amount"]:
            label = "Sponsored report"                       # sponsorship must always be labelled
        try:
            rating = int(data.get("rating") or 0)
        except (TypeError, ValueError):
            rating = 0
        if not 0 <= rating <= 5:
            raise PolicyError("the rating is 1 to 5")
        meta, sources, byline = self._meta_edits(r, doc, data)
        desk.update(meta=meta, sources=sources, byline=byline, card_verdicts=verdicts, legal=legal, label=label, rating=rating, sources_ok=bool(data.get("sources_ok")), theory_ok=bool(data.get("theory_ok")),
                    legal_notes=str(data.get("legal_notes", ""))[:2000], theory_notes=str(data.get("theory_notes", ""))[:2000],
                    mass_notes=str(data.get("mass_notes", ""))[:2000], notes=str(data.get("notes", ""))[:2000], reviewer=actor["name"])
        self._r._meta(r, desk=desk)
        self._r._audit(actor, "decision.review", rid)
        return desk

    def blockers(self, actor, r, doc, desk, risk, integrity, override_reason="") -> list:
        out = []
        if not integrity["ok"]:
            out.append("The history of this report fails its integrity check: do not publish.")
        if r["owner"] == actor["uid"] and actor["role"] != "admin":
            out.append("You wrote this report: another editor must decide it.")
        usable = self._usable(doc)
        verdicts = desk["card_verdicts"]
        for i, _ in usable:
            v = verdicts.get(str(i))
            if not v:
                out.append(f"Card {i + 1} has no verdict yet.")
            elif v == "disputed":
                out.append(f"Card {i + 1} is disputed: the reporter must fix or remove it.")
        if usable and not any(verdicts.get(str(i)) == "verified" for i, _ in usable):
            out.append("At least one evidence card must be verified.")
        if not desk["sources_ok"]:
            out.append("Confirm that the sources have been validated (outreach done or not needed).")
        for key, label in LEGAL_ITEMS:
            v = desk["legal"].get(key)
            out.append(f"Legal issue open: {label}." if v == "issue" else f"Legal check not done: {label}.") if v not in ("ok", "na") else None
        if desk["label"] not in LABELS:
            out.append("Choose the article label.")
        vet = (r["meta"].get("vet") or {}).get(((r["meta"].get("submissions") or [{}])[-1]).get("hash"))
        if vet and vet["tag"] == -1 and desk["legal"].get("copyright") not in ("ok", "na"):
            out.append(f"Originality vetting found {round(vet['overlap'] * 100)}% overlap with another report and no credit: confirm permission, or ask the reporter to remove it, then mark the copyright check OK.")
        if not desk["theory_ok"]:
            out.append("Confirm the theory check (media, crisis, criminology or penology).")
        if not 1 <= desk["rating"] <= 5:
            out.append("Give the report a rating from 1 to 5.")
        if risk["score"] > self._risk_max and not (actor["role"] == "admin" and len(override_reason.strip()) >= 20):
            out.append(f"Risk score {risk['score']} is above the limit of {self._risk_max}. Lower the risk, or an administrator can override with a written reason.")
        return out

    def impression(self, doc, desk, risk, rejected=False) -> dict:
        usable = self._usable(doc)
        v = desk["card_verdicts"]
        ver = sum(v.get(str(i)) == "verified" for i, _ in usable) + 0.5 * sum(v.get(str(i)) == "partly" for i, _ in usable)
        by_id = {x["id"]: x["kind"] for x in doc["sources"]}
        kinds = {c["category"] for _, c in usable if c["category"]} | {by_id[r] for _, c in usable for r in c["refs"] if r in by_id}
        out = [o for o in desk["outreach"] if o["status"] != "pending"]
        confirmed = sum(o["status"] == "confirmed" for o in out) + 0.5 * sum(o["status"] == "partly" for o in out)
        res = reasoning.evaluate(doc["conclusion"])
        arg = 5.0 if res.get("status") == "valid" or res.get("valid") is True else 0.0 if res.get("status") == "invalid" or res.get("valid") is False else 2.5
        parts = [("Evidence verified", 30 * ver / max(len(usable), 1)), ("Variety of sources", 15 * min(len(kinds), 4) / 4),
                 ("Sources answering outreach", 15 * (confirmed / len(out) if out else 0.5)), ("Editor rating", 20 * desk["rating"] / 5),
                 ("Low risk", 15 * (100 - risk["score"]) / 100), ("Argument form", arg)]
        total = round(sum(p for _, p in parts))
        return {"score": min(total, 40) if rejected else total, "parts": [{"name": n, "points": round(p, 1)} for n, p in parts]}

    # ---------- decisions ----------
    def decide(self, actor: dict, rid: str, action: str, notes: str = "", override_reason: str = "") -> dict:
        r = self._desk_report(actor, rid)
        sub, doc = self._submitted(r)
        desk = self._desk(r)
        notes = str(notes or "").strip()[:2000]
        desk["notes"] = notes or desk["notes"]
        if action == "changes":
            if len(notes) < 10:
                raise PolicyError("tell the reporter what to change (at least 10 characters)")
            self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk})
            self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "changes", "expect_state": ["submitted"]})
            self._r._audit(actor, "decision.changes", rid)
            if self.on_decision:
                self.on_decision(rid, "changes", notes, None, actor["uid"])
            return {"state": "changes"}
        text = reportdoc.full_text(doc)
        risk = self._risk.score(doc, text, desk)
        if action == "reject":
            if len(notes) < 10 or not 1 <= desk["rating"] <= 5:
                raise PolicyError("a rejection needs a rating and a reason of at least 10 characters")
            imp = self.impression(doc, desk, risk, rejected=True)
            self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk}, archive={"hash": sub["hash"], "at": now(), "impression": imp, "decision": "rejected", "by": actor["name"]})
            self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "rejected", "impression": imp["score"], "head": {**(r["head"] or {}), "decision": "rejected"}, "expect_state": ["submitted"]})
            self._r._audit(actor, "decision.reject", rid)
            if self.on_decision:
                self.on_decision(rid, "reject", notes, None, actor["uid"])
            return {"state": "rejected", "impression": imp["score"]}
        if action != "publish":
            raise PolicyError("unknown decision")
        if self.publish_gate:
            self.publish_gate()
        integrity = self._r.verify(rid)
        blockers = self.blockers(actor, r, doc, desk, risk, integrity, override_reason)
        if blockers:
            raise PolicyError("Cannot publish yet: " + " ".join(blockers))
        overridden = risk["score"] > self._risk_max
        self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "publishing", "expect_state": ["submitted"]})
        try:
            slug = self._publish(actor, r, doc, desk, risk)
        except Exception:
            self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "submitted"})
            raise
        imp = self.impression(doc, desk, risk)
        self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk}, archive={"slug": slug, "hash": sub["hash"], "at": now(), "impression": imp, "decision": "published",
                      "by": actor["name"], "risk": risk["score"], "override": override_reason.strip()[:300] if overridden else ""})
        self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "reviewed", "impression": imp["score"], "head": {**(r["head"] or {}), "slug": slug, "decision": "published"}})
        self._r._audit(actor, "decision.publish.override" if overridden else "decision.publish", rid)
        if self.on_decision:
            self.on_decision(rid, "publish", "", slug, actor["uid"])
        return {"state": "reviewed", "slug": slug, "impression": imp["score"]}

    # ---------- the published-article details the editors can adjust ----------
    def _auto_meta(self, doc) -> dict:
        text = markup.to_plain(reportdoc.article_text(doc) or doc["key_text"])
        a = self._news.analyse_preview(doc["title"], markup.to_plain(doc["key_text"])[:600], text, doc["section"])
        st = a.get("stream") or {}
        return {"dewey": a["dewey"], "stream": {"label": st.get("political"), "pct": st.get("pct"), "confidence": st.get("confidence")} if st else None,
                "morse": {k: a["morse"][k] for k in ("sequence", "morse", "total")}}

    def _staff_names(self, r) -> list:
        try:
            users = self._r._store.list_users(limit=100, offset=0)
            users = users.get("items", users) if isinstance(users, dict) else users
        except Exception:                                    # the list is a convenience: the owner and typed names always work
            users = []
        names = {u.get("name", "") for u in users if u.get("role") in ("reporter", "editor", "admin") and u.get("name")}
        return sorted(names | ({r["meta"].get("owner_name", "")} - {""}))

    def _refs_edit(self, doc, desk) -> list:
        out = []
        for s in doc["sources"]:
            e = desk["sources"].get(s["id"], {})
            out.append({"id": s["id"], "title": s["title"], "kind": s["kind"], "strength": s["strength"], "reporter_privacy": s["privacy"], "privacy": e.get("privacy", s["privacy"]),
                        "auto": citations.reference({**s, "privacy": "public"}), "text": e.get("text", ""), "drop": bool(e.get("drop"))})
        return out

    def _meta_edits(self, r, doc, data) -> tuple:
        meta = {"dewey": str(data.get("dewey", "")).strip(), "stream": data.get("stream") or "auto", "risk": None, "risk_reason": str(data.get("risk_reason", "")).strip()[:300]}
        if meta["dewey"] and not DEWEY.match(meta["dewey"]):
            raise PolicyError("a Dewey number looks like 363 or 363.34")
        if meta["stream"] not in STREAM_KEYS:
            raise PolicyError("unknown political stream")
        if str(data.get("risk", "")).strip():
            try:
                meta["risk"] = int(data["risk"])
            except (TypeError, ValueError):
                raise PolicyError("the risk score is a whole number from 0 to 100") from None
            if not 0 <= meta["risk"] <= 100 or len(meta["risk_reason"]) < 10:
                raise PolicyError("a manual risk score is 0 to 100 and needs a reason of at least 10 characters; the reason is shown to readers")
        ids = {s["id"] for s in doc["sources"]}
        sources = {}
        for sid, e in (data.get("sources") or {}).items():
            if sid in ids and isinstance(e, dict):
                if e.get("privacy") not in (None, "", *tuple(k for k, _ in rc.PRIVACY_MODES)):
                    raise PolicyError("unknown privacy mode")
                sources[sid] = {"privacy": e.get("privacy") or "", "text": str(e.get("text", "")).strip()[:400], "drop": bool(e.get("drop"))}
        allowed = set(self._staff_names(r))
        by = data.get("byline") or {}
        reporters = [n for n in (by.get("reporters") or []) if n in allowed][:8]
        extra = [n.strip()[:60] for n in re.split(r"[,\n]", str(by.get("extra", ""))) if n.strip()][:4]
        desk_name = str(by.get("desk", "")).strip()[:60]
        return meta, sources, {"reporters": reporters, "extra": ", ".join(extra), "desk": desk_name}

    def _references(self, doc, desk) -> tuple:
        """The public reference list as the editors left it, and how many private sources stay out of it."""
        lines, hidden = [], 0
        for s in doc["sources"]:
            e = desk["sources"].get(s["id"], {})
            if e.get("drop"):
                continue
            privacy = e.get("privacy") or s["privacy"]
            if privacy == "private":
                hidden += 1
            elif privacy == "friendly":
                lines.append(citations.reference({**s, "privacy": "friendly"}))
            else:
                lines.append(e.get("text") or citations.reference({**s, "privacy": "public"}))
        return sorted({x for x in lines if x}, key=lambda x: re.sub(r"[^a-z0-9 ]", "", x.lower())), hidden

    def _byline(self, r, doc, desk) -> tuple:
        b = desk["byline"]
        names = [*b["reporters"], *[n.strip() for n in b["extra"].split(",") if n.strip()]] or [r["meta"].get("owner_name", "")]
        return list(dict.fromkeys(names)), b["desk"] or f"{doc['section']} Desk"

    def compose(self, r, doc, desk, risk) -> tuple:
        """The article fields and the provenance record exactly as publishing would write them (the editors preview this as readers)."""
        owner_name = r["meta"].get("owner_name", "")
        reporters, desk_name = self._byline(r, doc, desk)
        verdicts, meta = desk["card_verdicts"], desk["meta"]
        lines = [f"Label: {desk['label']}."]
        if doc["sponsor"]:
            lines.append(f"Sponsored report: supported by {doc['sponsor']}.")
        text = markup.to_plain(reportdoc.article_text(doc) or doc["key_text"])
        lines.append(text)
        if doc["conclusion"]["propositions"] and doc["conclusion"]["scope"] == "Full report":
            lines += ["Conclusions", *[f"\u2013 {p}" for p in doc["conclusion"]["propositions"]]]
        cited = [c for i, c in self._usable(doc) if verdicts.get(str(i)) in ("verified", "partly")]
        if cited:
            lines += ["Evidence checked by the editors", *[f"\u2013 {c['title'] or c['category']}: {c['evidence'][:200]}" + (f" ({c['url']})" if c["url"] else "") for c in cited]]
        for m in doc["conclusion"]["media_urls"]:
            lines.append(f"\u2013 {dict(rc.MEDIA_URL_KINDS)[m['kind']]}: {m['caption'] or m['url']} ({m['url']})")
        fields = {"headline": doc["title"], "section": doc["section"], "author": ", ".join(reporters)[:120], "abstract": markup.to_plain(doc["key_text"])[:600],
                  "location": doc.get("location", ""), "lang": "en", "source": f"report {r['id']}", "body": "\n\n".join(x for x in lines if x)}
        refs, hidden = self._references(doc, desk)
        shown = meta["risk"] if meta["risk"] is not None else risk["score"]
        dewey = None
        if meta["dewey"]:
            dewey = {"code": meta["dewey"], "label": dict(rc.DEWEY_CLASSES).get(meta["dewey"][0] + "00", "").split(" ", 1)[-1], "manual": True}
        res = reasoning.evaluate(doc["conclusion"])
        prov = {"label": desk["label"], "sponsor": doc["sponsor"], "reporters": reporters, "desk": desk_name, "scope": doc["conclusion"]["scope"],
                "risk": {"score": shown, "band": next(b for limit, b in BANDS if shown < limit), "auto": risk["score"], "adjusted": meta["risk"] is not None, "reason": meta["risk_reason"]},
                "parts": [{"name": p["name"], "value": p["value"]} for p in risk["parts"]], "dewey": dewey, "stream_set": meta["stream"] != "auto",
                "references": refs, "confidential": hidden, "reasoning": reasoning.verdict(res), "validity": doc["conclusion"]["validity"], "forms": doc["conclusion"]["arg_forms"],
                "theories": [*doc["third"]["media_theory"], *doc["third"]["crisis_theory"], *doc["third"]["crim_theory"]], "impact": doc["third"]["impact"],
                "passes": [stages.LABEL[k] for k in stages.ORDER if doc["progress"][k]]}
        return fields, prov, owner_name

    def readers_preview(self, actor: dict, rid: str) -> dict:
        """How the story would read once published: the paragraphs, byline and the 'About this report' record, before anything is made public."""
        r = self._desk_report(actor, rid, need_submitted=False)
        _, doc = self._submitted(r)
        desk = self._desk(r)
        risk = self._risk.score(doc, reportdoc.full_text(doc), desk)
        fields, prov, _ = self.compose(r, doc, desk, risk)
        return {"id": rid, "state": r["state"], "fields": fields, "paragraphs": [p for p in fields["body"].split("\n\n") if p], "prov": prov,
                "images": [m for m in dict.fromkeys([doc["key_image"], *doc["conclusion"]["support"]]) if m][:6], "poll": {"question": doc["requests"]["poll_question"], "options": doc["requests"]["poll_options"]}}

    def _publish(self, actor, r, doc, desk, risk) -> str:
        """Makes the article from the composed fields, attaches its pictures and poll, records its provenance, applies the editors' stream, publishes
        it and files the payout claim."""
        fields, prov, owner_name = self.compose(r, doc, desk, risk)
        meta = desk["meta"]
        slug = self._news.submit(actor, fields, draft=False)
        client = self._r.gw._c

        def extras(payload):
            status, _ = client.json("POST", f"/v1/extras/{slug}", {"owner": r["owner"], **payload}, None)
            if status >= 300:
                raise PolicyError("could not attach the report's pictures or poll to the article")
        extras({})
        for mid in [m for m in dict.fromkeys([doc["key_image"], *doc["conclusion"]["support"]]) if m][:6]:
            m = self._r.gw.call("GET", f"/v1/reports/{r['id']}/media/{mid}", missing=True)
            if m and m["kind"] == "image":
                extras({"image": {"mime": m["mime"], "data": m["data"], "caption": m["name"].rsplit(".", 1)[0][:200]}})
        if doc["requests"]["poll_question"]:
            extras({"poll": {"question": doc["requests"]["poll_question"], "options": doc["requests"]["poll_options"]}})
        client.json("POST", "/v1/meta/provenance", {"slug": slug, "data": prov}, None)
        if meta["stream"] != "auto":
            client.json("POST", "/v1/meta/stream", {"slug": slug, "data": {"choice": meta["stream"], "by": actor["uid"]}}, None)
        self._news.move(actor, slug, "published")
        amount = doc["requests"]["payout"]
        if amount:
            client.json("POST", "/v1/meta/payout", {"slug": slug, "expect": [None, "rejected"],
                        "data": {"status": "claimed", "amount": amount, "uid": r["owner"], "name": owner_name}}, None)
        return slug
