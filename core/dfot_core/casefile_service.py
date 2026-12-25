"""The case file: the history of one case from the first commit to the final result, and its Real Faces (the entities and their Shannon scores).
Any id works: a case number (r-...) or a newsroom request token (q-...)."""
from __future__ import annotations

import re

from .domain import reportdoc
from .domain.policy import PolicyError
from .mapping import faces
from .newsroom_service import NewsroomService
from .report_service import RID, ReportService

QID = re.compile(r"^q-[0-9a-f]{10}$")


class CaseFileService:
    def __init__(self, reports: ReportService, newsroom: NewsroomService):
        self._r, self._n = reports, newsroom

    def _resolve(self, actor: dict, any_id: str) -> tuple:
        any_id = str(any_id or "").strip()
        if QID.match(any_id):
            q = self._n._load(actor, any_id)
            return q["case_id"], q
        if RID.match(any_id):
            found = self._r.gw.call("GET", "/v1/newsroom/requests", params={"case": any_id, "limit": 1})["items"]
            return any_id, (found[0] if found else None)
        raise PolicyError("enter a case number like r-1a2b3c4d5e or a request token like q-1a2b3c4d5e")

    def timeline(self, actor: dict, any_id: str) -> dict:
        self._r._need(actor, "report")
        rid, q = self._resolve(actor, any_id)
        events, title, final = [], "", {"outcome": "In progress", "state": "", "impression": None, "serial": "", "slug": "", "by": "", "at": ""}
        if q:
            d = q["data"]
            title = d.get("headline", "")
            events.append({"at": q["arrived"], "kind": "newsroom", "title": f"Arrived as a request ({q['kind']})", "detail": f"{d.get('reporter_name', '')} · {q['category']}", "tag": None})
            if q["responded"]:
                events.append({"at": q["responded"], "kind": "newsroom", "title": "Pulled into the response dock", "detail": d.get("reviewer", ""), "tag": None})
            if q["published"]:
                events.append({"at": q["published"], "kind": "newsroom", "title": "Published", "detail": f"Serial {self._n.serial(q)}", "tag": None})
            elif q["state"] in ("hold", "declined", "returned"):
                events.append({"at": q["decided"] or q["responded"] or q["arrived"], "kind": "newsroom", "title": {"hold": "On hold", "declined": "Declined", "returned": "Returned to the reporter"}[q["state"]], "detail": d.get("reason", ""), "tag": None})
            final.update(state=q["state"], serial=self._n.serial(q), slug=q["slug"] or "")
        if rid:
            r = self._r.load(actor, rid)
            title = (r["head"] or {}).get("title", title)
            vet = r["meta"].get("vet") or {}
            for c in self._r.gw.commits(rid):
                v = self._r._vet_view(vet.get(c["hash"]), actor, True)
                events.append({"at": c["at"], "kind": "commit", "title": c["message"], "detail": f"commit {c['hash'][:8]}{' · merge' if c['parent2'] else ''}", "tag": v["tag"] if v else None})
            for s in r["meta"].get("submissions", []):
                events.append({"at": s["at"], "kind": "submit", "title": f"Submitted to the editors (version {s['n']})", "detail": f"commit {s['hash'][:8]} on {s['branch']}", "tag": None})
            if self._r._policy.can(actor["role"], "decide"):
                for o in (r["meta"].get("desk") or {}).get("outreach", []):
                    events.append({"at": o["at"], "kind": "outreach", "title": f"Source check by {o['channel']}: {o['name']}", "detail": o["status"].replace("_", " "), "tag": None})
            arch = r["meta"].get("archive")
            if arch:
                events.append({"at": arch["at"], "kind": "decision", "title": f"Decision: {arch['decision']}", "detail": f"by {arch.get('by', '')} · impression {arch['impression']['score']}", "tag": None})
                final.update(outcome=arch["decision"].capitalize(), impression=arch["impression"]["score"], by=arch.get("by", ""), at=arch["at"])
            final["state"] = r["state"]
        if not events:
            raise PolicyError("nothing is on file for that id")
        events.sort(key=lambda e: e["at"])
        return {"id": any_id, "case": rid, "request": q["id"] if q else None, "title": title, "events": events, "final": final}

    def faces(self, actor: dict, any_id: str, kind: str = "") -> dict:
        self._r._need(actor, "report")
        rid, _ = self._resolve(actor, any_id)
        if not rid:
            raise PolicyError("this request has no investigation yet, so there is no text to read")
        r = self._r.load(actor, rid)
        subs = r["meta"].get("submissions") or []
        doc, source = (self._r.gw.commit(rid, subs[-1]["hash"])["doc"], "the version sent to the editors") if subs else (r["work"], "the working copy")
        out = faces.build(reportdoc.full_text(doc), kind)
        return {**out, "case": rid, "title": (r["head"] or {}).get("title", ""), "source": source}
