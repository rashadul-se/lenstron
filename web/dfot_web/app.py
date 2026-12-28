from __future__ import annotations

import os
from datetime import datetime
from zoneinfo import ZoneInfo

import re

from flask import Flask, Response, g, render_template, request
from markupsafe import Markup
from werkzeug.middleware.proxy_fix import ProxyFix

from dfot_common.cache import RateLimiter, TTLCache
from dfot_common import markup, report_choices as rc
from dfot_common.logs import setup
from dfot_common.signing import ServiceSigner
from dfot_common.transport import SignedClient

from . import morse_tree
from .core_client import CoreClient, CoreDown, NotFound
from .public import make_public
from .security import Csrf, apply_headers
from .staff import make_staff

COLOURS = {"far_left": "#1d4ed8", "left": "#60a5fa", "centre": "#9ca3af", "right": "#f87171", "far_right": "#b91c1c"}
LABELS = {"far_left": "Far left", "left": "Left", "centre": "Centre", "right": "Right", "far_right": "Far right"}


def render_markup(text: str) -> Markup:
    """The report text box language, escaped first by render_html, so the result is safe to mark as HTML."""
    return Markup(markup.render_html(text))  # noqa: S704  # nosec B704


def mins(m) -> str:
    n = int(round(abs(float(m or 0))))
    return f"{n // 60}h {n % 60:02d}m" if n >= 60 else f"{n}m"


def render_inline(text: str) -> Markup:
    """One line of the report markup (italics, bold, links) without a paragraph around it: for reference-list entries."""
    return Markup(re.sub(r"^<p>|</p>$", "", markup.render_html(text).strip()))  # noqa: S704  # nosec B704


def options() -> dict:
    return {"categories": rc.EVIDENCE_CATEGORIES, "source_kinds": rc.SOURCE_KINDS, "privacy": rc.PRIVACY_MODES, "likert": rc.LIKERT, "finding_validity": rc.FINDING_VALIDITY,
            "competitors": rc.COMPETITORS, "compare": rc.COMPARE_ITEMS, "contrast": rc.CONTRAST_ITEMS, "impact": rc.IMPACT_PERSPECTIVES, "media_theory": rc.MEDIA_THEORIES,
            "crisis_theory": rc.CRISIS_THEORIES, "crim_theory": rc.CRIM_THEORIES, "arg_forms": rc.ARGUMENT_FORMS, "reasoning": rc.REASONING_TYPES, "validity": rc.VALIDITY_TYPES,
            "argument_types": rc.ARGUMENT_TYPES, "scopes": rc.FORMS, "map_modes": rc.MAP_MODES, "media_kinds": rc.MEDIA_URL_KINDS,
            "photo_purposes": rc.PHOTO_PURPOSES, "publisher_kinds": rc.PUBLISHER_KINDS, "rights": rc.RIGHTS, "source_tiers": rc.SOURCE_TIERS, "claim_types": rc.CLAIM_TYPES, "verification": rc.VERIFICATION, "coi_flags": rc.COI_FLAGS,
            "presets": rc.COMMIT_PRESETS, "hold_reasons": rc.HOLD_REASONS, "decline_reasons": rc.DECLINE_REASONS, "change_notes": rc.CHANGE_NOTES, "reject_notes": rc.REJECT_NOTES}


def create_app(core_client: SignedClient | CoreClient | None = None, service_secret: str | None = None, web_secret: str | None = None) -> Flask:
    setup("web")
    app = Flask("dfot_web")
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config["MAX_CONTENT_LENGTH"] = 1_500_000
    tz = ZoneInfo(os.getenv("NEWSROOM_TZ", "Asia/Dhaka"))
    service_secret = service_secret or os.environ["SERVICE_SECRET"]
    if isinstance(core_client, CoreClient):
        core = core_client
    else:
        core = CoreClient(core_client or SignedClient(f"http://{os.environ['CORE_HOSTPORT']}", ServiceSigner(service_secret)))
    csrf = Csrf(web_secret or os.environ["WEB_SECRET"])
    secure = os.getenv("SECURE_COOKIES", "1") == "1"
    site = os.getenv("SITE_NAME", "Daily Flaws of Tomorrow")
    meta_cache = TTLCache(max_items=4, ttl=300)

    def sections() -> list:
        try:
            return meta_cache.get_or_set("sections", lambda: core.meta()["sections"])
        except CoreDown:
            return []

    def when(value: str) -> str:
        try:
            d = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
            return (d if d.tzinfo else d.replace(tzinfo=tz)).astimezone(tz).strftime("%d %b %Y, %H:%M")
        except ValueError:
            return ""

    def segments(pct: dict) -> list:
        x, out = 0.0, []
        for key in ("far_left", "left", "centre", "right", "far_right"):
            w = float(pct.get(key, 0))
            out.append({"key": key, "label": LABELS[key], "pct": int(w), "x": round(x, 2), "w": round(w, 2), "fill": COLOURS[key]})
            x += w
        return out

    app.jinja_env.filters.update(when=when, segments=segments, md=render_markup, md_inline=render_inline, mins=mins, money=lambda c: f"{(c or 0) / 100:,.2f}")
    app.jinja_env.globals.update(site_name=site, sections=sections, morse_tree=morse_tree.render, newsroom_tz=str(tz))

    app.register_blueprint(make_public(core, TTLCache(max_items=1024, ttl=30), RateLimiter(240, 60), site))
    app.register_blueprint(make_staff(core, csrf, secure, RateLimiter(10, 60), [r for r in ("reader", "reporter", "editor", "admin")], tz))

    @app.after_request
    def _headers(resp: Response):
        return apply_headers(resp, request, private=request.path.startswith("/staff"))

    @app.errorhandler(NotFound)
    @app.errorhandler(404)
    def _missing(_):
        return render_template("public/error.html", code=404, message="We could not find that page."), 404

    @app.errorhandler(CoreDown)
    def _down(_):
        return render_template("public/error.html", code=503, message="The newsroom is catching its breath. Please try again in a moment."), 503

    @app.errorhandler(413)
    def _big(_):
        return render_template("public/error.html", code=413, message="That upload is too large."), 413

    @app.errorhandler(500)
    def _boom(_):
        return render_template("public/error.html", code=500, message="Something went wrong on our side."), 500

    return app
