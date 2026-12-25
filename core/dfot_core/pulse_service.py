"""The editors' pulse (the impression score and the number of readers) and the employee catalogue (each reporter's performance, reports and payout)."""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .domain import impression
from .domain.policy import PolicyError
from .newsroom_service import NewsroomService
from .report_service import ReportService

SORTS = ("score", "contribution", "payout", "reports")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$")


class PulseService:
    def __init__(self, reports: ReportService, newsroom: NewsroomService):
        self._r, self._n = reports, newsroom

    # ---------- readers (anonymous daily totals) ----------
    def _today(self) -> datetime:
        return self._n._now().astimezone(self._n.clock.tz)

    def record_views(self, counts: dict) -> int:
        clean = {k: int(v) for k, v in (counts or {}).items() if isinstance(k, str) and SLUG.match(k) and isinstance(v, int) and 0 < v < 10**6}
        if clean:
            self._r.gw.call("POST", "/v1/views", {"day": self._today().strftime("%Y-%m-%d"), "counts": clean})
        return len(clean)

    def readers(self) -> dict:
        today = self._today()
        since = (today - timedelta(days=29)).strftime("%Y-%m-%d")
        days = self._r.gw.call("GET", "/v1/views", params={"since": since})["days"]
        d0 = today.strftime("%Y-%m-%d")
        week = {(today - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)}
        return {"today": days.get(d0, 0), "week": sum(n for d, n in days.items() if d in week), "month": sum(days.values())}

    # ---------- impression ----------
    def _decided(self) -> list:
        return self._r.gw.call("GET", "/v1/reports", params={"states": "reviewed,rejected", "limit": 200})["items"]

    def pulse(self, actor: dict) -> dict:
        self._r._need(actor, "decide")
        cut = (self._n._now() - timedelta(days=90)).strftime("%Y-%m-%dT")
        recent = [i for i in self._decided() if i["updated"] >= cut and i["impression"] is not None]
        return {**impression.interpret(impression.mean([i["impression"] for i in recent])), "reports": len(recent), "window_days": 90, "readers": self.readers()}

    # ---------- employees ----------
    def _staff(self) -> dict:
        try:
            users = self._r._store.list_users(limit=100, offset=0)
            users = users.get("items", users) if isinstance(users, dict) else users
        except Exception:
            users = []
        return {u["id"] if "id" in u else u.get("uid"): u for u in users if u.get("role") in ("reporter", "editor", "admin")}

    def _payouts(self) -> dict:
        status, data = self._r.gw._c.json("GET", "/v1/meta/payout", None, None)
        return data if status == 200 and isinstance(data, dict) else {}

    def _catalogue(self, category: str) -> tuple:
        sections = self._r._policy.sections
        if category and category not in sections:
            raise PolicyError("unknown category")
        items = [i for i in self._decided() if not category or (i["head"] or {}).get("section") == category]
        return items, self._payouts()

    @staticmethod
    def _line(i: dict, claims: dict) -> dict:
        h = i["head"] or {}
        claim = claims.get(h.get("slug") or "")
        return {"id": i["id"], "title": h.get("title", ""), "category": h.get("section", ""), "state": i["state"], "impression": i["impression"], "slug": h.get("slug", ""), "updated": i["updated"],
                "payout": claim["amount"] if claim and claim.get("uid") == i["owner"] else 0, "payout_status": claim["status"] if claim and claim.get("uid") == i["owner"] else ""}

    def employees(self, actor: dict, category: str = "", sort: str = "score") -> dict:
        self._r._need(actor, "decide")
        if sort not in SORTS:
            raise PolicyError("sort by score, contribution, payout or reports")
        items, claims = self._catalogue(category)
        staff, by = self._staff(), defaultdict(list)
        for i in items:
            by[i["owner"]].append(self._line(i, claims))
        total = sum(l["impression"] or 0 for ls in by.values() for l in ls if l["state"] == "reviewed") or 1
        rows = []
        for uid in {*by, *(u for u, x in staff.items() if x.get("role") == "reporter")}:
            ls = by.get(uid, [])
            scored = [l["impression"] for l in ls if l["impression"] is not None]
            pub = [l for l in ls if l["state"] == "reviewed"]
            pay = {s: sum(l["payout"] for l in ls if l["payout_status"] == s) for s in ("claimed", "approved", "paid")}
            name = (staff.get(uid) or {}).get("name") or next((i["head"].get("author") for i in items if i["owner"] == uid and i["head"]), f"User {uid}")
            rows.append({"uid": uid, "name": name, "role": (staff.get(uid) or {}).get("role", ""), "reports": len(ls), "published": len(pub), **impression.interpret(impression.mean(scored)),
                         "contribution": round(100 * sum(l["impression"] or 0 for l in pub) / total, 1), "payout": pay, "payout_total": sum(pay.values())})
        key = {"score": lambda r: (r["score"] is None, -(r["score"] or 0)), "contribution": lambda r: -r["contribution"], "payout": lambda r: -r["payout_total"], "reports": lambda r: -r["reports"]}[sort]
        rows.sort(key=lambda r: (key(r), r["name"]))
        return {"rows": rows, "category": category, "sort": sort, "categories": list(self._r._policy.sections), "readers": self.readers()}

    def employee(self, actor: dict, uid: int, category: str = "", sort: str = "contribution") -> dict:
        self._r._need(actor, "decide")
        sort = sort if sort in ("contribution", "date", "payout") else "contribution"
        items, claims = self._catalogue(category)
        mine = [self._line(i, claims) for i in items if i["owner"] == uid]
        got = sum(l["impression"] or 0 for l in mine if l["state"] == "reviewed") or 1
        for l in mine:
            l["share"] = round(100 * (l["impression"] or 0) / got, 1) if l["state"] == "reviewed" else 0.0
        mine.sort(key={"contribution": lambda l: -l["share"], "date": lambda l: l["updated"], "payout": lambda l: -l["payout"]}[sort] if sort != "date" else (lambda l: l["updated"]), reverse=(sort == "date"))
        scored = [l["impression"] for l in mine if l["impression"] is not None]
        name = (self._staff().get(uid) or {}).get("name") or next((i["head"].get("author") for i in items if i["owner"] == uid and i["head"]), f"User {uid}")
        return {"uid": uid, "name": name, "reports": mine, **impression.interpret(impression.mean(scored)), "category": category, "sort": sort, "categories": list(self._r._policy.sections),
                "payout_total": sum(l["payout"] for l in mine)}
