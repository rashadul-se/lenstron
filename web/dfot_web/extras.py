"""Pages for images, polls and URL import. No scripts: the full-screen view is plain CSS."""
import base64
from decimal import Decimal
from flask import Response, g, redirect, render_template, request
from .core_client import Rejected

def add_public(bp, core):
    @bp.get("/media/<slug>/<mid>")
    def media(slug, mid):
        m = core._json("GET", f"/v1/public/media/{slug}/{mid}")
        return Response(base64.b64decode(m["data"]), mimetype=m["mime"], headers={"Cache-Control": "public, max-age=300"})

    @bp.get("/a/<slug>/poll")
    def results(slug):
        return render_template("public/poll.html", slug=slug, poll=core._json("GET", f"/v1/public/extras/{slug}")["poll"])

    @bp.post("/a/<slug>/poll")
    def vote(slug):
        choice = request.form.get("choice", "")
        if choice.isdigit():
            core._json("POST", f"/v1/public/vote/{slug}", {"choice": int(choice), "ip": request.remote_addr})
        return redirect(f"/a/{slug}/poll", 303)

def add_staff(bp, signed_in, core):
    @bp.route("/import", methods=["GET", "POST"])
    @signed_in
    def import_url():
        error = None
        if request.method == "POST":
            try:
                f = core._json("POST", "/v1/staff/import", {"url": request.form.get("url", "")}, token=g.token)
                return render_template("staff/article_form.html", error=None, f=f)
            except Rejected as e:
                if e.status in (401, 403):
                    raise
                error = str(e)
        return render_template("staff/import.html", error=error)

    @bp.route("/article/<slug>/extras", methods=["GET", "POST"])
    @signed_in
    def extras(slug):
        path, error = f"/v1/staff/extras/{slug}", None
        if request.method == "POST":
            f = request.form
            photo = request.files.get("photo")
            data = {"question": f.get("question", ""), "options": f.get("options", "").splitlines(),
                    "caption": f.get("caption", ""), "remove": f.get("remove", ""),
                    "data": base64.b64encode(photo.read(600_001)).decode() if photo and photo.filename else ""}
            try:
                core._json("POST", path, data, token=g.token)
                return redirect(f"/staff/article/{slug}/extras")
            except Rejected as e:
                if e.status in (401, 403):
                    raise
                error = str(e)
        return render_template("staff/extras.html", slug=slug, x=core._json("GET", path, token=g.token), error=error)

    @bp.route("/article/<slug>/finance", methods=["GET", "POST"])
    @signed_in
    def finance(slug):
        path, error, data = f"/v1/staff/finance/{slug}", None, None
        if request.method == "POST":
            try:
                amount = int(Decimal(request.form.get("amount", "")) * 100)
                core._json("POST", path, {"kind": request.form.get("kind"), "amount": amount, "note": request.form.get("note", "")}, token=g.token)
                return redirect(f"/staff/article/{slug}/finance")
            except (ArithmeticError, ValueError):
                error = "Enter the amount as a number."
        return render_template("staff/finance.html", slug=slug, x=core._json("GET", path, token=g.token), error=error)

    @bp.get("/analytics")
    @signed_in
    def analytics():
        return render_template("staff/analytics.html", x=core._json("GET", "/v1/staff/insights", token=g.token))

    @bp.route("/article/<slug>/stream", methods=["GET", "POST"])
    @signed_in
    def stream(slug):
        path = f"/v1/staff/stream/{slug}"
        if request.method == "POST":
            core._json("POST", path, {"choice": request.form.get("choice")}, token=g.token)
            return redirect(f"/staff/article/{slug}/stream?saved=1")
        return render_template("staff/stream.html", slug=slug, x=core._json("GET", path, token=g.token))

    @bp.route("/payouts", methods=["GET", "POST"])
    @signed_in
    def payouts():
        if request.method == "POST":
            f = request.form
            try:
                amount = int(Decimal(f.get("amount") or "0") * 100)
            except (ArithmeticError, ValueError):
                amount = 0
            core._json("POST", "/v1/staff/payouts", {"slug": f.get("slug"), "step": f.get("step"), "amount": amount}, token=g.token)
            return redirect("/staff/payouts")
        return render_template("staff/payouts.html", x=core._json("GET", "/v1/staff/payouts", token=g.token))
