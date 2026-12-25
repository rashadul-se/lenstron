"""The newsroom: requests arrive, editors pull them into the response dock, push the ready ones to the publish table and publish them,
or hold or decline them. Everything is counted by date for the analytics. The daily clock decides when pulling, pushing and publishing are allowed."""
from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timezone

from .decision_service import DecisionService
from .domain import estimate
from .domain.clock import NewsroomClock
from .domain.policy import PolicyError
from .report_service import ReportService

log = logging.getLogger("newsroom")
KINDS = ("Investigation", "Tip", "Assignment", "Reader request", "API pull")
VIEWS = {"all": ("requests", "responses", "published", "held", "declined"), "request": ("requests",), "response": ("responses",), "published": ("published",)}
RID = re.compile(r"^q-[0-9a-f]{10}$")


class NewsroomService:
    def __init__(self, reports: ReportService, decisions: DecisionService, clock: NewsroomClock | None = None, enforce: bool = True, now=None):
        self._r, self._d, self.clock, self._enforce = reports, decisions, clock or NewsroomClock(), enforce
        self._now = now or (lambda: datetime.now(timezone.utc))
        reports.on_submit, decisions.on_decision, decisions.publish_gate, decisions.timing = self.on_submit, self.on_decision, self._gate, self.timing

    # ---------- helpers ----------
    def _call(self, method, path, payload=None, params=None, **kw):
        return self._r.gw.call(method, f"/v1/newsroom{path}", payload, params, **kw)

    def _stamp(self) -> str:
        return self._now().strftime("%Y-%m-%dT%H:%M:%SZ")

    def status(self) -> dict:
        return self.clock.status(self._now())

    def _gate(self):
        st = self.status()
        if self._enforce and not st["open"]:
            raise PolicyError(f"The newsroom is hibernating until {st['next_change']} ({st['tz']}). You can read, hold and release, but pulling, pushing and publishing wait for pick time ({st['opens']} to {st['closes']}).")

    def _load(self, actor: dict, rid: str, expect: tuple | None = None) -> dict:
        self._r._need(actor, "decide")
        if not RID.match(rid or ""):
            raise PolicyError("no such request")
        q = self._call("GET", f"/requests/{rid}", missing=True)
        if not q:
            raise PolicyError("no such request")
        if expect and q["state"] not in expect:
            raise PolicyError(f"this request is {q['state']}: it cannot be done now")
        return q

    def _move(self, rid: str, expect: tuple, **changes):
        self._call("PATCH", f"/requests/{rid}", {"expect_state": list(expect), **changes})

    # ---------- arrivals: investigations are requests too ----------
    def on_submit(self, r: dict, doc: dict, sub: dict) -> None:
        """A submitted report becomes (or renews) a request for the editors."""
        try:
            data = {"headline": doc["title"], "reporter_name": r["meta"].get("owner_name", ""), "location": doc.get("location", ""), "version": sub.get("n", 1)}
            found = self._call("GET", "/requests", params={"case": r["id"], "limit": 1})["items"]
            if found:
                self._call("PATCH", f"/requests/{found[0]['id']}", {"state": "request", "arrived": self._stamp(), "category": doc["section"], "data": {**data, "reason": ""}})
            else:
                self._call("POST", "/requests", {"id": "q-" + secrets.token_hex(5), "kind": "Investigation", "case_id": r["id"], "reporter": r["owner"], "category": doc["section"],
                                                 "arrived": self._stamp(), "data": data}, ok=(201,))
        except Exception:                                   # the book is a record of the report, never a reason to refuse a submission
            log.exception("could not record the request for report %s", r["id"])

    def on_decision(self, case_id: str, action: str, notes: str, slug: str | None, uid: int | None = None) -> None:
        try:
            found = self._call("GET", "/requests", params={"case": case_id, "limit": 1})["items"]
            if not found:
                return
            q = found[0]
            if action == "publish":
                self._call("PATCH", f"/requests/{q['id']}", {"state": "published", "published": self._stamp(), "decided": self._stamp(), "slug": slug, "assign_serial": True, "data": {"decider_uid": uid}})
            elif action == "changes":
                self._call("PATCH", f"/requests/{q['id']}", {"state": "returned", "decided": self._stamp(), "data": {"reason": notes, "decider_uid": uid}})
            elif action == "reject":
                self._call("PATCH", f"/requests/{q['id']}", {"state": "declined", "decided": self._stamp(), "data": {"reason": notes, "decider_uid": uid}})
        except Exception:
            log.exception("could not update the request for report %s", case_id)

    # ---------- the tables ----------
    def requests(self, actor: dict, states: tuple = ("request",)) -> list:
        self._r._need(actor, "decide")
        items = self._call("GET", "/requests", params={"states": ",".join(states), "limit": 200})["items"]
        if set(states) & {"request", "response", "ready"}:
            typ = self.typical(actor["uid"])
            for q in items:
                q["timing"] = estimate.delay_tag(self._minutes_since(q["arrived"]), typ)
        return items

    # ---------- time to decision, and delay against history ----------
    def _minutes_since(self, stamp: str) -> float:
        then = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return max(0.0, (self._now() - then).total_seconds() / 60)

    def typical(self, uid: int | None = None) -> float | None:
        """The median minutes from arrival to decision: this editor's own if there are five or more, otherwise the whole newsroom's."""
        done = self._call("GET", "/requests", params={"states": "published,declined,returned", "limit": 200})["items"]
        mins = [(q, (datetime.strptime(q["decided"], "%Y-%m-%dT%H:%M:%SZ") - datetime.strptime(q["arrived"], "%Y-%m-%dT%H:%M:%SZ")).total_seconds() / 60) for q in done if q.get("decided")]
        mine = [m for q, m in mins if uid is not None and q["data"].get("decider_uid") == uid]
        return estimate.typical(mine if len(mine) >= 5 else [m for _, m in mins])

    def timing(self, actor: dict, case_id: str, open_checks: int) -> dict | None:
        """The header for a case: how long it has waited against history (+1, 0 or -1) and the estimated time to decision."""
        found = self._call("GET", "/requests", params={"case": case_id, "limit": 1})["items"]
        if not found:
            return None
        q = found[0]
        typ = self.typical(actor["uid"])
        ahead = sum(1 for x in self._call("GET", "/requests", params={"states": "request,response,ready", "limit": 200})["items"] if x["arrived"] < q["arrived"] and x["id"] != q["id"])
        waited = self._minutes_since(q["arrived"])
        return {**estimate.delay_tag(waited, typ), "estimate": estimate.estimate(open_checks, ahead, typ), "waited_text": estimate.human(waited), "typical_text": estimate.human(typ) if typ else "",
                "delay_text": ("+" if (typ and waited > typ) else "-") + estimate.human(waited - typ) if typ else "", "request": q["id"]}

    def create(self, actor: dict, kind: str, headline: str, reporter: str = "", notes: str = "", category: str = "", location: str = "") -> str:
        self._r._need(actor, "decide")
        headline, reporter, notes = str(headline or "").strip(), str(reporter or "").strip()[:80], str(notes or "").strip()[:1000]
        if kind not in KINDS or kind == "Investigation":
            raise PolicyError("choose a tip, an assignment, a reader request or an API pull")
        if not 5 <= len(headline) <= 160:
            raise PolicyError("describe the request in 5 to 160 characters")
        if category and category not in self._r._policy.sections:
            raise PolicyError("unknown category")
        rid = "q-" + secrets.token_hex(5)
        self._call("POST", "/requests", {"id": rid, "kind": kind, "reporter": actor["uid"], "category": category or self._r._policy.sections[0], "arrived": self._stamp(),
                                         "data": {"headline": headline, "reporter_name": reporter or actor["name"], "notes": notes, "location": str(location or "")[:120]}}, ok=(201,))
        self._r._audit(actor, "newsroom.request", rid)
        return rid

    def pull(self, actor: dict, rid: str) -> str:
        self._gate()
        q = self._load(actor, rid, ("request",))
        if q["case_id"]:
            case = self._r.gw.get(q["case_id"])
            if not case or case["state"] != "submitted":
                raise PolicyError("the report behind this request is no longer waiting for a decision")
        self._move(rid, ("request",), state="response", responded=self._stamp(), data={"reviewer": actor["name"]})
        self._r._audit(actor, "newsroom.pull", rid)
        return "Pulled into the response dock."

    def push(self, actor: dict, rid: str) -> str:
        self._gate()
        q = self._load(actor, rid, ("response",))
        if not q["case_id"]:
            raise PolicyError("only an investigation can be published: ask a reporter to answer this request with one")
        blockers = self._d.pack(actor, q["case_id"])["blockers"]
        if blockers:
            raise PolicyError("Not ready to push. " + " ".join(blockers[:6]) + " Finish the review in the Decision tab.")
        self._move(rid, ("response",), state="ready")
        self._r._audit(actor, "newsroom.push", rid)
        return "Pushed to the publish table."

    def publish(self, actor: dict, rid: str, override_reason: str = "") -> dict:
        self._gate()
        q = self._load(actor, rid, ("ready",))
        res = self._d.decide(actor, q["case_id"], "publish", override_reason=override_reason)       # the same gates as the Decision tab; its hook records the serial number
        return res

    def hold(self, actor: dict, rid: str, reason: str) -> str:
        q = self._load(actor, rid, ("request", "response", "ready"))
        reason = str(reason or "").strip()[:500]
        if len(reason) < 10:
            raise PolicyError("give a reason for the hold (at least 10 characters)")
        self._move(rid, ("request", "response", "ready"), state="hold", data={"reason": reason, "prev": q["state"]})
        self._r._audit(actor, "newsroom.hold", rid)
        return "On hold."

    def release(self, actor: dict, rid: str) -> str:
        q = self._load(actor, rid, ("hold",))
        self._move(rid, ("hold",), state=q["data"].get("prev") or "request", data={"reason": ""})
        self._r._audit(actor, "newsroom.release", rid)
        return "Released from hold."

    def decline(self, actor: dict, rid: str, reason: str) -> str:
        q = self._load(actor, rid, ("request", "response", "hold"))
        if q["case_id"]:
            raise PolicyError("this request is an investigation: request changes or reject it in the Decision tab")
        reason = str(reason or "").strip()[:500]
        if len(reason) < 10:
            raise PolicyError("give a reason for declining (at least 10 characters)")
        self._move(rid, ("request", "response", "hold"), state="declined", decided=self._stamp(), data={"reason": reason, "decider_uid": actor["uid"]})
        self._r._audit(actor, "newsroom.decline", rid)
        return "Declined."

    # ---------- history and analytics ----------
    def history(self, actor: dict, since: str = "", until: str = "") -> list:
        """Date-wise: the request, the response and whether it was published: Y, N, or Hold with the reason."""
        self._r._need(actor, "decide")
        p = {"limit": 500}
        if since:
            p["since"] = self.clock.to_utc(since)
        if until:
            p["until"] = self.clock.to_utc(until, end=True)
        out = []
        for q in self._call("GET", "/requests", params=p)["items"]:
            d = q["data"]
            flag = {"published": "Y", "declined": "N", "returned": "N", "hold": "Hold"}.get(q["state"], "")
            out.append({"id": q["id"], "kind": q["kind"], "headline": d.get("headline", ""), "reporter": d.get("reporter_name", ""), "category": q["category"], "arrived": q["arrived"],
                        "responded": q["responded"] or "", "published": q["published"] or "", "flag": flag, "state": q["state"], "serial": self.serial(q), "slug": q["slug"],
                        "reason": d.get("reason", "") if flag in ("N", "Hold") else "", "case_id": q["case_id"]})
        return out

    @staticmethod
    def serial(q: dict) -> str:
        return f"{q['published'][:4]}-{q['serial']:04d}" if q.get("serial") and q.get("published") else ""

    def analytics(self, actor: dict, period: str = "day", view: str = "all", since: str = "", until: str = "") -> dict:
        self._r._need(actor, "decide")
        if period not in ("day", "month", "quarter", "year") or view not in VIEWS:
            raise PolicyError("choose day, month, quarter or year, and all, request, response or published")
        st = self.status()
        p = {"period": period, "offset": st["offset_minutes"]}
        if since:
            p["since"] = self.clock.to_utc(since)
        if until:
            p["until"] = self.clock.to_utc(until, end=True)
        rows = self._call("GET", "/analytics", params=p)["rows"]
        cols = VIEWS[view]
        top = max([r[c] for r in rows for c in cols] or [0])
        return {"period": period, "view": view, "columns": list(cols), "rows": rows, "max": top, "totals": {c: sum(r[c] for r in rows) for c in cols}}

    def payload(self, actor: dict, rid: str) -> dict:
        """What the API column hands to the editorials and the publishers' dock for one request."""
        q = self._load(actor, rid)
        case = None
        if q["case_id"]:
            c = self._r.gw.get(q["case_id"])
            if c:
                h = c["head"] or {}
                case = {"id": c["id"], "state": c["state"], "title": h.get("title"), "section": h.get("section"), "stage": h.get("stage"), "risk": h.get("risk"), "sources": h.get("sources"), "cards": h.get("cards")}
        return {"request": {k: q[k] for k in ("id", "kind", "state", "category", "arrived", "responded", "published", "slug")}, "serial": self.serial(q), "details": q["data"], "case": case}
