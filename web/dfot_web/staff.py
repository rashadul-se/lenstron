"""The /staff area: newsroom and administration, kept completely apart from the public newspaper (own routes, templates, cookies,
cache rules and rate limit)."""
from __future__ import annotations

from datetime import datetime
from functools import wraps

from decimal import Decimal
from flask import Blueprint, Response, g, redirect, render_template, request

from .core_client import CoreDown, Rejected

SAMPLE = """<submission>
  <headline>Your headline here</headline>
  <section>National</section>
  <author>Reporter name</author>
  <location>Dhaka</location>
  <recorded>2026-12-19T10:30:00+06:00</recorded>
  <lang>en</lang>
  <abstract>One-line summary (optional).</abstract>
  <body>
    <p>First paragraph of the story. It needs at least eighty characters in total.</p>
    <p>Second paragraph.</p>
  </body>
</submission>"""
MESSAGES = {"submitted": "Story sent to the review queue.", "draft": "Draft saved.", "published": "Story published.",
            "archived": "Story archived.", "review": "Story moved to review.", "user": "Account created.",
            "deactivated": "Account deactivated.", "erased": "Account erased."}
COOKIE = "dfot_staff"


from .extras import add_staff
from .inv import add_staff as add_inv_staff


def make_staff(core, csrf, secure, login_limiter, roles, tz):
    bp = Blueprint("staff", __name__, url_prefix="/staff")

    @bp.before_request
    def _csrf():
        g.csrf_cookie = request.cookies.get(csrf.COOKIE) or csrf.new_cookie()
        g.csrf_new = csrf.COOKIE not in request.cookies
        if request.method == "POST" and not csrf.valid(request.cookies.get(csrf.COOKIE), request.form.get("csrf")):
            return Response("Your form expired. Go back, reload the page and try again.", 400)
        return None

    @bp.after_request
    def _cookie(resp):
        if g.get("csrf_new"):
            resp.set_cookie(csrf.COOKIE, g.csrf_cookie, httponly=True, secure=secure, samesite="Strict", path="/staff")
        return resp

    @bp.app_context_processor
    def _inject():
        return {"csrf_token": lambda: csrf.token(g.get("csrf_cookie", "")), "messages": MESSAGES}

    def signed_in(fn):
        @wraps(fn)
        def wrapper(*a, **k):
            token = request.cookies.get(COOKIE)
            if not token:
                return redirect("/staff/login")
            g.token = token
            try:
                return fn(*a, **k)
            except Rejected as e:
                if e.status == 401:
                    resp = redirect("/staff/login")
                    resp.delete_cookie(COOKIE, path="/staff")
                    return resp
                return render_template("staff/message.html", title="Not allowed" if e.status == 403 else "Could not do that", text=str(e)), e.status
            except CoreDown:
                return render_template("staff/message.html", title="Service unavailable", text="The newsroom service is not answering. Try again shortly."), 503
        return wrapper

    def back(msg: str) -> Response:
        return redirect(f"/staff?m={msg}")

    @bp.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            if not login_limiter.allow(request.remote_addr or "?"):
                return Response("Too many sign-in attempts. Wait a minute.", 429)
            try:
                data = core.login(request.form.get("email", ""), request.form.get("password", ""))
                resp = redirect("/staff")
                resp.set_cookie(COOKIE, data["token"], httponly=True, secure=secure, samesite="Strict", path="/staff", max_age=8 * 3600)
                return resp
            except Rejected as e:
                error = str(e)
            except CoreDown:
                error = "The newsroom service is not answering."
        return render_template("staff/login.html", error=error)

    @bp.post("/logout")
    def logout():
        resp = redirect("/staff/login")
        resp.delete_cookie(COOKIE, path="/staff")
        return resp

    @bp.get("")
    @signed_in
    def dashboard():
        try:
            stats = core.stats(g.token)
        except Rejected as e:
            if e.status != 403:
                raise
            stats = None
        return render_template("staff/dashboard.html", queue=core.queue(g.token), stats=stats, m=MESSAGES.get(request.args.get("m", "")))

    @bp.route("/article/new", methods=["GET", "POST"])
    @signed_in
    def new_article():
        error = None
        if request.method == "POST":
            f = request.form
            recorded = ""
            if f.get("recorded"):
                try:
                    recorded = datetime.fromisoformat(f["recorded"]).replace(tzinfo=tz).isoformat()
                except ValueError:
                    recorded = ""
            fields = {k: f.get(k, "") for k in ("headline", "section", "author", "abstract", "location", "body", "source")}
            fields.update(recorded=recorded, lang=f.get("lang", "en") or "en")
            try:
                payout = int(Decimal(f.get("payout", "").strip() or "0") * 100)
            except (ArithmeticError, ValueError):
                payout = -1
            try:
                if not 0 <= payout < 10**13:
                    raise Rejected("enter the payout as a positive number, or leave it empty", 400)
                slug = core.submit(g.token, fields, draft=f.get("action") == "draft")
                if payout:
                    try:
                        core._json("POST", "/v1/staff/payouts", {"slug": slug, "step": "claim", "amount": payout}, token=g.token)
                    except (Rejected, CoreDown):
                        return render_template("staff/message.html", title="Story saved, payout not claimed", text="Do not submit the story again. Claim it under Payouts after it is published.")
                failed, urls, caps = 0, f.getlist("image_url"), f.getlist("image_caption")
                for n in f.getlist("pick")[:6]:
                    try:
                        core._json("POST", f"/v1/staff/extras/{slug}", {"image_url": urls[int(n)], "caption": caps[int(n)]}, token=g.token)
                    except (Rejected, CoreDown, ValueError, IndexError):
                        failed += 1
                return redirect(f"/staff/article/{slug}/extras" + (f"?failed={failed}" if failed else ""))
            except Rejected as e:
                if e.status in (401, 403):
                    raise
                error = str(e)
        return render_template("staff/article_form.html", error=error, f={**request.form.to_dict(), "images": [{"url": u, "caption": c} for u, c in zip(request.form.getlist("image_url"), request.form.getlist("image_caption"))]})

    add_staff(bp, signed_in, core)
    add_inv_staff(bp, signed_in, core)

    @bp.route("/payload", methods=["GET", "POST"])
    @signed_in
    def payload():
        error = None
        if request.method == "POST":
            try:
                core.submit_xml(g.token, request.form.get("xml", ""), draft=request.form.get("action") == "draft")
                return back("submitted")
            except Rejected as e:
                if e.status in (401, 403):
                    raise
                error = str(e)
        return render_template("staff/payload.html", error=error, xml=request.form.get("xml", SAMPLE))

    @bp.get("/article/<slug>")
    @signed_in
    def view(slug):
        return render_template("staff/article.html", a=core.staff_article(g.token, slug))

    @bp.post("/article/<slug>/<target>")
    @signed_in
    def move(slug, target):
        if target not in ("review", "published", "archived", "draft"):
            return Response("Unknown step", 404)
        core.move(g.token, slug, target)
        return back(target)

    @bp.get("/users")
    @signed_in
    def users():
        return render_template("staff/users.html", data=core.users(g.token), roles=roles, error=None, m=MESSAGES.get(request.args.get("m", "")))

    @bp.post("/users")
    @signed_in
    def create_user():
        f = request.form
        try:
            core.create_user(g.token, f.get("email", ""), f.get("name", ""), f.get("password", ""), f.get("role", ""))
            return redirect("/staff/users?m=user")
        except Rejected as e:
            if e.status in (401, 403):
                raise
            return render_template("staff/users.html", data=core.users(g.token), roles=roles, error=str(e), m=None), 400

    @bp.post("/users/<int:uid>/<action>")
    @signed_in
    def user_action(uid, action):
        if action == "deactivate":
            core.deactivate(g.token, uid)
            return redirect("/staff/users?m=deactivated")
        if action == "erase":
            core.erase(g.token, uid)
            return redirect("/staff/users?m=erased")
        return Response("Unknown action", 404)

    @bp.get("/audit")
    @signed_in
    def audit():
        return render_template("staff/audit.html", items=core.audit(g.token), books=core._json("GET", "/v1/staff/statements", token=g.token))

    return bp
