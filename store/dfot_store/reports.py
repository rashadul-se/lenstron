"""Report repositories: a git-like history for each report. The store only keeps and returns data (and refuses stale writes);
the rules about who may do what live in the core tier.

    rpt         one row per report: owner, state, current branch, working copy, desk notes (all sealed)
    rpt_commit  immutable commits (never updated or deleted): hash, parents, author, time, sealed message and document
    rpt_ref     branches, tags and the newsroom remote (origin/<branch>); changed only with a compare-and-swap
    rpt_media   key images, audio and video clips (sealed)
"""
import base64
import json
from datetime import datetime, timezone

from flask import jsonify, request

MAX_PAGE = 200


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def register(app, db, vault):
    with db.transaction() as c:
        c.execute("CREATE TABLE IF NOT EXISTS rpt(id TEXT PRIMARY KEY, owner INTEGER NOT NULL, state TEXT NOT NULL, branch TEXT NOT NULL,"
                  " created TEXT NOT NULL, updated TEXT NOT NULL, impression INTEGER, head BLOB NOT NULL, work BLOB, meta BLOB)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_rpt_owner ON rpt(owner, updated DESC)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_rpt_state ON rpt(state, updated DESC)")
        c.execute("CREATE TABLE IF NOT EXISTS rpt_commit(hash TEXT NOT NULL, rid TEXT NOT NULL, parent TEXT, parent2 TEXT, author INTEGER,"
                  " at TEXT NOT NULL, msg BLOB NOT NULL, doc BLOB NOT NULL, PRIMARY KEY(rid, hash))")
        c.execute("CREATE TABLE IF NOT EXISTS rpt_ref(rid TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL,"
                  " PRIMARY KEY(rid, kind, name))")
        c.execute("CREATE TABLE IF NOT EXISTS rpt_media(id TEXT PRIMARY KEY, rid TEXT NOT NULL, kind TEXT NOT NULL, mime TEXT NOT NULL,"
                  " size INTEGER NOT NULL, name BLOB NOT NULL, data BLOB NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_rpt_media ON rpt_media(rid)")

    def seal(purpose, obj, aad):
        return vault.seal(purpose, json.dumps(obj, separators=(",", ":")).encode(), aad)

    def unseal(purpose, blob, aad):
        return json.loads(vault.open(purpose, blob, aad)) if blob else None

    def body():
        d = request.get_json(silent=True, force=True)
        return d if isinstance(d, dict) else {}

    def refs_of(cur, rid):
        return [{"kind": r[0], "name": r[1], "hash": r[2]} for r in cur.execute("SELECT kind, name, hash FROM rpt_ref WHERE rid=? ORDER BY kind, name", (rid,))]

    def move_ref(c, rid, ref) -> bool:
        """Compare-and-swap: the ref moves only if it still points where the caller last saw it."""
        row = c.execute("SELECT hash FROM rpt_ref WHERE rid=? AND kind=? AND name=?", (rid, ref["kind"], ref["name"])).fetchone()
        if (row[0] if row else None) not in ref.get("expect", [None]):
            return False
        if ref.get("hash") is None:
            c.execute("DELETE FROM rpt_ref WHERE rid=? AND kind=? AND name=?", (rid, ref["kind"], ref["name"]))
        else:
            c.execute("INSERT OR REPLACE INTO rpt_ref VALUES(?,?,?,?)", (rid, ref["kind"], ref["name"], ref["hash"]))
        return True

    def header(r, full=False):
        out = {"id": r["id"], "owner": r["owner"], "state": r["state"], "branch": r["branch"], "created": r["created"], "updated": r["updated"],
               "impression": r["impression"], "head": unseal("head", r["head"], f"rpt-head:{r['id']}")}
        if full:
            out["work"] = unseal("doc", r["work"], f"rpt-work:{r['id']}")
            out["meta"] = unseal("doc", r["meta"], f"rpt-meta:{r['id']}") or {}
        return out

    @app.post("/v1/reports")
    def create_report():
        d = body()
        rid = d.get("id")
        if not isinstance(rid, str) or not isinstance(d.get("owner"), int):
            return jsonify(error="invalid report"), 400
        with db.transaction() as c:
            if c.execute("SELECT 1 FROM rpt WHERE id=?", (rid,)).fetchone():
                return jsonify(error="exists"), 409
            now = _now()
            c.execute("INSERT INTO rpt(id, owner, state, branch, created, updated, head, work, meta) VALUES(?,?,?,?,?,?,?,?,?)",
                      (rid, d["owner"], d.get("state", "draft"), d.get("branch", "main"), now, now, seal("head", d.get("head") or {}, f"rpt-head:{rid}"),
                       seal("doc", d.get("work") or {}, f"rpt-work:{rid}"), seal("doc", d.get("meta") or {}, f"rpt-meta:{rid}")))
        return jsonify(ok=True), 201

    @app.get("/v1/reports/<rid>")
    def get_report(rid):
        r = db.one("SELECT * FROM rpt WHERE id=?", (rid,))
        if not r:
            return jsonify(error="not found"), 404
        out = header(r, full=True)
        out["refs"] = refs_of(db._reader, rid)
        return jsonify(out)

    @app.get("/v1/reports")
    def list_reports():
        try:
            limit = max(1, min(MAX_PAGE, int(request.args.get("limit", 50))))
            offset = max(0, int(request.args.get("offset", 0)))
            owner = int(request.args["owner"]) if request.args.get("owner") else None
        except ValueError:
            return jsonify(error="invalid filter"), 400
        states = [s for s in request.args.get("states", "").split(",") if s]
        where, args = [], []
        if owner is not None:
            where.append("owner=?"); args.append(owner)
        if states:
            where.append(f"state IN ({','.join('?' * len(states))})"); args += states
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        rows = db.query(f"SELECT * FROM rpt {clause} ORDER BY updated DESC, id LIMIT ? OFFSET ?", (*args, limit, offset))  # nosec B608: clause is built from fixed column names and ? marks
        total = db.one(f"SELECT COUNT(*) FROM rpt {clause}", tuple(args))[0]  # nosec B608: same fixed clause
        return jsonify(items=[header(r) for r in rows], total=total)

    @app.patch("/v1/reports/<rid>")
    def update_report(rid):
        d = body()
        with db.transaction() as c:
            r = c.execute("SELECT state FROM rpt WHERE id=?", (rid,)).fetchone()
            if not r:
                return jsonify(error="not found"), 404
            if "expect_state" in d and r[0] not in d["expect_state"]:
                return jsonify(error="already changed"), 409
            sets, args = ["updated=?"], [_now()]
            for key in ("state", "branch", "impression"):
                if key in d:
                    sets.append(f"{key}=?"); args.append(d[key])
            if "head" in d:
                sets.append("head=?"); args.append(seal("head", d["head"], f"rpt-head:{rid}"))
            if "work" in d:
                sets.append("work=?"); args.append(seal("doc", d["work"], f"rpt-work:{rid}"))
            if "meta" in d:
                sets.append("meta=?"); args.append(seal("doc", d["meta"], f"rpt-meta:{rid}"))
            c.execute(f"UPDATE rpt SET {', '.join(sets)} WHERE id=?", (*args, rid))  # nosec B608: fixed column names, values bound
        return jsonify(ok=True)

    @app.post("/v1/reports/<rid>/commits")
    def add_commit(rid):
        d = body()
        if not all(isinstance(d.get(k), str) and d[k] for k in ("hash", "at", "message")) or not isinstance(d.get("doc"), dict):
            return jsonify(error="invalid commit"), 400
        with db.transaction() as c:
            if not c.execute("SELECT 1 FROM rpt WHERE id=?", (rid,)).fetchone():
                return jsonify(error="not found"), 404
            c.execute("INSERT OR IGNORE INTO rpt_commit VALUES(?,?,?,?,?,?,?,?)",
                      (d["hash"], rid, d.get("parent"), d.get("parent2"), d.get("author"), d["at"],
                       vault.seal("doc", d["message"].encode(), f"rpt-msg:{rid}:{d['hash']}"), seal("doc", d["doc"], f"rpt-doc:{rid}:{d['hash']}")))
            if d.get("ref") and not move_ref(c, rid, d["ref"]):
                return jsonify(error="already changed"), 409           # rolls the commit back too
        return jsonify(ok=True), 201

    @app.get("/v1/reports/<rid>/commits")
    def list_commits(rid):
        rows = db.query("SELECT hash, parent, parent2, author, at, msg FROM rpt_commit WHERE rid=? ORDER BY at DESC, rowid DESC LIMIT 1000", (rid,))
        return jsonify(items=[{"hash": r["hash"], "parent": r["parent"], "parent2": r["parent2"], "author": r["author"], "at": r["at"],
                               "message": vault.open("doc", r["msg"], f"rpt-msg:{rid}:{r['hash']}").decode()} for r in rows])

    @app.get("/v1/reports/<rid>/commits/<h>")
    def get_commit(rid, h):
        r = db.one("SELECT * FROM rpt_commit WHERE rid=? AND hash=?", (rid, h))
        if not r:
            return jsonify(error="not found"), 404
        return jsonify(hash=r["hash"], parent=r["parent"], parent2=r["parent2"], author=r["author"], at=r["at"],
                       message=vault.open("doc", r["msg"], f"rpt-msg:{rid}:{h}").decode(), doc=unseal("doc", r["doc"], f"rpt-doc:{rid}:{h}"))

    @app.post("/v1/reports/<rid>/refs")
    def change_ref(rid):
        d = body()
        if d.get("kind") not in ("branch", "tag", "remote") or not isinstance(d.get("name"), str):
            return jsonify(error="invalid ref"), 400
        with db.transaction() as c:
            if d.get("hash") and not c.execute("SELECT 1 FROM rpt_commit WHERE rid=? AND hash=?", (rid, d["hash"])).fetchone():
                return jsonify(error="no such commit"), 400
            if not move_ref(c, rid, {"kind": d["kind"], "name": d["name"], "hash": d.get("hash"), "expect": d.get("expect", [None])}):
                return jsonify(error="already changed"), 409
        return jsonify(ok=True)

    @app.post("/v1/reports/<rid>/media")
    def add_media(rid):
        d = body()
        try:
            raw = base64.b64decode(d["data"], validate=True)
        except (KeyError, ValueError, TypeError):
            return jsonify(error="invalid media"), 400
        with db.transaction() as c:
            c.execute("INSERT INTO rpt_media VALUES(?,?,?,?,?,?,?)", (d["id"], rid, d["kind"], d["mime"], len(raw),
                      vault.seal("doc", str(d.get("name", ""))[:120].encode(), f"rptm-name:{d['id']}"), vault.seal("doc", raw, f"rptm:{d['id']}")))
        return jsonify(ok=True), 201

    @app.get("/v1/reports/<rid>/media")
    def list_media(rid):
        rows = db.query("SELECT id, kind, mime, size, name FROM rpt_media WHERE rid=? ORDER BY rowid", (rid,))
        return jsonify(items=[{"id": r["id"], "kind": r["kind"], "mime": r["mime"], "size": r["size"],
                               "name": vault.open("doc", r["name"], f"rptm-name:{r['id']}").decode()} for r in rows])

    @app.get("/v1/reports/<rid>/media/<mid>")
    def get_media(rid, mid):
        r = db.one("SELECT * FROM rpt_media WHERE id=? AND rid=?", (mid, rid))
        if not r:
            return jsonify(error="not found"), 404
        return jsonify(mime=r["mime"], kind=r["kind"], name=vault.open("doc", r["name"], f"rptm-name:{mid}").decode(),
                       data=base64.b64encode(vault.open("doc", r["data"], f"rptm:{mid}")).decode())
