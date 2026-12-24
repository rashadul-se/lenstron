"""Organisational and editorial rules, kept in one place and hidden from every other layer."""
from __future__ import annotations

import re
import unicodedata
import secrets


class PolicyError(Exception):
    pass


class Policy:
    GLOBE = "Hitchcock and Frankenstein's Globe"
    LEGACY_SECTIONS = {"National": GLOBE}                      # the old name keeps working for old links, payloads and scripts
    __SECTIONS = (GLOBE, "World", "Business", "Sports", "Tech", "Culture", "Opinion")
    __PERMISSIONS = {
        "reader": frozenset(),
        "reporter": frozenset({"submit", "report"}),
        "editor": frozenset({"submit", "queue", "publish", "archive", "report", "decide"}),
        "admin": frozenset({"submit", "queue", "publish", "archive", "users", "audit", "stats", "report", "decide"}),
    }
    __FLOW = {"draft": {"review", "archived"}, "review": {"draft", "published", "archived"}, "published": {"archived"}, "archived": {"draft"}}
    __LOCK_AFTER, __LOCK_MINUTES, __SESSION_HOURS = 5, 15, 8

    @property
    def sections(self) -> tuple:
        return self.__SECTIONS

    def section_name(self, name) -> str:
        """The current name of a section (maps the legacy 'National' to the new menu name)."""
        return self.LEGACY_SECTIONS.get(name, name)

    @property
    def roles(self) -> tuple:
        return tuple(self.__PERMISSIONS)

    @property
    def lock_after(self) -> int:
        return self.__LOCK_AFTER

    @property
    def lock_minutes(self) -> int:
        return self.__LOCK_MINUTES

    @property
    def session_hours(self) -> int:
        return self.__SESSION_HOURS

    def can(self, role: str, permission: str) -> bool:
        return permission in self.__PERMISSIONS.get(role, frozenset())

    def can_move(self, current: str, target: str) -> bool:
        return target in self.__FLOW.get(current, set())

    @staticmethod
    def password_ok(pw: str) -> bool:
        return len(pw) >= 12 and len(set(pw)) >= 5

    @staticmethod
    def slugify(headline: str) -> str:
        base = unicodedata.normalize("NFKD", headline).encode("ascii", "ignore").decode()
        base = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:60].strip("-") or "story"
        return f"{base}-{secrets.token_hex(3)}"

    def check_submission(self, s: dict) -> dict:
        headline, body = str(s.get("headline", "")).strip(), str(s.get("body", "")).strip()
        if not 5 <= len(headline) <= 160:
            raise PolicyError("the headline must be 5 to 160 characters")
        if not 80 <= len(body) <= 50_000:
            raise PolicyError("the story must be 80 to 50,000 characters")
        s = {**s, "section": self.section_name(s.get("section"))}
        if s.get("section") not in self.__SECTIONS:
            raise PolicyError("unknown section")
        if s.get("section") == "Opinion" and not str(s.get("author", "")).strip():
            raise PolicyError("opinion pieces need a named author")
        if not re.fullmatch(r"[a-z]{2}(-[A-Za-z]{2,4})?", str(s.get("lang") or "en")):
            raise PolicyError("invalid language code")
        return {**s, "headline": headline, "body": body, "author": str(s.get("author", "")).strip()[:120],
                "abstract": str(s.get("abstract", "")).strip()[:600], "location": str(s.get("location", "")).strip()[:120],
                "lang": s.get("lang") or "en"}
