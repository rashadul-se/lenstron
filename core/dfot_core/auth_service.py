"""Staff sign-in: scrypt password hashes, lock-out after repeated failures, signed expiring session tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

from dfot_common.cache import TTLCache

from .domain.policy import Policy, PolicyError

SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class AuthService:
    def __init__(self, store, policy: Policy, session_secret: str, clock=time.time):
        if len(session_secret.encode()) < 32:
            raise PolicyError("the session secret must be at least 32 characters long")
        self._store, self._policy, self._key, self._clock = store, policy, session_secret.encode(), clock
        self._live = TTLCache(max_items=5000, ttl=30)
        self._dummy = self.hash_password("not-a-real-password-for-timing")

    # ---- passwords ----
    @staticmethod
    def hash_password(password: str) -> str:
        salt = os.urandom(16)
        raw = hashlib.scrypt(password.encode(), salt=salt, maxmem=2 ** 26, dklen=32, **SCRYPT)
        return f"scrypt${SCRYPT['n']}${SCRYPT['r']}${SCRYPT['p']}${_b64(salt)}${_b64(raw)}"

    @staticmethod
    def check_password(password: str, stored: str) -> bool:
        try:
            _, n, r, p, salt, want = stored.split("$")
            got = hashlib.scrypt(password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), maxmem=2 ** 26, dklen=32)
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(got, _unb64(want))

    # ---- accounts ----
    def create_user(self, email: str, name: str, password: str, role: str) -> int:
        if role not in self._policy.roles:
            raise PolicyError("unknown role")
        if not self._policy.password_ok(password):
            raise PolicyError("use a password of at least 12 characters with some variety")
        if "@" not in email or not name.strip():
            raise PolicyError("a name and a valid email are required")
        return self._store.create_user(email.strip().lower(), name.strip(), self.hash_password(password), role)

    def bootstrap_admin(self, email: str, password: str) -> bool:
        """Creates the first administrator from the environment, once. Returns True when it created one."""
        if self._store.find_user(email):
            return False
        self.create_user(email, "Administrator", password, "admin")
        return True

    # ---- sign-in ----
    def login(self, email: str, password: str) -> tuple:
        now = datetime.fromtimestamp(self._clock(), timezone.utc)
        user = self._store.find_user(email.strip().lower())
        stored = user["pw_hash"] if user else self._dummy              # same work whether or not the account exists
        good = self.check_password(password, stored) and bool(user)
        if user and user["locked_until"] and user["locked_until"] > now.strftime("%Y-%m-%dT%H:%M:%SZ"):
            self._store.audit(user["id"], "login.locked", None, False)
            raise PolicyError("too many attempts; try again later")
        if not good or not user["active"]:
            if user:
                failed = user["failed"] + 1
                lock = (now + timedelta(minutes=self._policy.lock_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ") if failed >= self._policy.lock_after else None
                self._store.update_user(user["id"], failed=failed, locked_until=lock)
                self._store.audit(user["id"], "login.failed", None, False)
            raise PolicyError("wrong email or password")
        if user["failed"]:
            self._store.update_user(user["id"], failed=0, locked_until=None)
        self._store.audit(user["id"], "login.ok", None, True)
        return self.issue_token(user), {k: user[k] for k in ("id", "name", "role")}

    def issue_token(self, user: dict) -> str:
        now = int(self._clock())
        claims = {"uid": user["id"], "role": user["role"], "iat": now, "exp": now + self._policy.session_hours * 3600, "jti": secrets.token_hex(6)}
        body = _b64(json.dumps(claims, separators=(",", ":")).encode())
        return f"v1.{body}.{_b64(hmac.new(self._key, body.encode(), hashlib.sha256).digest())}"

    def verify_token(self, token: str) -> dict | None:
        try:
            version, body, sig = token.split(".")
            if version != "v1" or not hmac.compare_digest(_unb64(sig), hmac.new(self._key, body.encode(), hashlib.sha256).digest()):
                return None
            claims = json.loads(_unb64(body))
        except (ValueError, TypeError):
            return None
        if claims.get("exp", 0) < self._clock():
            return None
        live = self._live.get_or_set(claims["uid"], lambda: self._store.get_user(claims["uid"]) or {})
        if not live or not live.get("active") or live.get("role") != claims["role"]:
            return None                                                # closed or changed accounts stop working within 30 s
        return {"uid": claims["uid"], "role": claims["role"], "name": live.get("name", "")}

    def forget(self, uid: int) -> None:
        self._live.set(uid, {}, ttl=0.001)
