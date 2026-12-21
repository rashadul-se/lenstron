#!/usr/bin/env python3
"""Keeps the SQLite database alive on Render's free plan, where the local disk is wiped on every restart.

    persist.py restore          before the app starts: download the latest backup if the local database is missing
    persist.py backup [--force] snapshot the database and upload it when it changed (--force: always)

Storage is any S3-compatible bucket (Cloudflare R2, Backblaze B2, AWS S3 ...): set BACKUP_S3_BUCKET, BACKUP_S3_KEY_ID,
BACKUP_S3_SECRET and, for non-AWS providers, BACKUP_S3_ENDPOINT. BACKUP_DIR (a folder) is used for local tests.
If neither is set, persistence is off and every command does nothing.

Safety rules: a failed restore stops the start (so an empty database can never overwrite a good backup); a snapshot is
taken with SQLite's backup API (consistent while the app writes); the previous backup is kept for an hour or more as
<name>.prev; backups are the encrypted fields of the database, so STORE_KEY (derived from APP_SECRET) must never change."""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

DB = Path(os.environ.get("STORE_DB", "/app/data/dfot.sqlite3"))
STATE = Path(os.environ.get("BACKUP_STATE", "/tmp/dfot-backup.stamp"))
KEY = "dfot.sqlite3"
PREV_AFTER = 3600   # seconds: refresh the ".prev" copy when it is older than this


class NotFound(Exception):
    pass


class DirStore:
    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def get(self, name: str, dest: Path) -> None:
        src = self.root / name
        if not src.exists():
            raise NotFound(name)
        shutil.copyfile(src, dest)

    def put(self, name: str, src: Path) -> None:
        tmp = self.root / (name + ".tmp")
        shutil.copyfile(src, tmp)
        os.replace(tmp, self.root / name)

    def age(self, name: str):
        p = self.root / name
        return time.time() - p.stat().st_mtime if p.exists() else None

    def copy(self, a: str, b: str) -> None:
        shutil.copyfile(self.root / a, self.root / b)


class S3Store:
    def __init__(self):
        import boto3
        from botocore.config import Config
        self.bucket = os.environ["BACKUP_S3_BUCKET"]
        self.prefix = os.environ.get("BACKUP_S3_PREFIX", "dfot").strip("/")
        self.client = boto3.client(
            "s3", endpoint_url=os.environ.get("BACKUP_S3_ENDPOINT") or None, region_name=os.environ.get("BACKUP_S3_REGION", "auto"),
            aws_access_key_id=os.environ["BACKUP_S3_KEY_ID"], aws_secret_access_key=os.environ["BACKUP_S3_SECRET"],
            config=Config(retries={"max_attempts": 5}, connect_timeout=10, read_timeout=60, s3={"addressing_style": "path"}))

    def _key(self, name: str) -> str:
        return f"{self.prefix}/{name}"

    @staticmethod
    def _missing(err) -> bool:
        return str(err.response.get("Error", {}).get("Code")) in ("404", "NoSuchKey", "NotFound")

    def get(self, name: str, dest: Path) -> None:
        from botocore.exceptions import ClientError
        try:
            self.client.download_file(self.bucket, self._key(name), str(dest))
        except ClientError as e:
            if self._missing(e):
                raise NotFound(name) from e
            raise

    def put(self, name: str, src: Path) -> None:
        self.client.upload_file(str(src), self.bucket, self._key(name))

    def age(self, name: str):
        from botocore.exceptions import ClientError
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=self._key(name))
        except ClientError as e:
            if self._missing(e):
                return None
            raise
        return time.time() - head["LastModified"].timestamp()

    def copy(self, a: str, b: str) -> None:
        self.client.copy_object(Bucket=self.bucket, Key=self._key(b), CopySource={"Bucket": self.bucket, "Key": self._key(a)})


def make_store():
    if os.environ.get("BACKUP_DIR"):
        return DirStore(os.environ["BACKUP_DIR"])
    if os.environ.get("BACKUP_S3_BUCKET"):
        return S3Store()
    return None


def _healthy(path: Path) -> bool:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            con.close()
    except sqlite3.Error:
        return False


def restore() -> int:
    store = make_store()
    if store is None:
        print("persistence is off (no BACKUP_S3_BUCKET or BACKUP_DIR); the database will not survive a restart")
        return 0
    if DB.exists() and DB.stat().st_size > 0:
        print("local database present; nothing to restore")
        return 0
    DB.parent.mkdir(parents=True, exist_ok=True)
    tmp = DB.with_name(DB.name + ".restore")
    found = False
    for name in (KEY, KEY + ".prev"):
        try:
            store.get(name, tmp)
        except NotFound:
            continue
        found = True
        if _healthy(tmp):
            os.replace(tmp, DB)
            print(f"restored the database from {name}")
            return 0
        print(f"backup {name} failed its integrity check; trying the older copy", file=sys.stderr)
    tmp.unlink(missing_ok=True)
    if found:
        print("backups exist but none could be read; refusing to start with an empty database", file=sys.stderr)
        return 1
    print("no backup yet; starting with an empty database")
    return 0


def _signature() -> str:
    parts = []
    for suffix in ("", "-wal"):
        p = Path(str(DB) + suffix)
        if p.exists():
            st = p.stat()
            parts.append(f"{st.st_mtime_ns}:{st.st_size}")
    return "|".join(parts)


def backup(force: bool = False) -> int:
    if not (os.environ.get("BACKUP_DIR") or os.environ.get("BACKUP_S3_BUCKET")) or not DB.exists():
        return 0
    sig = _signature()
    if not force and STATE.exists() and STATE.read_text() == sig:
        return 0                                   # nothing changed: do not even load the S3 library
    store = make_store()
    work = Path(tempfile.mkdtemp(dir=DB.parent))
    try:
        snap = work / "snapshot.sqlite3"
        src = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=15)
        dst = sqlite3.connect(snap)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        if not _healthy(snap):
            print("snapshot failed its integrity check; not uploading", file=sys.stderr)
            return 1
        prev_age = store.age(KEY + ".prev")
        if (prev_age is None or prev_age > PREV_AFTER) and store.age(KEY) is not None:
            store.copy(KEY, KEY + ".prev")
        store.put(KEY, snap)
        STATE.write_text(sig)
        print(f"backed up {snap.stat().st_size} bytes")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "restore":
        sys.exit(restore())
    if cmd == "backup":
        sys.exit(backup("--force" in sys.argv))
    sys.exit("usage: persist.py restore | backup [--force]")
