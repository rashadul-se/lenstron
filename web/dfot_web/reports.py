"""The Reporter tab (develop a report with git-style commands) and the Decision tab (editors). Server-rendered, no scripts:
every action is a form post, with CSRF tokens, and the rules are enforced in the core tier."""
from __future__ import annotations

import base64
import binascii
from decimal import Decimal, InvalidOperation

from flask import Response, g, redirect, render_template, request

from dfot_common import markup

from .core_client import Rejected

FLASH = "dfot_flash"
MEDIA_FIELDS = (("key_image_file", "key_image"), ("key_wave_file", "key_wave"), ("support_file", "support"))
THEORY_FIELDS = (("media_theory", "media_theory"), ("crisis_theory", "crisis_theory"), ("crim_theory", "crim_theory"))


def _cents(text: str, what: str) -> int:
    try:
        n = int((Decimal((text or "").strip() or "0") * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        raise Rejected(f"enter {what} as a number such as 1250.50", 400) from None
    if n < 0:
        raise Rejected(f"{what} cannot be negative", 400)
    return n


def _lines(text: str) -> list:
    return [l.strip() for l in (text or "").replace("\r", "").split("\n") if l.strip()]


def parse_doc(f) -> dict:
    """Turns the workbench form into a report document. The core tier validates it again."""
    cards = []
    for i in range(min(int(f.get("cards", "0") or 0) if (f.get("cards") or "0").isdigit() else 0, 30)):
        p = f"c{i}_"
        card = {k: f.get(p + k, "") for k in ("title", "category", "url", "evidence", "summary")}
        card.update({k: _lines(f.get(p + k, "")) for k in ("textbooks", "field", "corporate", "industry", "findings")})
        cards.append(card)
    return {"title": f.get("title", ""), "section": f.get("section", "National"), "sponsor": f.get("sponsor", ""),
            "sponsored_amount": _cents(f.get("sponsored_amount", ""), "the sponsored amount"), "key_text": f.get("key_text", ""), "body": f.get("body", ""),
            "key_image": f.get("key_image", ""), "key_wave": f.get("key_wave", ""), "cards": cards,
            "defence": {"summary": f.get("d_summary", ""), "sources": f.get("d_sources", ""), "strength": f.get("d_strength", ""), "competitors": f.get("d_competitors", ""),
                        "contrast": f.get("d_contrast", ""), "impact": f.get("d_impact", ""), **{dst: f.getlist(src) for src, dst in THEORY_FIELDS}},
            "conclusion": {"propositions": _lines(f.get("propositions", "")), "argument_types": f.getlist("argument_types"), "validity": f.get("validity", ""),
                           "form": f.get("form", "Full report"), "evidence": _lines(f.get("evidence", "")), "support": f.getlist("support"),
                           "formal_premises": _lines(f.get("formal_premises", "")), "formal_conclusion": f.get("formal_conclusion", "")},
            "requests": {"payout": _cents(f.get("payout", ""), "the payout"), "poll_question": f.get("poll_question", ""),
                         "poll_options": _lines(f.get("poll_options", "")), "focus_group": _lines(f.get("focus_group", ""))}}


def add_reports(bp, signed_in, core, secure: bool):
    from .app import options

    def flash(url: str, text: str, error: bool = False):
        resp = redirect(url)
        resp.set_cookie(FLASH, base64.urlsafe_b64encode((("e:" if error else "o:") + text[:300]).encode()).decode(), httponly=True, secure=secure,
                        samesite="Strict", path="/staff", max_age=60)
        return resp

    @bp.app_context_processor
    def _flash():
        raw, out = request.cookies.get(FLASH), None
        if raw:
            try:
                s = base64.urlsafe_b64decode(raw.encode()).decode()
                out = {"error": s.startswith("e:"), "text": s[2:]}
            except (binascii.Error, ValueError, UnicodeDecodeError):
                out = None
        return {"flash": out, "options": options()}

    @bp.after_request
    def _clear_flash(resp):
        if request.cookies.get(FLASH) and resp.status_code < 300:
            resp.delete_cookie(FLASH, path="/staff")
        return resp

    def api(method, path, payload=None, params=None):
        return core._json(method, path, payload, params, token=g.token)

    def failed(e: Rejected):
        if e.status in (401, 403):
            raise e
        return str(e)

    # ---------------- the Reporter tab ----------------
    @bp.get("/reports")
    @signed_in
    def reports_home():
        items = api("GET", "/v1/staff/reports")["items"]
        tab = request.args.get("tab", "develop")
        groups = {"develop": [i for i in items if i["state"] in ("draft", "changes")], "decision": [i for i in items if i["state"] in ("submitted", "publishing")],
                  "archive": [i for i in items if i["state"] in ("reviewed", "rejected")]}
        return render_template("staff/reports.html", tab=tab if tab in groups else "develop", groups=groups, record=api("GET", "/v1/staff/record"))

    @bp.post("/reports/new")
    @signed_in
    def reports_new():
        try:
            rid = api("POST", "/v1/staff/reports", {"title": request.form.get("title", ""), "fork": request.form.get("fork", "")})["id"]
            return flash(f"/staff/reports/{rid}", "Report started. Make your first commit when the draft is ready.")
        except Rejected as e:
            return flash("/staff/reports", failed(e), True)

    def workbench(rid, error=None, posted=None, status=200):
        v = api("GET", f"/v1/staff/reports/{rid}")
        if posted is not None:
            v["work"] = posted
        return render_template("staff/report_work.html", v=v, error=error, tab="work"), status

    @bp.get("/reports/<rid>")
    @signed_in
    def report_work(rid):
        return workbench(rid)[0]

    @bp.post("/reports/<rid>")
    @signed_in
    def report_work_post(rid):
        f, act = request.form, request.form.get("action", "save")
        try:
            doc = parse_doc(f)
            if act.startswith("delcard-") and act[8:].isdigit() and int(act[8:]) < len(doc["cards"]):
                del doc["cards"][int(act[8:])]
            if act == "addcard":
                doc["cards"].append({"title": "", "category": "", "url": "", "evidence": "", "summary": "", "textbooks": [], "field": [], "corporate": [], "industry": [], "findings": []})
            api("PUT", f"/v1/staff/reports/{rid}/work", {"doc": doc})
        except Rejected as e:
            return workbench(rid, error=failed(e), posted=locals().get("doc"), status=400)
        try:
            for field, role in MEDIA_FIELDS:                                     # files travel in the same form, so no text is lost
                up = request.files.get(field)
                if up and up.filename:
                    api("POST", f"/v1/staff/reports/{rid}/media", {"role": role, "name": up.filename, "data": base64.b64encode(up.read(800_001)).decode()})
            msg = {"save": "Working copy saved."}.get(act, "Working copy saved.")
            if act in ("commit", "commit_push", "submit"):
                if act != "submit":
                    msg = api("POST", f"/v1/staff/reports/{rid}/git", {"op": "commit", "message": f.get("message", "")})["message"]
                    if act == "commit_push":
                        msg += " " + api("POST", f"/v1/staff/reports/{rid}/git", {"op": "push"})["message"]
                else:
                    msg = api("POST", f"/v1/staff/reports/{rid}/submit")["message"]
                    return flash("/staff/reports?tab=decision", msg)
            if act == "preview":
                return redirect(f"/staff/reports/{rid}/preview")
            if act == "investigate":
                return redirect(f"/staff/reports/{rid}/investigate")
            return flash(f"/staff/reports/{rid}#" + ("cards" if act in ("addcard",) or act.startswith("delcard-") else "top"), msg)
        except Rejected as e:
            return flash(f"/staff/reports/{rid}", failed(e), True)

    @bp.post("/reports/<rid>/git")
    @signed_in
    def report_git(rid):
        f = request.form
        back = "/staff/reports/" + rid + ("/history" if f.get("next") == "history" else "")
        payload = {"op": f.get("op", ""), **{k: f.get(k, "") for k in ("message", "name", "source", "field", "side", "to", "at", "branch") if f.get(k)}}
        payload["switch"] = bool(f.get("switch"))
        try:
            return flash(back, api("POST", f"/v1/staff/reports/{rid}/git", payload)["message"])
        except Rejected as e:
            return flash(back, failed(e), True)

    @bp.get("/reports/<rid>/history")
    @signed_in
    def report_history(rid):
        v = api("GET", f"/v1/staff/reports/{rid}")
        a, b = request.args.get("a", "head"), request.args.get("b", "work")
        diff, error = None, None
        try:
            diff = api("GET", f"/v1/staff/reports/{rid}/diff", params={"a": a, "b": b})["items"]
        except Rejected as e:
            error = failed(e)
        return render_template("staff/report_history.html", v=v, log=api("GET", f"/v1/staff/reports/{rid}/log")["items"], diff=diff, a=a, b=b, error=error, tab="history")

    @bp.get("/reports/<rid>/media/<mid>")
    @signed_in
    def report_media(rid, mid):
        m = api("GET", f"/v1/staff/reports/{rid}/media/{mid}")
        name = "".join(ch for ch in m["name"] if ch.isalnum() or ch in "._- ")[:80] or "file"
        return Response(base64.b64decode(m["data"]), mimetype=m["mime"], headers={"Cache-Control": "private, no-store", "Content-Disposition": f'inline; filename="{name}"'})

    @bp.route("/reports/<rid>/investigate", methods=["GET", "POST"])
    @signed_in
    def report_investigate(rid):
        v, result, error = api("GET", f"/v1/staff/reports/{rid}"), None, None
        if request.method == "POST":
            try:
                result = api("POST", f"/v1/staff/reports/{rid}/investigate", {"prompt": request.form.get("prompt", ""), "url": request.form.get("url", "")})
            except Rejected as e:
                error = failed(e)
        return render_template("staff/report_investigate.html", v=v, result=result, error=error, prompt=request.form.get("prompt", ""), url=request.form.get("url", ""), tab="investigate")

    @bp.post("/reports/<rid>/card")
    @signed_in
    def report_card(rid):
        f = request.form
        try:
            n = api("POST", f"/v1/staff/reports/{rid}/card", {"card": {k: f.get(k, "") for k in ("title", "category", "url", "evidence")}})["cards"]
            return flash(f"/staff/reports/{rid}#cards", f"Added as evidence card {n}. Fill in its sources and findings, then commit.")
        except Rejected as e:
            return flash(f"/staff/reports/{rid}/investigate", failed(e), True)

    @bp.get("/reports/<rid>/preview")
    @signed_in
    def report_preview(rid):
        return render_template("staff/report_preview.html", p=api("GET", f"/v1/staff/reports/{rid}/preview"), tab="preview")

    # ---------------- the Decision tab ----------------
    @bp.get("/decision")
    @signed_in
    def decision_home():
        return render_template("staff/decision.html", items=api("GET", "/v1/staff/decision")["items"])

    @bp.get("/decision/<rid>")
    @signed_in
    def decision_review(rid):
        return render_template("staff/decision_review.html", p=api("GET", f"/v1/staff/decision/{rid}", params={"override": request.args.get("override", "")}))

    @bp.post("/decision/<rid>")
    @signed_in
    def decision_post(rid):
        f, act = request.form, request.form.get("action", "save")
        back = f"/staff/decision/{rid}"
        try:
            for oid in f.getlist("oid"):
                if "st-" + oid not in f and not f.get("rm-" + oid):
                    continue
                api("POST", f"/v1/staff/decision/{rid}/outreach", {"action": "update", "id": oid, "status": f.get("st-" + oid, ""), "note": f.get("nt-" + oid, ""), "remove": bool(f.get("rm-" + oid))})
            if f.get("o_name", "").strip() or f.get("o_purpose", "").strip():
                api("POST", f"/v1/staff/decision/{rid}/outreach", {"action": "add", "channel": f.get("o_channel"), "name": f.get("o_name"), "contact": f.get("o_contact"), "purpose": f.get("o_purpose")})
            review = {"card_verdicts": {k[2:]: f[k] for k in f if k.startswith("v-") and f[k]}, "legal": {k[3:]: f[k] for k in f if k.startswith("lg-") and f[k]},
                      "sources_ok": bool(f.get("sources_ok")), "theory_ok": bool(f.get("theory_ok")), **{k: f.get(k, "") for k in ("label", "rating", "legal_notes", "theory_notes", "mass_notes", "notes")}}
            api("POST", f"/v1/staff/decision/{rid}/review", review)
            if act == "focus":
                n = api("POST", f"/v1/staff/decision/{rid}/outreach", {"action": "focus"})["added"]
                return flash(back, f"{n} focus-group letter(s) added.")
            if act in ("publish", "changes", "reject"):
                res = api("POST", f"/v1/staff/decision/{rid}/decide", {"action": act, "notes": f.get("notes", ""), "override_reason": f.get("override_reason", "")})
                text = {"publish": f"Published. Impression score {res.get('impression')}. The report is archived in the reporter's tab.", "changes": "Sent back to the reporter with your notes.",
                        "reject": f"Rejected and archived with impression score {res.get('impression')}."}[act]
                return flash("/staff/decision", text)
            return flash(back, "Review saved.")
        except Rejected as e:
            return flash(back, failed(e), True)
