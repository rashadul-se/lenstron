"""The newsroom's request book: every request (an investigation sent to the editors, a tip, an assignment, a pull from an API) with its journey
request -> response -> ready -> published (or hold, declined, returned). Dates and states are plain so analytics can be counted in SQL;
headlines, notes and reasons are sealed like article text."""
import json
from datetime import datetime, timezone

from flask import jsonify, request

PERIODS = {"day": "substr({c},1,10)", "month": "substr({c},1,7)",
           "quarter": "substr({c},1,4) || '-Q' || ((CAST(substr({c},6,2) AS INTEGER) + 2) / 3)", "year": "substr({c},1,4)"}
STATES = ("request", "response", "ready", "hold", "declined", "returned", "published")
MAX_PAGE = 500


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def register(app, db, vault):
    with db.transaction() as c:
        c.execute("CREATE TABLE IF NOT EXISTS nr_request(id TEXT PRIMARY KEY, kind TEXT NOT NULL, case_id TEXT, reporter INTEGER, arrived TEXT NOT NULL, state TEXT NOT NULL,"
                  " category TEXT NOT NULL DEFAULT '', responded TEXT, published TEXT, serial INTEGER, slug TEXT, data BLOB NOT NULL, decided TEXT)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_nr_state ON nr_request(state, arrived DESC)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_nr_case ON nr_request(case_id)")

    def seal(obj, rid):
        return vault.seal("doc", json.dumps(obj, separators=(",", ":")).encode(), f"nr:{rid}")

    def row(r):
        return {"id": r["id"], "kind": r["kind"], "case_id": r["case_id"], "reporter": r["reporter"], "arrived": r["arrived"], "state": r["state"], "category": r["category"],
                "responded": r["responded"], "published": r["published"], "serial": r["serial"], "slug": r["slug"], "decided": r["decided"], "data": json.loads(vault.open("doc", r["data"], f"nr:{r['id']}"))}

    def body():
        d = request.get_json(silent=True, force=True)
        return d if isinstance(d, dict) else {}

    @app.post("/v1/newsroom/requests")
    def nr_create():
        d = body()
        if not isinstance(d.get("id"), str) or not isinstance(d.get("kind"), str):
            return jsonify(error="invalid request"), 400
        with db.transaction() as c:
            if c.execute("SELECT 1 FROM nr_request WHERE id=?", (d["id"],)).fetchone():
                return jsonify(error="exists"), 409
            c.execute("INSERT INTO nr_request(id, kind, case_id, reporter, arrived, state, category, data) VALUES(?,?,?,?,?,?,?,?)",
                      (d["id"], d["kind"], d.get("case_id"), d.get("reporter"), d.get("arrived") or _now(), "request", d.get("category", ""), seal(d.get("data") or {}, d["id"])))
        return jsonify(ok=True), 201

    @app.get("/v1/newsroom/requests")
    def nr_list():
        try:
            limit = max(1, min(MAX_PAGE, int(request.args.get("limit", 100))))
            offset = max(0, int(request.args.get("offset", 0)))
        except ValueError:
            return jsonify(error="invalid paging"), 400
        where, args = [], []
        states = [s for s in request.args.get("states", "").split(",") if s in STATES]
        if states:
            where.append(f"state IN ({','.join('?' * len(states))})"); args += states
        for key, col, op in (("since", "arrived", ">="), ("until", "arrived", "<")):
            if request.args.get(key):
                where.append(f"{col} {op} ?"); args.append(request.args[key])
        if request.args.get("case"):
            where.append("case_id=?"); args.append(request.args["case"])
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = db.query(f"SELECT * FROM nr_request {clause} ORDER BY arrived DESC, id LIMIT ? OFFSET ?", (*args, limit, offset))  # nosec B608: fixed column names, values bound
        return jsonify(items=[row(r) for r in rows])

    @app.get("/v1/newsroom/requests/<rid>")
    def nr_get(rid):
        r = db.one("SELECT * FROM nr_request WHERE id=?", (rid,))
        return jsonify(row(r)) if r else (jsonify(error="not found"), 404)

    @app.patch("/v1/newsroom/requests/<rid>")
    def nr_update(rid):
        d = body()
        with db.transaction() as c:
            r = c.execute("SELECT * FROM nr_request WHERE id=?", (rid,)).fetchone()
            if not r:
                return jsonify(error="not found"), 404
            if "expect_state" in d and r["state"] not in d["expect_state"]:
                return jsonify(error="already changed"), 409
            sets, args = [], []
            for key in ("state", "case_id", "category", "responded", "published", "slug", "arrived", "decided"):
                if key in d:
                    if key == "state" and d[key] not in STATES:
                        return jsonify(error="unknown state"), 400
                    sets.append(f"{key}=?"); args.append(d[key])
            if d.get("assign_serial"):                       # the next serial number of the year, in the same transaction as the publishing
                year = (d.get("published") or _now())[:4]
                n = c.execute("SELECT COALESCE(MAX(serial), 0) + 1 FROM nr_request WHERE substr(published,1,4)=?", (year,)).fetchone()[0]
                sets.append("serial=?"); args.append(n)
            if "data" in d:
                old = json.loads(vault.open("doc", r["data"], f"nr:{rid}"))
                sets.append("data=?"); args.append(seal({**old, **d["data"]}, rid))
            if sets:
                c.execute(f"UPDATE nr_request SET {', '.join(sets)} WHERE id=?", (*args, rid))  # nosec B608: fixed column names, values bound
        return jsonify(ok=True)

    @app.get("/v1/newsroom/analytics")
    def nr_analytics():
        period = PERIODS.get(request.args.get("period", "day"))
        if not period:
            return jsonify(error="period is day, month, quarter or year"), 400
        since, until = request.args.get("since", ""), request.args.get("until", "9999")
        try:
            offset = max(-840, min(840, int(request.args.get("offset", 0))))       # minutes east of UTC: days, months and years are counted on the newsroom's own clock
        except ValueError:
            return jsonify(error="offset is a whole number of minutes"), 400
        out = {}
        for key, col, extra in (("requests", "arrived", ""), ("responses", "responded", ""), ("published", "published", ""), ("held", "arrived", "AND state='hold'"),
                                ("declined", "arrived", "AND state='declined'")):
            expr = period.format(c=f"datetime({col}, '{offset:+d} minutes')")
            for p, n in db.query(f"SELECT {expr} AS p, COUNT(*) FROM nr_request WHERE {col} IS NOT NULL AND {col} >= ? AND {col} < ? {extra} GROUP BY p",  # nosec B608
                                 (since, until)):
                out.setdefault(p, dict.fromkeys(("requests", "responses", "published", "held", "declined"), 0))[key] = n
        return jsonify(rows=[{"period": p, **v} for p, v in sorted(out.items(), reverse=True)])
