"""Service-to-service authentication: every internal request is signed with a shared secret (HMAC-SHA256) over the
method, path, query, body hash, a timestamp and a one-time nonce. Stale, altered or replayed requests are refused."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time


class AuthError(Exception):
    pass


class ServiceSigner:
    SKEW = 60

    def __init__(self, secret: str, clock=time.time):
        if len(secret.encode()) < 32:
            raise AuthError("the service secret must be at least 32 characters long")
        self._key, self._clock = secret.encode(), clock
        self._seen: dict = {}
        self._lock = threading.Lock()

    def _mac(self, ts: str, nonce: str, method: str, target: str, body: bytes) -> str:
        msg = f"{ts}\n{nonce}\n{method.upper()}\n{target}\n{hashlib.sha256(body).hexdigest()}"
        return hmac.new(self._key, msg.encode(), hashlib.sha256).hexdigest()

    def sign(self, method: str, target: str, body: bytes = b"") -> dict:
        ts, nonce = str(int(self._clock())), secrets.token_hex(8)
        return {"X-DFOT-Time": ts, "X-DFOT-Nonce": nonce, "X-DFOT-Sig": self._mac(ts, nonce, method, target, body)}

    def verify(self, method: str, target: str, body: bytes, headers) -> None:
        ts, nonce, sig = headers.get("X-DFOT-Time"), headers.get("X-DFOT-Nonce"), headers.get("X-DFOT-Sig")
        if not (ts and nonce and sig):
            raise AuthError("missing signature")
        try:
            sent = int(ts)
        except ValueError:
            raise AuthError("bad timestamp") from None
        now = self._clock()
        if abs(now - sent) > self.SKEW:
            raise AuthError("stale request")
        if not hmac.compare_digest(sig, self._mac(ts, nonce, method, target, body)):
            raise AuthError("bad signature")
        with self._lock:
            for n in [n for n, t in self._seen.items() if now - t > 2 * self.SKEW]:
                del self._seen[n]
            if nonce in self._seen:
                raise AuthError("replayed request")
            self._seen[nonce] = now
