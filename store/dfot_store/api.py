"""The storage service's HTTP API (JSON, every call signed). Business rules do NOT live here: this service only stores,
encrypts, indexes and returns data."""
from __future__ import annotations

import base64
import binascii
import logging
import os
import re

import numpy as np
from flask import Flask, jsonify, request

from dfot_common.crypto import Vault, VaultError
from dfot_common.logs import setup
from dfot_common.signing import AuthError, ServiceSigner

from .database import Database
from .repository import ROLES, STATUSES, ArticleRepository, AuditRepository, Conflict, UserRepository
from .vector_index import DIM, VectorIndex

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{2,90}$")
SECTION = re.compile(r"^[A-Za-z][A-Za-z '&-]{1,46}$")
log = logging.getLogger("store")


def _err(message: str, code: int = 400):
    return jsonify(error=message), code


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(request.args.get(name, default))))
    except ValueError:
        return default


from . import album, extras, newsroom, pulse, reports


def create_app(db_path: str | None = None, master: str | None = None, service_secret: str | None = None, previous: tuple = ()) -> Flask:
    setup("store")
    app = Flask("dfot_store")
    app.config["MAX_CONTENT_LENGTH"] = 2_000_000
    db = Database(db_path or os.getenv("STORE_DB", "/data/dfot.sqlite3"))
    old = previous or tuple(s for s in os.getenv("STORE_KEY_PREVIOUS", "").split(",") if s)
    vault = Vault(master or os.environ["STORE_KEY"], old)
    index = VectorIndex(refresh_seconds=float(os.getenv("STORE_INDEX_REFRESH", "0.5")))   # how stale a search may be after a write
    articles, users, audit = ArticleRepository(db, vault, index), UserRepository(db, vault), AuditRepository(db)
    extras.register(app, db, vault)
    reports.register(app, db, vault)
    newsroom.register(app, db, vault)
    pulse.register(app, db, vault)
    album.register(app, db, vault)
    signer = ServiceSigner(service_secret or os.environ["SERVICE_SECRET"])
    log.info("store ready", extra={"fields": {"vectors_loaded": articles.load_index()}})
    app.extensions["store"] = {"db": db, "articles": articles, "users": users, "audit": audit, "index": index}

    @app.before_request
    def _authenticate():
        if request.path == "/healthz":
            return None
        target = request.path + ("?" + request.query_string.decode() if request.query_string else "")
        try:
            signer.verify(request.method, target, request.get_data(), request.headers)
        except AuthError:
            return _err("unauthorised", 401)
        return None

    @app.errorhandler(413)
    def _too_big(_):
        return _err("request too large", 413)

    @app.errorhandler(404)
    def _missing(_):
        return _err("not found", 404)

    @app.errorhandler(VaultError)
    def _vault(_):
        log.error("a record could not be decrypted")
        return _err("record unreadable", 500)

    @app.errorhandler(500)
    def _boom(_):
        return _err("internal error", 500)

    def payload() -> dict | None:
        data = request.get_json(silent=True, force=True)
        return data if isinstance(data, dict) else None

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok", vectors=len(index))

    # ---- articles ----
    @app.put("/v1/articles/<slug>")
    def put_article(slug):
        d = payload()
        head = (d or {}).get("head")
        if not d or not SLUG.match(slug) or not isinstance(head, dict):
            return _err("invalid article")
        section, status, xml = d.get("section", ""), d.get("status", ""), d.get("xml", "")
        if not (SECTION.match(str(section)) and status in STATUSES and isinstance(xml, str) and 0 < len(xml) <= 1_000_000):
            return _err("invalid article")
        words = d.get("words", 0)
        published = d.get("published_at")
        if not isinstance(words, int) or not 0 <= words <= 200_000 or (published is not None and (not isinstance(published, str) or len(published) > 25)):
            return _err("invalid article")
        clean = {"title": str(head.get("title", ""))[:300], "summary": str(head.get("summary", ""))[:600], "author": str(head.get("author", ""))[:120]}
        vector = None
        if d.get("vector_b64"):
            try:
                vector = base64.b64decode(d["vector_b64"], validate=True)
            except (binascii.Error, ValueError):
                return _err("invalid vector")
            if len(vector) != DIM:
                return _err("invalid vector")
        articles.put(slug, section=section, status=status, published_at=published, words=words, xml=xml, head=clean, vector=vector)
        return jsonify(ok=True)

    @app.get("/v1/articles/<slug>")
    def get_article(slug):
        found = articles.get(slug) if SLUG.match(slug) else None
        return jsonify(found) if found else _err("not found", 404)

    @app.get("/v1/articles")
    def list_articles():
        statuses = tuple(s for s in request.args.get("status", "published").split(",") if s in STATUSES)
        section = request.args.get("section") or None
        if not statuses or (section and not SECTION.match(section)):
            return _err("invalid filter")
        return jsonify(articles.headers(statuses, section, _int("limit", 20, 1, 100), _int("offset", 0, 0, 100_000)))

    @app.post("/v1/vectors/search")
    def search():
        d = payload() or {}
        try:
            raw = base64.b64decode(d.get("vector_b64", ""), validate=True)
            vec = np.frombuffer(raw, dtype="<f4")
        except (binascii.Error, ValueError):
            return _err("invalid vector")
        if vec.size != DIM or not np.isfinite(vec).all():
            return _err("invalid vector")
        exclude = d.get("exclude") if isinstance(d.get("exclude"), str) else None
        k = d.get("k", 5) if isinstance(d.get("k", 5), int) else 5
        return jsonify(hits=articles.search(vec, max(1, min(k, 20)), exclude))

    # ---- users ----
    @app.post("/v1/users")
    def create_user():
        d = payload() or {}
        if not all(isinstance(d.get(k), str) and d.get(k) for k in ("email", "name", "pw_hash")) or d.get("role") not in ROLES:
            return _err("invalid user")
        try:
            return jsonify(id=users.create(d["email"][:200], d["name"][:120], d["pw_hash"][:300], d["role"])), 201
        except Conflict as e:
            return _err(str(e), 409)

    @app.post("/v1/users/lookup")
    def lookup_user():
        d = payload() or {}
        found = users.by_email(d["email"][:200]) if isinstance(d.get("email"), str) else None
        return jsonify(found) if found else _err("not found", 404)

    @app.get("/v1/users/<int:uid>")
    def get_user(uid):
        found = users.by_id(uid)
        return jsonify(found) if found else _err("not found", 404)

    @app.get("/v1/users")
    def list_users():
        return jsonify(users.page(_int("limit", 50, 1, 200), _int("offset", 0, 0, 10_000_000)))

    @app.patch("/v1/users/<int:uid>")
    def update_user(uid):
        d = payload() or {}
        if "role" in d and d["role"] not in ROLES:
            return _err("invalid role")
        return jsonify(ok=True) if users.update(uid, **d) else _err("not found", 404)

    @app.delete("/v1/users/<int:uid>")
    def erase_user(uid):
        return jsonify(ok=True) if users.erase(uid) else _err("not found", 404)

    # ---- audit, stats, upkeep ----
    @app.post("/v1/audit")
    def add_audit():
        d = payload() or {}
        if not isinstance(d.get("action"), str):
            return _err("invalid entry")
        actor = d.get("actor") if isinstance(d.get("actor"), int) else None
        audit.add(actor, d["action"], d.get("target") if isinstance(d.get("target"), str) else None, bool(d.get("ok", True)))
        return jsonify(ok=True), 201

    @app.get("/v1/audit")
    def recent_audit():
        return jsonify(items=audit.recent(_int("limit", 50, 1, 500)))

    @app.get("/v1/stats")
    def stats():
        return jsonify(articles=articles.counts(), users=users.counts(), vectors=len(index), db_bytes=db.size_bytes())

    @app.post("/v1/maintenance")
    def maintenance():
        db.optimise()
        return jsonify(ok=True)

    return app
