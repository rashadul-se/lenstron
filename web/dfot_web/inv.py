"""Investigations tab and the public report and community-review pages."""
import base64
from decimal import Decimal
from flask import Response, g, redirect, render_template, request
from .core_client import Rejected

def cents(text):
    try:
        return max(0, int(Decimal((text or "").strip() or "0") * 100))
    except (ArithmeticError, ValueError):
        raise Rejected("enter the amount as a number", 400)

def form_content(f):
    cards = [{"title": f.get(f"c{i}_title"), "evidence": f.get(f"c{i}_evidence"), "findings": f.get(f"c{i}_findings"), "summary": f.get(f"c{i}_summary"),
              "sources": {k: f.get(f"c{i}_{k}") for k in ("textbooks", "field", "industry", "corporate")}}
             for i in range(int(f.get("card_count") or 0))]
    if f.get("step") == "addcard":
        cards.append({})
    p = {k: f.get("p_" + k) for k in ("summary", "sources", "strength", "competitors", "compare", "impact", "media_theory", "crisis_theory", "criminology")}
    k = {x: f.get("k_" + x) for x in ("propositions", "arg_type", "validity", "scope", "evidence", "support")}
    return {"title": f.get("title"), "sponsor": cents(f.get("sponsor")), "key_text": f.get("key_text"), "key_wave": f.get("key_wave"),
            "cards": cards, "passes": p, "conclusion": k}

def img(data):
    return Response(base64.b64decode(data["data"]), mimetype=data["mime"], headers={"Cache-Control": "private, max-age=60"})

def add_staff(bp, signed_in, core):
    @bp.route("/reports", methods=["GET", "POST"])
    @signed_in
    def reports():
        if request.method == "POST":
            f = request.form
            r = core._json("POST", "/v1/staff/inv", {"title": f.get("title"), "sponsor": cents(f.get("sponsor")), "key_text": f.get("key_text")}, token=g.token)
            return redirect(f"/staff/reports/{r['id']}")
        return render_template("staff/reports.html", x=core._json("GET", "/v1/staff/inv", token=g.token))

    @bp.route("/reports/<rid>", methods=["GET", "POST"])
    @signed_in
    def report(rid):
        path = f"/v1/staff/inv/{rid}"
        if request.method == "POST":
            f, step = request.form, request.form.get("step")
            if step in ("save", "addcard", "submit_with_save"):
                body = {"step": "save", "content": form_content(f), "msg": f.get("msg", "")}
            elif step == "claim":
                core._json("POST", "/v1/staff/payouts", {"slug": f"inv-{rid}", "step": "claim", "amount": cents(f.get("amount"))}, token=g.token)
                return redirect(f"/staff/reports/{rid}")
            elif step == "key_image":
                p = request.files.get("photo")
                body = {"step": step, "data": base64.b64encode(p.read(600_001)).decode() if p and p.filename else ""}
            else:
                body = {"step": step, "commit": f.get("commit"), "channel": f.get("channel"), "to": f.get("to"), "text": f.get("text"),
                        "index": f.get("index"), "result": f.get("result"), "note": f.get("note"), "override": f.get("override")}
            core._json("POST", path, body, token=g.token)
            return redirect(f"/staff/reports/{rid}")
        return render_template("staff/report.html", r=core._json("GET", path, token=g.token), rid=rid)

    @bp.get("/reports/<rid>/image")
    @signed_in
    def report_image(rid):
        return img(core._json("GET", f"/v1/staff/inv/{rid}/image", token=g.token))

def add_public(bp, core):
    @bp.get("/report/<rid>")
    def public_report(rid):
        r = core._json("GET", f"/v1/public/report/{rid}")
        return render_template("public/report.html", r=r, c=r["content"], rid=rid)

    @bp.get("/report/<rid>/image")
    def public_report_image(rid):
        return img(core._json("GET", f"/v1/public/report/{rid}/image"))

    @bp.route("/review/<rid>/<token>", methods=["GET", "POST"])
    def review(rid, token):
        path = f"/v1/public/review/{rid}/{token}"
        done = False
        if request.method == "POST" and request.form.get("choice", "").isdigit():
            core._json("POST", path, {"choice": int(request.form["choice"]), "ip": request.remote_addr})
            done = True
        return render_template("public/review.html", x=core._json("GET", path), done=done)
