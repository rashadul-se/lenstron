"""Browser-facing protections: security headers, CSRF tokens, cookie settings."""
from __future__ import annotations

import hashlib
import hmac
import secrets

from flask import Request, Response

CSP = ("default-src 'none'; style-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; font-src 'self'; connect-src 'self'; media-src 'self'")


def apply_headers(resp: Response, req: Request, private: bool) -> Response:
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), payment=(), interest-cohort=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if req.is_secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if private:
        resp.headers["Cache-Control"] = "no-store"
    return resp


class Csrf:
    """Double-submit token: a random cookie plus a form field that is an HMAC of it. SameSite=Strict cookies back this up."""
    COOKIE = "dfot_csrf"

    def __init__(self, secret: str):
        self._key = secret.encode()

    def new_cookie(self) -> str:
        return secrets.token_urlsafe(24)

    def token(self, cookie: str) -> str:
        return hmac.new(self._key, cookie.encode(), hashlib.sha256).hexdigest()

    def valid(self, cookie: str | None, token: str | None) -> bool:
        return bool(cookie and token) and hmac.compare_digest(self.token(cookie), token)
