"""The Decision tab: an editor checks a submitted report (sources, legal affairs, label, theory, mass reporting and risk), then
publishes it as an article, asks the reporter for changes, or rejects it. The finished report is archived with an impression score."""
from __future__ import annotations

import os
import re
import secrets

from .domain import logic, reportdoc
from .domain.policy import Policy, PolicyError
from .domain.risk import RiskScorer
from .investigator import Investigator
from .report_service import ReportService, now
from dfot_common import markup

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


class DecisionService:
    def __init__(self, reports: ReportService, news, policy: Policy | None = None, risk_max: int = 50, lean_lexicon: str = ""):
        self._r, self._news, self._policy, self._risk_max = reports, news, policy or Policy(), risk_max
        self._risk, self._inv = RiskScorer(), Investigator(news, lean_lexicon)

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
                "sources_ok": bool(d.get("sources_ok")), "rating": int(d.get("rating") or 0), "notes": d.get("notes", ""), "reviewer": d.get("reviewer", "")}

    def _submitted(self, r) -> tuple:
        sub = (r["meta"].get("submissions") or [None])[-1]
        if not sub:
            raise PolicyError("this report was never submitted")
        return sub, self._r.gw.commit(r["id"], sub["hash"])["doc"]

    @staticmethod
    def _usable(doc) -> list:
        return [(i, c) for i, c in enumerate(doc["cards"]) if c["evidence"] and (c["url"] or c["category"])]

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
        premises, concl = doc["conclusion"]["formal_premises"], doc["conclusion"]["formal_conclusion"]
        pack = {"id": rid, "state": r["state"], "owner": r["owner"], "owner_name": r["meta"].get("owner_name", ""), "doc": doc, "submission": sub, "history": r["meta"].get("submissions", []),
                "desk": desk, "risk": risk, "risk_max": self._risk_max, "integrity": integrity, "auto": auto, "record": self._r.record(actor, r["owner"]),
                "logic": logic.check(premises, concl) if premises or concl else {"status": "empty"}, "archive": r["meta"].get("archive"),
                "focus_group": doc["requests"]["focus_group"], "legal_items": LEGAL_ITEMS, "labels": LABELS, "channels": CHANNELS, "statuses": STATUSES, "verdicts": VERDICTS,
                "usable": [i for i, _ in self._usable(doc)], "own": r["owner"] == actor["uid"], "can_override": actor["role"] == "admin",
                "article_slug": (r["meta"].get("archive") or {}).get("slug")}
        pack["outreach"] = [{**o, "draft": self.draft_message(doc, o)} for o in desk["outreach"]]
        pack["blockers"] = self.blockers(actor, r, doc, desk, risk, integrity, override_reason) if r["state"] == "submitted" else []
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
        desk.update(card_verdicts=verdicts, legal=legal, label=label, rating=rating, sources_ok=bool(data.get("sources_ok")), theory_ok=bool(data.get("theory_ok")),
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
        kinds = {c["category"] for _, c in usable if c["category"]} | {k for _, c in usable for k in ("textbooks", "field", "corporate", "industry") if c[k]}
        out = [o for o in desk["outreach"] if o["status"] != "pending"]
        confirmed = sum(o["status"] == "confirmed" for o in out) + 0.5 * sum(o["status"] == "partly" for o in out)
        premises, concl = doc["conclusion"]["formal_premises"], doc["conclusion"]["formal_conclusion"]
        arg = {"valid": 5.0, "invalid": 0.0}.get(logic.check(premises, concl)["status"] if premises or concl else "empty", 2.5)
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
            return {"state": "changes"}
        text = reportdoc.full_text(doc)
        risk = self._risk.score(doc, text, desk)
        if action == "reject":
            if len(notes) < 10 or not 1 <= desk["rating"] <= 5:
                raise PolicyError("a rejection needs a rating and a reason of at least 10 characters")
            imp = self.impression(doc, desk, risk, rejected=True)
            self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk}, archive={"hash": sub["hash"], "at": now(), "impression": imp, "decision": "rejected", "by": actor["name"]})
            self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "rejected", "impression": imp["score"], "expect_state": ["submitted"]})
            self._r._audit(actor, "decision.reject", rid)
            return {"state": "rejected", "impression": imp["score"]}
        if action != "publish":
            raise PolicyError("unknown decision")
        integrity = self._r.verify(rid)
        blockers = self.blockers(actor, r, doc, desk, risk, integrity, override_reason)
        if blockers:
            raise PolicyError("Cannot publish yet: " + " ".join(blockers))
        overridden = risk["score"] > self._risk_max
        self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "publishing", "expect_state": ["submitted"]})
        try:
            slug = self._publish(actor, r, doc, desk)
        except Exception:
            self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "submitted"})
            raise
        imp = self.impression(doc, desk, risk)
        self._r._meta(r, desk={**r["meta"].get("desk", {}), **desk}, archive={"slug": slug, "hash": sub["hash"], "at": now(), "impression": imp, "decision": "published",
                      "by": actor["name"], "risk": risk["score"], "override": override_reason.strip()[:300] if overridden else ""})
        self._r.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "reviewed", "impression": imp["score"]})
        self._r._audit(actor, "decision.publish.override" if overridden else "decision.publish", rid)
        return {"state": "reviewed", "slug": slug, "impression": imp["score"]}

    def _publish(self, actor, r, doc, desk) -> str:
        """Builds the article from the reviewed report, attaches its pictures and poll, publishes it and files the payout claim."""
        owner_name = r["meta"].get("owner_name", "")
        verdicts = desk["card_verdicts"]
        lines = [f"Label: {desk['label']}."]
        if doc["sponsor"]:
            lines.append(f"Sponsored report: supported by {doc['sponsor']}.")
        lines.append(markup.to_plain(doc["body"] or doc["key_text"]))
        if doc["conclusion"]["propositions"]:
            lines += ["Conclusions", *[f"\u2013 {p}" for p in doc["conclusion"]["propositions"]]]
        cited = [c for i, c in self._usable(doc) if verdicts.get(str(i)) in ("verified", "partly")]
        if cited:
            lines += ["Evidence checked by the editors", *[f"\u2013 {c['title'] or c['category']}: {c['evidence'][:200]}" + (f" ({c['url']})" if c["url"] else "") for c in cited]]
        fields = {"headline": doc["title"], "section": doc["section"], "author": owner_name, "abstract": markup.to_plain(doc["key_text"])[:600],
                  "location": "", "lang": "en", "source": f"report {r['id']}", "body": "\n\n".join(l for l in lines if l)}
        slug = self._news.submit(actor, fields, draft=False)
        client = self._r.gw._c
        def extras(payload):
            status, _ = client.json("POST", f"/v1/extras/{slug}", {"owner": r["owner"], **payload}, None)
            if status >= 300:
                raise PolicyError("could not attach the report's pictures or poll to the article")
        extras({})
        images = [doc["key_image"], *doc["conclusion"]["support"]]
        for mid in [m for m in dict.fromkeys(images) if m][:6]:
            m = self._r.gw.call("GET", f"/v1/reports/{r['id']}/media/{mid}", missing=True)
            if m and m["kind"] == "image":
                extras({"image": {"mime": m["mime"], "data": m["data"], "caption": m["name"].rsplit(".", 1)[0][:200]}})
        if doc["requests"]["poll_question"]:
            extras({"poll": {"question": doc["requests"]["poll_question"], "options": doc["requests"]["poll_options"]}})
        self._news.move(actor, slug, "published")
        amount = doc["requests"]["payout"]
        if amount:
            client.json("POST", "/v1/meta/payout", {"slug": slug, "expect": [None, "rejected"],
                        "data": {"status": "claimed", "amount": amount, "uid": r["owner"], "name": owner_name}}, None)
        return slug
