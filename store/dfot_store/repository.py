"""Repositories: the only place that turns rows into records. Everything sensitive is encrypted before it is written."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

import numpy as np

from dfot_common.crypto import Vault

from .database import Database
from .vector_index import DIM, VectorIndex

STATUSES = ("draft", "review", "published", "archived")
ROLES = ("reader", "reporter", "editor", "admin")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Conflict(Exception):
    pass


class ArticleRepository:
    def __init__(self, db: Database, vault: Vault, index: VectorIndex):
        self._db, self._vault, self._index = db, vault, index

    def put(self, slug: str, *, section: str, status: str, published_at: str | None, words: int, xml: str, head: dict,
            vector: bytes | None) -> None:
        if vector is not None and len(vector) != DIM:
            raise ValueError("bad vector length")
        doc = self._vault.seal("doc", xml.encode(), f"doc:{slug}")
        hd = self._vault.seal("head", json.dumps(head, separators=(",", ":")).encode(), f"head:{slug}")
        vec = self._vault.seal("vector", vector, f"vec:{slug}") if vector else None
        with self._db.transaction() as c:
            c.execute("""INSERT INTO articles(slug,section,status,published_at,updated_at,words,doc,head,vec)
                         VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET section=excluded.section,
                         status=excluded.status, published_at=excluded.published_at, updated_at=excluded.updated_at,
                         words=excluded.words, doc=excluded.doc, head=excluded.head, vec=COALESCE(excluded.vec, vec)""",
                      (slug, section, status, published_at, now_iso(), words, doc, hd, vec))
        if status == "published":
            stored = vector or self._stored_vector(slug)
            if stored:
                self._index.upsert(slug, stored)
        else:
            self._index.remove(slug)

    def _stored_vector(self, slug: str) -> bytes | None:
        row = self._db.one("SELECT vec FROM articles WHERE slug=?", (slug,))
        return self._vault.open("vector", row["vec"], f"vec:{slug}") if row and row["vec"] else None

    def get(self, slug: str) -> dict | None:
        row = self._db.one("SELECT slug,section,status,published_at,updated_at,words,doc,head FROM articles WHERE slug=?", (slug,))
        if not row:
            return None
        return {"slug": slug, "section": row["section"], "status": row["status"], "published_at": row["published_at"],
                "updated_at": row["updated_at"], "words": row["words"],
                "xml": self._vault.open("doc", row["doc"], f"doc:{slug}").decode(),
                "head": json.loads(self._vault.open("head", row["head"], f"head:{slug}"))}

    def _header(self, row) -> dict:
        head = json.loads(self._vault.open("head", row["head"], f"head:{row['slug']}"))
        return {"slug": row["slug"], "section": row["section"], "status": row["status"], "published_at": row["published_at"],
                "words": row["words"], **head}

    def headers(self, statuses: tuple, section: str | None, limit: int, offset: int) -> dict:
        marks = ",".join("?" * len(statuses))
        where, args = f"status IN ({marks})", list(statuses)
        if section:
            where, args = where + " AND section=?", args + [section]
        rows = self._db.query(f"SELECT slug,section,status,published_at,words,head FROM articles WHERE {where} "  # noqa: S608
                              "ORDER BY COALESCE(published_at, updated_at) DESC, id DESC LIMIT ? OFFSET ?", (*args, limit, offset))
        total = self._db.one(f"SELECT COUNT(*) n FROM articles WHERE {where}", args)["n"]  # noqa: S608
        return {"items": [self._header(r) for r in rows], "total": total}

    def search(self, vector: np.ndarray, k: int, exclude: str | None) -> list:
        hits = self._index.search(vector, k, exclude)
        if not hits:
            return []
        marks = ",".join("?" * len(hits))
        rows = {r["slug"]: r for r in self._db.query(
            f"SELECT slug,section,status,published_at,words,head FROM articles WHERE status='published' AND slug IN ({marks})",  # noqa: S608
            [s for s, _ in hits])}
        return [{**self._header(rows[s]), "score": round(score, 4)} for s, score in hits if s in rows]

    def load_index(self) -> int:
        n = 0
        for row in self._db.query("SELECT slug,vec FROM articles WHERE status='published' AND vec IS NOT NULL"):
            self._index.upsert(row["slug"], self._vault.open("vector", row["vec"], f"vec:{row['slug']}"))
            n += 1
        self._index.flush()
        return n

    def counts(self) -> dict:
        return {r["status"]: r["n"] for r in self._db.query("SELECT status, COUNT(*) n FROM articles GROUP BY status")}


class UserRepository:
    def __init__(self, db: Database, vault: Vault):
        self._db, self._vault = db, vault

    def create(self, email: str, name: str, pw_hash: str, role: str) -> int:
        email = email.strip().lower()
        idx = self._vault.blind(email)[0]
        with self._db.transaction() as c:
            try:
                cur = c.execute("INSERT INTO users(email_idx,email_enc,name_enc,pw_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                                (idx, b"", b"", pw_hash, role, now_iso()))
            except sqlite3.IntegrityError as e:
                raise Conflict("that email is already registered") from e
            uid = cur.lastrowid
            c.execute("UPDATE users SET email_enc=?, name_enc=? WHERE id=?",
                      (self._vault.seal("pii", email.encode(), f"user-email:{uid}"), self._vault.seal("pii", name.encode(), f"user-name:{uid}"), uid))
        return uid

    def _public(self, row) -> dict:
        uid = row["id"]
        return {"id": uid, "email": self._vault.open("pii", row["email_enc"], f"user-email:{uid}").decode(),
                "name": self._vault.open("pii", row["name_enc"], f"user-name:{uid}").decode(), "role": row["role"],
                "active": bool(row["active"]), "failed": row["failed"], "locked_until": row["locked_until"], "created_at": row["created_at"]}

    def by_email(self, email: str) -> dict | None:
        keys = self._vault.blind(email)
        row = self._db.one(f"SELECT * FROM users WHERE email_idx IN ({','.join('?' * len(keys))})", keys)  # noqa: S608
        return {**self._public(row), "pw_hash": row["pw_hash"]} if row else None

    def by_id(self, uid: int) -> dict | None:
        row = self._db.one("SELECT * FROM users WHERE id=?", (uid,))
        return self._public(row) if row else None

    def page(self, limit: int, offset: int) -> dict:
        rows = self._db.query("SELECT * FROM users WHERE active>=0 ORDER BY id LIMIT ? OFFSET ?", (limit, offset))
        return {"items": [self._public(r) for r in rows], "total": self._db.one("SELECT COUNT(*) n FROM users")["n"]}

    def update(self, uid: int, **fields) -> bool:
        allowed = {"active": int, "failed": int, "locked_until": lambda v: v, "role": lambda v: v, "pw_hash": lambda v: v}
        sets = {k: allowed[k](v) for k, v in fields.items() if k in allowed}
        if not sets:
            return False
        with self._db.transaction() as c:
            cur = c.execute(f"UPDATE users SET {','.join(f'{k}=?' for k in sets)} WHERE id=?", (*sets.values(), uid))  # noqa: S608
        return cur.rowcount > 0

    def erase(self, uid: int) -> bool:
        """Right to erasure: the person's name, email and password are destroyed and the account is closed."""
        with self._db.transaction() as c:
            cur = c.execute("UPDATE users SET email_idx=?, email_enc=?, name_enc=?, pw_hash='!', active=0, failed=0 WHERE id=? AND pw_hash!='!'",
                            (f"erased-{uid}", self._vault.seal("pii", b"erased", f"user-email:{uid}"),
                             self._vault.seal("pii", b"erased", f"user-name:{uid}"), uid))
        return cur.rowcount > 0

    def counts(self) -> dict:
        return {r["role"]: r["n"] for r in self._db.query("SELECT role, COUNT(*) n FROM users WHERE active=1 GROUP BY role")}


class AuditRepository:
    def __init__(self, db: Database):
        self._db = db

    def add(self, actor: int | None, action: str, target: str | None, ok: bool) -> None:
        with self._db.transaction() as c:
            c.execute("INSERT INTO audit(at,actor,action,target,ok) VALUES(?,?,?,?,?)", (now_iso(), actor, action[:60], (target or "")[:80], int(ok)))

    def recent(self, limit: int) -> list:
        return [dict(r) for r in self._db.query("SELECT at,actor,action,target,ok FROM audit ORDER BY id DESC LIMIT ?", (limit,))]
