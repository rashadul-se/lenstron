"""The business-logic service's HTTP API. Public reads and staff actions; every call from the web tier is signed, and staff calls
also carry the signed-in person's session token."""
from __future__ import annotations

import logging
import os
import threading
import time
from functools import wraps

from flask import Flask, g, jsonify, request

from dfot_common.logs import setup
from dfot_common.signing import AuthError, ServiceSigner
from dfot_common.transport import SignedClient, UpstreamError

from .auth_service import AuthService
from .domain.policy import Policy, PolicyError
from .news_service import NewsService
from .store_gateway import StoreError, StoreGateway

log = logging.getLogger("core")


def _err(message: str, code: int = 400):
    return jsonify(error=message), code


def _bootstrap_admin(auth: AuthService, email: str, password: str, attempts: int = 60, pause: float = 3.0) -> None:
    """Creates the first administrator. The store may still be starting (containers start in any order), so a failed try is
    repeated in the background instead of being given up on; the service itself starts at once."""
    def attempt() -> bool:
        try:
            if auth.bootstrap_admin(email, password):
                log.warning("first administrator created: remove BOOTSTRAP_ADMIN_* from the environment now")
            return True
        except PolicyError as e:                      # a bad email or password will not fix itself
            log.error("could not create the first administrator: %s", type(e).__name__)
            return True
        except (StoreError, UpstreamError) as e:
            log.warning("store not ready for the first administrator yet: %s", type(e).__name__)
            return False

    if attempt():
        return

    def retry() -> None:
        for _ in range(attempts):
            time.sleep(pause)
            if attempt():
                return
        log.error("gave up creating the first administrator after %d tries", attempts)

    threading.Thread(target=retry, name="bootstrap-admin", daemon=True).start()


from . import desk, extras, insights, inv


