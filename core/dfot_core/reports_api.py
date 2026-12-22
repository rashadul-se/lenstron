"""HTTP routes for the Reporter tab (develop, git commands, investigate, submit) and the Decision tab (editors)."""
from __future__ import annotations

import base64
import binascii
import os

from flask import g, jsonify, request

from .decision_service import DecisionService
from .domain import reportdoc
from .domain.policy import PolicyError
from .domain.risk import RiskScorer
from .investigator import Investigator
from .report_service import ReportService


def register(app, client, store, news, staff):
    rs = ReportService(store, client, news)
    ds = DecisionService(rs, news, risk_max=int(os.getenv("REPORT_RISK_MAX", "50")), lean_lexicon=os.getenv("LEAN_LEXICON", ""))
    inv, scorer = Investigator(news, os.getenv("LEAN_LEXICON", "")), RiskScorer()
    app.extensions["reports"] = {"reports": rs, "decision": ds}

    def body() -> dict:
        d = request.get_json(silent=True, force=True)
        return d if isinstance(d, dict) else {}

    # ---- reporter ----
    @app.get("/v1/staff/reports")
    @staff
    def reports_list():
        return jsonify(items=rs.list(g.actor, request.args.get("scope", "mine")))

    @app.post("/v1/staff/reports")
    @staff
    def reports_new():
        d = body()
        return jsonify(id=rs.create(g.actor, str(d.get("title", "")), str(d.get("fork", "")))), 201

    @app.get("/v1/staff/record")
    @staff
    def reports_record():
        uid = request.args.get("uid")
        return jsonify(rs.record(g.actor, int(uid) if uid and uid.isdigit() else None))

    @app.get("/v1/staff/reports/<rid>")
    @staff
    def reports_view(rid):
        return jsonify(rs.view(g.actor, rid))

    @app.put("/v1/staff/reports/<rid>/work")
    @staff
    def reports_work(rid):
        return jsonify(work=rs.save_work(g.actor, rid, body().get("doc")))

    @app.post("/v1/staff/reports/<rid>/git")
    @staff
    def reports_git(rid):
        d = body()
        args = {k: v for k, v in d.items() if k in ("message", "name", "switch", "source", "field", "side", "to", "at", "branch")}
        return jsonify(message=rs.git(g.actor, rid, str(d.get("op", "")), **args))

    @app.get("/v1/staff/reports/<rid>/log")
    @staff
    def reports_log(rid):
        return jsonify(items=rs.log(g.actor, rid, request.args.get("branch", "")))

    @app.get("/v1/staff/reports/<rid>/diff")
    @staff
    def reports_diff(rid):
        return jsonify(items=rs.diff(g.actor, rid, request.args.get("a", "head"), request.args.get("b", "work")))

    @app.post("/v1/staff/reports/<rid>/media")
    @staff
    def reports_media_add(rid):
        d = body()
        try:
            raw = base64.b64decode(str(d.get("data", "")), validate=True)
        except (binascii.Error, ValueError):
            raise PolicyError("the file could not be read") from None
        return jsonify(id=rs.add_media(g.actor, rid, str(d.get("role", "")), str(d.get("name", "")), raw)), 201

    @app.get("/v1/staff/reports/<rid>/media/<mid>")
    @staff
    def reports_media_get(rid, mid):
        return jsonify(rs.media(g.actor, rid, mid))

    @app.post("/v1/staff/reports/<rid>/card")
    @staff
    def reports_card(rid):
        return jsonify(cards=rs.add_card(g.actor, rid, body().get("card") or {}))

    @app.post("/v1/staff/reports/<rid>/submit")
    @staff
    def reports_submit(rid):
        return jsonify(message=rs.submit(g.actor, rid))

    @app.post("/v1/staff/reports/<rid>/investigate")
    @staff
    def reports_investigate(rid):
        rs.load(g.actor, rid, write=True)
        d = body()
        result = inv.run(str(d.get("prompt", "")), str(d.get("url", "")))
        store.audit(g.actor["uid"], "report.investigate", rid, True)
        return jsonify(result)

    @app.get("/v1/staff/reports/<rid>/preview")
    @staff
    def reports_preview(rid):
        v = rs.view(g.actor, rid)
        return jsonify(view=v, risk=scorer.score(v["work"], reportdoc.full_text(v["work"])))

    # ---- editors: the Decision tab ----
    @app.get("/v1/staff/decision")
    @staff
    def decision_queue():
        return jsonify(items=ds.queue(g.actor))

    @app.get("/v1/staff/decision/<rid>")
    @staff
    def decision_pack(rid):
        return jsonify(ds.pack(g.actor, rid, request.args.get("override", "")))

    @app.post("/v1/staff/decision/<rid>/outreach")
    @staff
    def decision_outreach(rid):
        d, act = body(), body().get("action")
        if act == "add":
            return jsonify(id=ds.outreach_add(g.actor, rid, d.get("channel"), d.get("name"), d.get("contact"), d.get("purpose")))
        if act == "update":
            ds.outreach_update(g.actor, rid, str(d.get("id", "")), str(d.get("status", "")), str(d.get("note", "")), bool(d.get("remove")))
            return jsonify(ok=True)
        if act == "focus":
            return jsonify(added=ds.focus_group_to_letters(g.actor, rid))
        raise PolicyError("unknown outreach action")

    @app.post("/v1/staff/decision/<rid>/review")
    @staff
    def decision_review(rid):
        ds.review_save(g.actor, rid, body())
        return jsonify(ok=True)

    @app.post("/v1/staff/decision/<rid>/decide")
    @staff
    def decision_decide(rid):
        d = body()
        return jsonify(ds.decide(g.actor, rid, str(d.get("action", "")), str(d.get("notes", "")), str(d.get("override_reason", ""))))
