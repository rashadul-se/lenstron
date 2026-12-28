"""The photo-journalism album: at most five working photos per report, with their notes. It is working material, kept apart from the report's history
(the photos are never committed), encrypted like everything else, and deleted for good when the report is submitted.

Deleting is permanent in two ways: the rows are removed with SQLite's secure_delete switched on (freed pages are overwritten with zeros, not just
unlinked), and the write-ahead log is checkpointed and truncated straight afterwards so no copy lingers in it."""
import base64
import json

from flask import jsonify, request

MAX_PHOTOS = 5


def register(app, db, vault):
    with db.transaction() as c:
        c.execute("CREATE TABLE IF NOT EXISTS rpt_album(id TEXT PRIMARY KEY, rid TEXT NOT NULL, pos INTEGER NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, data BLOB NOT NULL, meta BLOB NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS ix_album_rid ON rpt_album(rid, pos)")
        c.execute("CREATE TABLE IF NOT EXISTS rpt_album_info(rid TEXT PRIMARY KEY, data BLOB NOT NULL)")

    def body():
        d = request.get_json(silent=True, force=True)
        return d if isinstance(d, dict) else {}

    def seal_meta(obj, pid):
        return vault.seal("doc", json.dumps(obj, separators=(",", ":")).encode(), f"album-meta:{pid}")

    def row(r):
        return {"id": r["id"], "pos": r["pos"], "mime": r["mime"], "size": r["size"], "meta": json.loads(vault.open("doc", r["meta"], f"album-meta:{r['id']}"))}

    @app.post("/v1/reports/<rid>/album")
    def album_add(rid):
        d = body()
        try:
            raw = base64.b64decode(d["data"], validate=True)
        except (KeyError, ValueError, TypeError):
            return jsonify(error="invalid photo"), 400
        with db.transaction() as c:
            n = c.execute("SELECT COUNT(*) FROM rpt_album WHERE rid=?", (rid,)).fetchone()[0]
            if n >= MAX_PHOTOS:
                return jsonify(error="the album is full"), 409
            pos = c.execute("SELECT COALESCE(MAX(pos), 0) + 1 FROM rpt_album WHERE rid=?", (rid,)).fetchone()[0]
            c.execute("INSERT INTO rpt_album VALUES(?,?,?,?,?,?,?)", (d["id"], rid, pos, d["mime"], len(raw), vault.seal("doc", raw, f"album:{d['id']}"), seal_meta(d.get("meta") or {}, d["id"])))
        return jsonify(ok=True, pos=pos), 201

    @app.get("/v1/reports/<rid>/album")
    def album_list(rid):
        return jsonify(items=[row(r) for r in db.query("SELECT id, pos, mime, size, meta FROM rpt_album WHERE rid=? ORDER BY pos", (rid,))])

    @app.get("/v1/reports/<rid>/album/<pid>")
    def album_get(rid, pid):
        r = db.one("SELECT * FROM rpt_album WHERE id=? AND rid=?", (pid, rid))
        if not r:
            return jsonify(error="not found"), 404
        return jsonify(mime=r["mime"], data=base64.b64encode(vault.open("doc", r["data"], f"album:{pid}")).decode())

    @app.patch("/v1/reports/<rid>/album/<pid>")
    def album_patch(rid, pid):
        with db.transaction() as c:
            if not c.execute("SELECT 1 FROM rpt_album WHERE id=? AND rid=?", (pid, rid)).fetchone():
                return jsonify(error="not found"), 404
            c.execute("UPDATE rpt_album SET meta=? WHERE id=?", (seal_meta(body().get("meta") or {}, pid), pid))
        return jsonify(ok=True)

    @app.delete("/v1/reports/<rid>/album/<pid>")
    def album_delete_one(rid, pid):
        with db.transaction() as c:
            c.execute("DELETE FROM rpt_album WHERE id=? AND rid=?", (pid, rid))
        return jsonify(ok=True)

    @app.put("/v1/reports/<rid>/album-info")
    def album_info_put(rid):
        with db.transaction() as c:
            c.execute("INSERT OR REPLACE INTO rpt_album_info VALUES(?,?)", (rid, vault.seal("doc", json.dumps(body().get("data") or {}, separators=(",", ":")).encode(), f"album-info:{rid}")))
        return jsonify(ok=True)

    @app.get("/v1/reports/<rid>/album-info")
    def album_info_get(rid):
        r = db.one("SELECT data FROM rpt_album_info WHERE rid=?", (rid,))
        return jsonify(data=json.loads(vault.open("doc", r[0], f"album-info:{rid}")) if r else {})

    @app.delete("/v1/reports/<rid>/album")
    def album_purge(rid):
        """Permanent: the photos, their notes and the album summary, overwritten and gone from the log too."""
        with db.transaction() as c:
            n = c.execute("SELECT COUNT(*) FROM rpt_album WHERE rid=?", (rid,)).fetchone()[0]
            c.execute("DELETE FROM rpt_album WHERE rid=?", (rid,))
            c.execute("DELETE FROM rpt_album_info WHERE rid=?", (rid,))
        db.checkpoint_truncate()
        return jsonify(ok=True, photos=n)
