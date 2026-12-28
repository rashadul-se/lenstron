"""HTTP routes for the Reporter tab (develop, git commands, investigate, submit) and the Decision tab (editors)."""
from __future__ import annotations

import base64
import binascii
import os

from flask import g, jsonify, request

from .decision_service import DecisionService
from .domain import reasoning, reportdoc
from .domain.policy import PolicyError
from .domain.risk import RiskScorer
from .domain.clock import NewsroomClock
from .investigator import Investigator
from .album_service import AlbumService
from .casefile_service import CaseFileService
from .newsroom_service import KINDS, NewsroomService
from .pulse_service import PulseService
from .report_service import ReportService


def register(app, client, store, news, staff):
    rs = ReportService(store, client, news)
    ds = DecisionService(rs, news, risk_max=int(os.getenv("REPORT_RISK_MAX", "50")), lean_lexicon=os.getenv("LEAN_LEXICON", ""))
    inv, scorer = Investigator(news, os.getenv("LEAN_LEXICON", "")), RiskScorer()
    clock = NewsroomClock(os.getenv("NEWSROOM_TZ", "Asia/Dhaka"), os.getenv("NEWSROOM_OPEN", "18:00"), os.getenv("NEWSROOM_CLOSE", "01:00"))
    nr = NewsroomService(rs, ds, clock, enforce=os.getenv("NEWSROOM_ENFORCE", "1") != "0")
    cf, pu, ab = CaseFileService(rs, nr), PulseService(rs, nr), AlbumService(rs)
    app.extensions["reports"] = {"reports": rs, "decision": ds, "newsroom": nr, "casefile": cf, "pulse": pu, "album": ab}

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

    @app.put("/v1/staff/reports/<rid>/stage/<stage>")
    @staff
    def reports_stage(rid, stage):
        return jsonify(work=rs.save_stage(g.actor, rid, stage, body().get("data")))

    @app.post("/v1/staff/reports/<rid>/advance")
    @staff
    def reports_advance(rid):
        d = body()
        return jsonify(message=rs.advance(g.actor, rid, str(d.get("stage", "")), str(d.get("message", ""))))

    @app.get("/v1/staff/reports/<rid>/map")
    @staff
    def reports_map(rid):
        words = [w for w in request.args.get("words", "").split(",") if w.strip()] if "words" in request.args else None
        top = int(request.args["top"]) if request.args.get("top", "").isdigit() else 24
        return jsonify(rs.story_map(g.actor, rid, request.args.get("mode", ""), words, top))

    @app.get("/v1/staff/reasoning/template")
    @staff
    def reasoning_template():
        t = reasoning.template(request.args.get("form", ""))
        return jsonify(premises=t[0], conclusion=t[1]) if t else jsonify(premises=None, conclusion=None)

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
        try:
            meta = ds._auto_meta(v["work"])                           # what the published page would show: Dewey, political stream, Morse
        except Exception:                                             # a report too short to analyse has no preview yet
            meta = None
        return jsonify(view=v, risk=scorer.score(v["work"], reportdoc.full_text(v["work"])), meta=meta)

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

    # ---- priority, the readers' preview, and the newsroom ----
    @app.put("/v1/staff/reports/<rid>/priority")
    @staff
    def reports_priority(rid):
        return jsonify(message=rs.set_priority(g.actor, rid, body().get("level")))

    @app.get("/v1/staff/decision/<rid>/readers")
    @staff
    def decision_readers(rid):
        return jsonify(ds.readers_preview(g.actor, rid))

    @app.get("/v1/staff/newsroom")
    @staff
    def newsroom_home():
        rs._need(g.actor, "decide")
        by = {k: nr.requests(g.actor, (k,)) for k in ("request", "response", "ready", "hold")}
        return jsonify(clock=nr.status(), kinds=KINDS, **by)

    @app.get("/v1/staff/newsroom/history")
    @staff
    def newsroom_history():
        return jsonify(items=nr.history(g.actor, request.args.get("since", ""), request.args.get("until", "")))

    @app.get("/v1/staff/newsroom/analytics")
    @staff
    def newsroom_analytics():
        return jsonify(nr.analytics(g.actor, request.args.get("period", "day"), request.args.get("view", "all"), request.args.get("since", ""), request.args.get("until", "")))

    @app.get("/v1/staff/newsroom/requests/<qid>")
    @staff
    def newsroom_payload(qid):
        return jsonify(nr.payload(g.actor, qid))

    @app.post("/v1/staff/newsroom/requests")
    @staff
    def newsroom_create():
        d = body()
        return jsonify(id=nr.create(g.actor, d.get("kind"), d.get("headline"), d.get("reporter", ""), d.get("notes", ""), d.get("category", ""), d.get("location", ""))), 201

    @app.post("/v1/staff/newsroom/requests/<qid>/<action>")
    @staff
    def newsroom_action(qid, action):
        d = body()
        if action == "pull":
            return jsonify(message=nr.pull(g.actor, qid))
        if action == "push":
            return jsonify(message=nr.push(g.actor, qid))
        if action == "publish":
            return jsonify(nr.publish(g.actor, qid, str(d.get("override_reason", ""))))
        if action == "hold":
            return jsonify(message=nr.hold(g.actor, qid, d.get("reason")))
        if action == "release":
            return jsonify(message=nr.release(g.actor, qid))
        if action == "decline":
            return jsonify(message=nr.decline(g.actor, qid, d.get("reason")))
        raise PolicyError("unknown action")

    # ---- the case file, the pulse, the employees, and anonymous reader totals ----
    @app.get("/v1/staff/case/<any_id>")
    @staff
    def case_timeline(any_id):
        return jsonify(cf.timeline(g.actor, any_id))

    @app.get("/v1/staff/case/<any_id>/faces")
    @staff
    def case_faces(any_id):
        return jsonify(cf.faces(g.actor, any_id, request.args.get("kind", "")))

    @app.get("/v1/staff/pulse")
    @staff
    def staff_pulse():
        return jsonify(pu.pulse(g.actor))

    @app.get("/v1/staff/employees")
    @staff
    def staff_employees():
        return jsonify(pu.employees(g.actor, request.args.get("category", ""), request.args.get("sort", "score")))

    @app.get("/v1/staff/employees/<int:uid>")
    @staff
    def staff_employee(uid):
        return jsonify(pu.employee(g.actor, uid, request.args.get("category", ""), request.args.get("sort", "contribution")))

    @app.post("/v1/public/views")
    def public_views():
        return jsonify(stored=pu.record_views(body().get("counts")))

    # ---- the photo-journalism album ----
    @app.get("/v1/staff/reports/<rid>/album")
    @staff
    def album_view(rid):
        return jsonify(ab.view(g.actor, rid))

    @app.post("/v1/staff/reports/<rid>/album/photo")
    @staff
    def album_add(rid):
        d = body()
        try:
            raw = base64.b64decode(str(d.get("data", "")), validate=True)
        except (binascii.Error, ValueError):
            raise PolicyError("the picture could not be read") from None
        return jsonify(id=ab.add(g.actor, rid, str(d.get("name", "")), raw)), 201

    @app.put("/v1/staff/reports/<rid>/album")
    @staff
    def album_update(rid):
        d = body()
        ab.update(g.actor, rid, d.get("photos"), d.get("info"))
        return jsonify(ok=True)

    @app.post("/v1/staff/reports/<rid>/album/carry")
    @staff
    def album_carry(rid):
        return jsonify(message=ab.carry(g.actor, rid))

    @app.get("/v1/staff/reports/<rid>/album/<pid>")
    @staff
    def album_image(rid, pid):
        return jsonify(ab.image(g.actor, rid, pid))

    @app.delete("/v1/staff/reports/<rid>/album/<pid>")
    @staff
    def album_remove(rid, pid):
        ab.remove(g.actor, rid, pid)
        return jsonify(ok=True)
