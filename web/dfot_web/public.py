"""The newspaper readers see. Pages are cached for 30 seconds in memory and by browsers and CDNs, so a spike of readers costs one render."""
from __future__ import annotations

import re

from .extras import add_public
from .views import ViewCounter
from flask import Blueprint, Response, abort, render_template, request

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,90}$")


def make_public(core, cache, limiter, site):
    bp = Blueprint("public", __name__)

    @bp.before_request
    def _limit():
        if request.path != "/healthz" and not limiter.allow(request.remote_addr or "?"):
            return Response("Too many requests. Please slow down.", 429, {"Retry-After": "30"})
        return None

    def page(key, build):
        html, etag = cache.get_or_set(key, lambda: _pack(build()))
        if request.if_none_match.contains(etag):
            resp = Response(status=304)
        else:
            resp = Response(html, mimetype="text/html")
        resp.set_etag(etag)
        resp.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return resp

    def _pack(html: str) -> tuple:
        import hashlib
        return html, hashlib.sha1(html.encode()).hexdigest()[:20]          # noqa: S324 - a cache tag, not a security control

    @bp.get("/")
    def home():
        return page("home", lambda: render_template("public/home.html", data=core.home()))

    @bp.get("/section/<name>")
    def section(name):
        n = request.args.get("page", "1")
        n = int(n) if n.isdigit() else 1
        return page(f"sec:{name}:{n}", lambda: render_template("public/section.html", data=core.section(name, n)))

    @bp.get("/a/<slug>")
    def article(slug):
        if not SLUG.match(slug):
            abort(404)
        out = page(f"art:{slug}", lambda: render_template("public/article.html", a=core.article(slug), a_slug=slug, verdict=core._json("GET", f"/v1/public/stream/{slug}")["choice"], x=core._json("GET", f"/v1/public/extras/{slug}")))
        views.hit(slug)                                            # an anonymous daily total: no identifier of any kind
        return out

    views = ViewCounter(lambda counts: core._json("POST", "/v1/public/views", {"counts": counts}))

    @bp.record_once
    def _register_views(state):
        state.app.extensions["views"] = views

    add_public(bp, core)

    @bp.get("/search")
    def search():
        q = request.args.get("q", "").strip()[:200]
        hits = core.search(q) if len(q) >= 2 else []
        resp = Response(render_template("public/search.html", q=q, hits=hits), mimetype="text/html")
        resp.headers["Cache-Control"] = "public, max-age=30"
        return resp

    for route, template in (("privacy", "privacy"), ("terms", "terms"), ("license", "license")):
        bp.add_url_rule(f"/{route}", f"legal_{route}", (lambda t: lambda: page(f"legal:{t}", lambda: render_template(f"public/{t}.html")))(template))

    @bp.get("/about")
    def about():
        return page("about", lambda: render_template("public/about.html"))

    @bp.get("/robots.txt")
    def robots():
        return Response("User-agent: *\nDisallow: /staff\nAllow: /\n", mimetype="text/plain")

    @bp.get("/healthz")
    def healthz():
        return {"status": "ok"}

    return bp
