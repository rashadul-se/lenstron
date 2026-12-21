#!/usr/bin/env python3
"""Seeds the encrypted SQLite store with 100,000 users and thousands of articles, then measures concurrent readers while a
writer keeps publishing. Test data only: users get a cheap placeholder hash (real accounts use scrypt).
    python scripts/benchmark_store.py [users] [articles] [threads] [seconds]"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "common"), str(ROOT / "store")]

import numpy as np  # noqa: E402

from dfot_common.crypto import Vault  # noqa: E402
from dfot_store.database import Database  # noqa: E402
from dfot_store.repository import ArticleRepository, UserRepository, now_iso  # noqa: E402
from dfot_store.vector_index import VectorIndex  # noqa: E402

USERS = int(sys.argv[1]) if len(sys.argv) > 1 else 100_000
ARTICLES = int(sys.argv[2]) if len(sys.argv) > 2 else 5_000
THREADS = int(sys.argv[3]) if len(sys.argv) > 3 else 16
SECONDS = float(sys.argv[4]) if len(sys.argv) > 4 else 8


def pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(len(values) * q))] * 1000


def main():
    path = os.path.join(tempfile.mkdtemp(), "bench.sqlite3")
    vault, db, index = Vault("k" * 40), None, VectorIndex(refresh_seconds=0.5)
    db = Database(path)
    users, arts = UserRepository(db, vault), ArticleRepository(db, vault, index)

    t0 = time.time()
    with db.transaction() as c:                                             # bulk load in one transaction
        for i in range(1, USERS + 1):
            email = f"user{i}@example.org"
            c.execute("INSERT INTO users(id,email_idx,email_enc,name_enc,pw_hash,role,created_at) VALUES(?,?,?,?,?,?,?)",
                      (i, vault.blind(email)[0], vault.seal("pii", email.encode(), f"user-email:{i}"),
                       vault.seal("pii", f"Reader {i}".encode(), f"user-name:{i}"), "x", "reader", now_iso()))
    print(f"seeded {USERS:,} users in {time.time() - t0:.1f}s")

    rng = np.random.default_rng(7)
    sections = ["National", "World", "Business", "Sports", "Tech", "Culture", "Opinion"]
    t0 = time.time()
    for i in range(ARTICLES):
        arts.put(f"story-{i:06d}", section=sections[i % 7], status="published", published_at=f"2026-12-{1 + i % 28:02d}T10:00:00Z", words=400,
                 xml="<article>" + "x" * 3000 + "</article>", head={"title": f"Story number {i}", "summary": "Summary text " * 5, "author": "Staff"},
                 vector=rng.integers(-127, 127, 256).astype(np.int8).tobytes())
    index.flush()
    print(f"seeded {ARTICLES:,} articles with vectors in {time.time() - t0:.1f}s; database {db.size_bytes() / 1e6:.0f} MB; index {len(index):,} vectors")
    q = rng.normal(size=256).astype(np.float32)

    ops = {"user lookup by email": lambda r: users.by_email(f"user{r.integers(1, USERS + 1)}@example.org"),
           "front page (20 headlines)": lambda r: arts.headers(("published",), None, 20, int(r.integers(0, 100)) * 20),
           "read one article": lambda r: arts.get(f"story-{r.integers(0, ARTICLES):06d}"),
           "similar articles (vector search)": lambda r: arts.search(q, 5, None)}
    stop = threading.Event()
    results = {k: [] for k in ops}
    lock, errors, writes = threading.Lock(), [], [0]

    def reader(n):
        r = np.random.default_rng(n)
        names = list(ops)
        while not stop.is_set():
            name = names[int(r.integers(0, len(names)))]
            t = time.perf_counter()
            try:
                ops[name](r)
            except Exception as e:                                          # noqa: BLE001
                errors.append(repr(e))
                continue
            with lock:
                results[name].append(time.perf_counter() - t)

    def writer():
        r = np.random.default_rng(99)
        n = 0
        while not stop.is_set():
            arts.put(f"live-{n:06d}", section="National", status="published", published_at=now_iso(), words=300, xml="<article/>",
                     head={"title": f"Live {n}", "summary": "", "author": "Desk"}, vector=r.integers(-127, 127, 256).astype(np.int8).tobytes())
            n += 1
            writes[0] = n
            time.sleep(0.05)

    threads = [threading.Thread(target=reader, args=(i,)) for i in range(THREADS)] + [threading.Thread(target=writer)]
    for t in threads:
        t.start()
    time.sleep(SECONDS)
    stop.set()
    for t in threads:
        t.join()
    total = sum(len(v) for v in results.values())
    print(f"\n{THREADS} concurrent readers + 1 writer for {SECONDS:.0f}s: {total / SECONDS:,.0f} reads/s, {writes[0]} articles published meanwhile, {len(errors)} errors")
    for name, v in results.items():
        if v:
            print(f"  {name:<34} {len(v) / SECONDS:>8,.0f}/s   median {pct(v, .5):6.2f} ms   p95 {pct(v, .95):6.2f} ms   p99 {pct(v, .99):6.2f} ms")
    if errors:
        print("first error:", errors[0])
    db.close()
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
