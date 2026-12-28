"""SQLite tuned for many concurrent readers and one writer.

WAL mode lets readers keep reading while a write happens. Each thread gets its own read-only connection; all writes are
serialised through one connection and one lock, so there is never a 'database is locked' race inside this service."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = [
    """
    CREATE TABLE articles(
        id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, section TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('draft','review','published','archived')),
        published_at TEXT, updated_at TEXT NOT NULL, words INTEGER NOT NULL DEFAULT 0,
        doc BLOB NOT NULL, head BLOB NOT NULL, vec BLOB);
    CREATE INDEX ix_articles_status_section ON articles(status, section, published_at DESC, id DESC);
    CREATE INDEX ix_articles_status_time ON articles(status, published_at DESC, id DESC);
    CREATE TABLE users(
        id INTEGER PRIMARY KEY, email_idx TEXT NOT NULL UNIQUE, email_enc BLOB NOT NULL, name_enc BLOB NOT NULL,
        pw_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('reader','reporter','editor','admin')),
        active INTEGER NOT NULL DEFAULT 1, failed INTEGER NOT NULL DEFAULT 0, locked_until TEXT, created_at TEXT NOT NULL);
    CREATE INDEX ix_users_role ON users(role, id);
    CREATE TABLE audit(
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor INTEGER, action TEXT NOT NULL, target TEXT, ok INTEGER NOT NULL);
    CREATE INDEX ix_audit_at ON audit(id DESC);
    """,
    """
    -- the 'National' section became "Hitchcock and Frankenstein's Globe"
    UPDATE articles SET section='Hitchcock and Frankenstein''s Globe' WHERE section='National';
    """
]


class Database:
    def __init__(self, path: str, busy_ms: int = 5000, cache_mb: int = 64, mmap_mb: int = 256):
        self._path = str(Path(path).resolve())
        self._busy, self._cache, self._mmap = busy_ms, cache_mb, mmap_mb
        self._wlock, self._local = threading.Lock(), threading.local()
        self._conns: list = []
        self._writer = self._connect(readonly=False)
        self._migrate()

    def _connect(self, readonly: bool) -> sqlite3.Connection:
        target = f"file:{self._path}?mode=ro" if readonly else f"file:{self._path}?mode=rwc"
        conn = sqlite3.connect(target, uri=True, check_same_thread=False, isolation_level=None, timeout=self._busy / 1000)
        conn.row_factory = sqlite3.Row
        pragmas = ["journal_mode=WAL", "synchronous=NORMAL", f"busy_timeout={self._busy}", "foreign_keys=ON", "secure_delete=ON", "temp_store=MEMORY",
                   f"cache_size=-{self._cache * 1024}", f"mmap_size={self._mmap * 1024 * 1024}", "wal_autocheckpoint=1000"]
        if readonly:
            pragmas = [p for p in pragmas if not p.startswith(("journal_mode", "wal_autocheckpoint"))] + ["query_only=ON"]
        for p in pragmas:
            conn.execute(f"PRAGMA {p}")
        self._conns.append(conn)
        return conn

    def checkpoint_truncate(self) -> None:
        """Moves everything in the write-ahead log into the database file and empties the log, so deleted content leaves no copy behind."""
        with self._wlock:
            self._writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _migrate(self) -> None:
        with self._wlock:
            version = self._writer.execute("PRAGMA user_version").fetchone()[0]
            for n, script in enumerate(MIGRATIONS[version:], start=version + 1):
                self._writer.executescript(f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version={n};\nCOMMIT;")

    @property
    def _reader(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._local.conn = self._connect(readonly=True)
        return conn

    def query(self, sql: str, params=()) -> list:
        return self._reader.execute(sql, params).fetchall()

    def one(self, sql: str, params=()):
        return self._reader.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self):
        with self._wlock:
            self._writer.execute("BEGIN IMMEDIATE")
            try:
                yield self._writer
                self._writer.execute("COMMIT")
            except BaseException:
                self._writer.execute("ROLLBACK")
                raise

    def optimise(self) -> None:
        with self._wlock:
            self._writer.execute("PRAGMA optimize")
            self._writer.execute("PRAGMA wal_checkpoint(PASSIVE)")

    def size_bytes(self) -> int:
        return Path(self._path).stat().st_size

    def close(self) -> None:
        for c in self._conns:
            try:
                c.close()
            except sqlite3.Error:
                pass