def create_app(store_client: SignedClient | None = None, service_secret: str | None = None, session_secret: str | None = None) -> Flask:
    setup("core")
    app = Flask("dfot_core")
    app.config["MAX_CONTENT_LENGTH"] = 1_200_000
    secret = service_secret or os.environ["SERVICE_SECRET"]
    signer = ServiceSigner(secret)
    client = store_client or SignedClient(f"http://{os.environ['STORE_HOSTPORT']}", signer)
    store, policy = StoreGateway(client), Policy()
    auth = AuthService(store, policy, session_secret or os.environ["SESSION_SECRET"])
    news = NewsService(store, policy, os.getenv("LEAN_LEXICON", ""))
    app.extensions["core"] = {"auth": auth, "news": news, "store": store}
    admin_email, admin_pw = os.getenv("BOOTSTRAP_ADMIN_EMAIL"), os.getenv("BOOTSTRAP_ADMIN_PASSWORD")
    if admin_email and admin_pw:
        _bootstrap_admin(auth, admin_email, admin_pw)

    @app.before_request
    def _service_auth():
        if request.path == "/healthz":
            return None
        target = request.path + ("?" + request.query_string.decode() if request.query_string else "")
        try:
            signer.verify(request.method, target, request.get_data(), request.headers)
        except AuthError:
            return _err("unauthorised", 401)
        return None

    def staff(fn):
        @wraps(fn)
        def wrapper(*a, **k):
            token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            g.actor = auth.verify_token(token) if token else None
            return fn(*a, **k) if g.actor else _err("sign in required", 401)
        return wrapper

    @app.errorhandler(PolicyError)
    def _policy(e):
        return _err(str(e), 400)

    @app.errorhandler(PermissionError)
    def _perm(e):
        return _err(str(e), 403)

    @app.errorhandler(StoreError)
    @app.errorhandler(UpstreamError)
    def _down(_):
        return _err("the data service is unavailable", 502)

    @app.errorhandler(413)
    def _big(_):
        return _err("request too large", 413)

    @app.errorhandler(500)
    def _boom(_):
        return _err("internal error", 500)

    def body() -> dict:
        data = request.get_json(silent=True, force=True)
        return data if isinstance(data, dict) else {}

    def page_arg() -> int:
        try:
            return int(request.args.get("page", 1))
        except ValueError:
            return 1

    @app.get("/healthz")
    def healthz():
        return jsonify(status="ok")

    # ---- public ----
    @app.get("/v1/public/meta")
    def meta():
        return jsonify(sections=list(policy.sections))

    @app.get("/v1/public/home")
    def home():
        return jsonify(news.home())

    @app.get("/v1/public/section/<name>")
    def section(name):
        found = news.section(name, page_arg())
        return jsonify(found) if found else _err("not found", 404)

    @app.get("/v1/public/article/<slug>")
    def article(slug):
        found = news.article(slug)
        return jsonify(found) if found else _err("not found", 404)

    @app.get("/v1/public/search")
    def search():
        return jsonify(hits=news.search(request.args.get("q", "")))

    # ---- staff ----
    @app.post("/v1/staff/login")
    def login():
        d = body()
        token, user = auth.login(str(d.get("email", "")), str(d.get("password", "")))
        return jsonify(token=token, user=user)

    extras.register(app, client, store, news, staff, session_secret or os.environ["SESSION_SECRET"])

    insights.register(app, client, store, news, staff)

    inv.register(app, client, store, news, staff, session_secret or os.environ["SESSION_SECRET"])
    desk.register(app, client, store, news, staff)

    @app.get("/v1/staff/queue")
    @staff
    def queue():
        return jsonify(items=news.queue(g.actor))

    @app.get("/v1/staff/article/<slug>")
    @staff
    def staff_article(slug):
        found = news.staff_article(g.actor, slug)
        return jsonify(found) if found else _err("not found", 404)

    @app.post("/v1/staff/articles")
    @staff
    def submit():
        draft = request.args.get("draft") == "1"
        if (request.content_type or "").split(";")[0] in ("application/xml", "text/xml"):
            slug = news.submit_xml(g.actor, request.get_data(as_text=True), draft)
        else:
            slug = news.submit(g.actor, body(), draft)
        client.json("POST", f"/v1/extras/{slug}", {"owner": g.actor["uid"]}, None)
        return jsonify(slug=slug), 201

    @app.post("/v1/staff/articles/<slug>/<target>")
    @staff
    def move(slug, target):
        if target not in ("review", "published", "archived", "draft"):
            return _err("unknown step", 404)
        return jsonify(status=news.move(g.actor, slug, target))

    @app.get("/v1/staff/stats")
    @staff
    def stats():
        return jsonify(news.stats(g.actor))

    @app.get("/v1/staff/audit")
    @staff
    def audit_log():
        return jsonify(items=news.audit_log(g.actor))

    @app.get("/v1/staff/users")
    @staff
    def users():
        news._require(g.actor, "users")
        return jsonify(store.list_users(100, max(0, int(request.args.get("offset", 0) or 0))))

    @app.post("/v1/staff/users")
    @staff
    def create_user():
        news._require(g.actor, "users")
        d = body()
        uid = auth.create_user(str(d.get("email", "")), str(d.get("name", "")), str(d.get("password", "")), str(d.get("role", "")))
        store.audit(g.actor["uid"], "user.create", str(uid), True)
        return jsonify(id=uid), 201

    @app.post("/v1/staff/users/<int:uid>/deactivate")
    @staff
    def deactivate(uid):
        news._require(g.actor, "users")
        if uid == g.actor["uid"]:
            raise PolicyError("you cannot deactivate your own account")
        ok = store.update_user(uid, active=0)
        auth.forget(uid)
        store.audit(g.actor["uid"], "user.deactivate", str(uid), ok)
        return jsonify(ok=ok) if ok else _err("not found", 404)

    @app.delete("/v1/staff/users/<int:uid>")
    @staff
    def erase(uid):
        news._require(g.actor, "users")
        if uid == g.actor["uid"]:
            raise PolicyError("you cannot erase your own account")
        ok = store.erase_user(uid)
        auth.forget(uid)
        store.audit(g.actor["uid"], "user.erase", str(uid), ok)
        return jsonify(ok=ok) if ok else _err("not found", 404)

    return app
