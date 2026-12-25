#!/usr/bin/env python3
"""Writes a .env file with fresh random secrets for local runs (never commit it). Use --force to replace an existing one."""
import os
import secrets
import sys

from _term import paint

path = ".env"
if os.path.exists(path) and "--force" not in sys.argv:
    sys.exit(".env already exists; use --force to replace it")
lines = [f"{k}={secrets.token_urlsafe(48)}" for k in ("APP_SECRET", "SERVICE_SECRET", "STORE_KEY", "SESSION_SECRET", "WEB_SECRET")]
lines += ["SECURE_COOKIES=0", "BOOTSTRAP_ADMIN_EMAIL=admin@example.com",
          f"BOOTSTRAP_ADMIN_PASSWORD={secrets.token_urlsafe(18)}", "NEWSROOM_TZ=Asia/Dhaka"]
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("\n".join(lines) + "\n")
print(paint("\u2714", "ok") + " wrote .env (permissions 600). Sign in at http://localhost:8080/staff with the admin email and password inside it.")
print(paint("!", "warn") + " SECURE_COOKIES=0 is for local http only: leave it out in production.")
print(paint("!", "warn") + " Keep STORE_KEY safe: the database cannot be read without it.")
