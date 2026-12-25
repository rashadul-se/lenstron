"""Two small, privacy-preserving books.

views         anonymous daily totals of how often each story was opened: a day, a story and a number. No cookies, addresses or any identifier.
rpt_shingle   one-way fingerprints (hashes) of 8-word windows of committed reports, used to spot copying between reports. The words themselves are never stored here."""
import re

from flask import jsonify, request

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,120}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_HASHES = 20_000


def register(app, db, vault):
    with db.transaction() as c:
        c.execute("CREATE TABLE IF NOT EXISTS views(day TEXT NOT NULL, slug TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY(day, slug)) WITHOUT ROWID")
        c.execute("CREATE TABLE IF NOT EXISTS rpt_shingle(h INTEGER NOT NULL, rid TEXT NOT NULL, PRIMARY KEY(h, rid)) WITHOUT ROWID")
        cols = {r[1] for r in c.execute("PRAGMA table_info(nr_request)")} if c.execute("SELECT 1 FROM sqlite_master WHERE name='nr_request'").fetchone() else None
        if cols is not None and "decided" not in cols:                      # a book made by an earlier version gains the decision timestamp
            c.execute("ALTER TABLE nr_request ADD COLUMN decided TEXT")

    def body():
        d = request.get_json(silent=True, force=True)
        return d if isinstance(d, dict) else {}

    @app.post("/v1/views")
    def add_views():
        d = body()
        counts = d.get("counts")
        if not isinstance(d.get("day"), str) or not DAY.match(d["day"]) or not isinstance(counts, dict) or len(counts) > 500:
            return jsonify(error="invalid views"), 400
        rows = [(d["day"], slug, n) for slug, n in counts.items() if isinstance(slug, str) and SLUG.match(slug) and isinstance(n, int) and 0 < n < 10**7]
        with db.transaction() as c:
            c.executemany("INSERT INTO views(day, slug, n) VALUES(?,?,?) ON CONFLICT(day, slug) DO UPDATE SET n = n + excluded.n", rows)
        return jsonify(ok=True, stored=len(rows))

    @app.get("/v1/views")
    def get_views():
        since, until = request.args.get("since", "0000-00-00"), request.args.get("until", "9999-99-99")
        if not (DAY.match(since) and DAY.match(until)):
            return jsonify(error="dates look like 2026-12-24"), 400
        rows = db.query("SELECT day, SUM(n) FROM views WHERE day >= ? AND day <= ? GROUP BY day ORDER BY day DESC LIMIT 400", (since, until))
        return jsonify(days={r[0]: r[1] for r in rows})

    @app.post("/v1/shingles/add")
    def add_shingles():
        d = body()
        hashes = d.get("hashes")
        if not isinstance(d.get("rid"), str) or not isinstance(hashes, list) or len(hashes) > MAX_HASHES or not all(isinstance(h, int) for h in hashes):
            return jsonify(error="invalid fingerprints"), 400
        with db.transaction() as c:
            c.executemany("INSERT OR IGNORE INTO rpt_shingle(h, rid) VALUES(?,?)", [(h, d["rid"]) for h in hashes])
        return jsonify(ok=True)

    @app.post("/v1/shingles/match")
    def match_shingles():
        d = body()
        hashes = d.get("hashes")
        if not isinstance(hashes, list) or len(hashes) > MAX_HASHES or not all(isinstance(h, int) for h in hashes):
            return jsonify(error="invalid fingerprints"), 400
        found = {}
        for i in range(0, len(hashes), 500):                                 # stay far below SQLite's limit on bound values
            chunk = hashes[i:i + 500]
            for rid, n in db.query(f"SELECT rid, COUNT(*) FROM rpt_shingle WHERE h IN ({','.join('?' * len(chunk))}) AND rid != ? GROUP BY rid", (*chunk, d.get("exclude", ""))):  # nosec B608
                found[rid] = found.get(rid, 0) + n
        return jsonify(matches=[{"rid": rid, "n": n} for rid, n in sorted(found.items(), key=lambda kv: -kv[1])[:5]])
