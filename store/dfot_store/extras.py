"""Story extras: captioned images and one reader poll. Text and images are encrypted at rest."""
import base64, json, secrets
from flask import jsonify, request

def register(app, db, vault):
    with db.transaction() as c:
        c.execute("CREATE TABLE IF NOT EXISTS extras(slug TEXT PRIMARY KEY, owner INTEGER NOT NULL, poll BLOB)")
        c.execute("CREATE TABLE IF NOT EXISTS media(id TEXT PRIMARY KEY, slug TEXT NOT NULL, mime TEXT, caption BLOB, data BLOB)")
        c.execute("CREATE TABLE IF NOT EXISTS ballots(slug TEXT, voter TEXT, choice INTEGER, PRIMARY KEY(slug, voter))")
        c.execute("CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_DATE, slug TEXT, kind TEXT, amount INTEGER, note BLOB)")
        c.execute("CREATE TABLE IF NOT EXISTS meta(kind TEXT, slug TEXT, data BLOB, PRIMARY KEY(kind, slug))")
    seal = lambda b, k: vault.seal("doc", b, k)
    unseal = lambda b, k: vault.open("doc", b, k)

    @app.get("/v1/extras/<slug>")
    def get_extras(slug):
        row = db.one("SELECT owner, poll FROM extras WHERE slug=?", (slug,))
        poll = json.loads(unseal(row["poll"], f"poll:{slug}")) if row and row["poll"] else None
        if poll:
            votes = {r[0]: r[1] for r in db.query("SELECT choice, COUNT(*) FROM ballots WHERE slug=? GROUP BY choice", (slug,))}
            poll["votes"] = [votes.get(i, 0) for i in range(len(poll["options"]))]
        images = [{"id": r["id"], "caption": unseal(r["caption"], f"cap:{r['id']}").decode()}
                  for r in db.query("SELECT id, caption FROM media WHERE slug=? ORDER BY rowid", (slug,))]
        return jsonify(owner=row["owner"] if row else None, poll=poll, images=images)

    @app.post("/v1/extras/<slug>")
    def change_extras(slug):
        d = request.get_json(force=True)
        with db.transaction() as c:
            c.execute("INSERT OR IGNORE INTO extras(slug, owner) VALUES(?,?)", (slug, d["owner"]))
            if d.get("poll"):
                c.execute("UPDATE extras SET poll=? WHERE slug=?", (seal(json.dumps(d["poll"]).encode(), f"poll:{slug}"), slug))
                c.execute("DELETE FROM ballots WHERE slug=?", (slug,))
            if d.get("image"):
                i, m = secrets.token_hex(8), d["image"]
                c.execute("INSERT INTO media VALUES(?,?,?,?,?)", (i, slug, m["mime"], seal(m["caption"].encode(), f"cap:{i}"),
                          seal(base64.b64decode(m["data"]), f"img:{i}")))
            if d.get("remove"):
                c.execute("DELETE FROM media WHERE id=? AND slug=?", (d["remove"], slug))
            if "voter" in d:
                c.execute("INSERT OR IGNORE INTO ballots VALUES(?,?,?)", (slug, d["voter"], d["choice"]))
        return jsonify(ok=True)

    @app.get("/v1/media/<slug>/<mid>")
    def media(slug, mid):
        r = db.one("SELECT mime, data FROM media WHERE id=? AND slug=?", (mid, slug))
        if not r:
            return jsonify(error="not found"), 404
        return jsonify(mime=r["mime"], data=base64.b64encode(unseal(r["data"], f"img:{mid}")).decode())

    @app.route("/v1/ledger", methods=["GET", "POST"])
    def ledger():
        if request.method == "POST":
            d = request.get_json(force=True)
            with db.transaction() as c:
                c.execute("INSERT INTO ledger(slug,kind,amount,note) VALUES(?,?,?,?)",
                          (d["slug"], d["kind"], d["amount"], seal(d["note"].encode(), "ledger")))
            return jsonify(ok=True)
        return jsonify(items=[{**dict(r), "note": unseal(r["note"], "ledger").decode()}
                              for r in db.query("SELECT * FROM ledger ORDER BY id DESC")])

    @app.get("/v1/meta/<kind>/<slug>")
    def meta_one(kind, slug):
        row = db.one("SELECT data FROM meta WHERE kind=? AND slug=?", (kind, slug))
        return jsonify(json.loads(unseal(row[0], f"meta:{kind}:{slug}"))) if row else (jsonify(error="not found"), 404)

    @app.route("/v1/meta/<kind>", methods=["GET", "POST"])
    def meta(kind):
        read = lambda slug, blob: json.loads(unseal(blob, f"meta:{kind}:{slug}"))
        if request.method == "GET":
            return jsonify({r["slug"]: read(r["slug"], r["data"]) for r in db.query("SELECT slug, data FROM meta WHERE kind=?", (kind,))})
        d = request.get_json(force=True)
        slug = d["slug"]
        with db.transaction() as c:          # status check and ledger entry succeed or fail together
            row = c.execute("SELECT data FROM meta WHERE kind=? AND slug=?", (kind, slug)).fetchone()
            if "expect" in d and (read(slug, row[0]).get("status") if row else None) not in d["expect"]:
                return jsonify(error="already changed"), 409
            c.execute("INSERT OR REPLACE INTO meta VALUES(?,?,?)", (kind, slug, seal(json.dumps(d["data"]).encode(), f"meta:{kind}:{slug}")))
            if d.get("ledger"):
                e = d["ledger"]
                c.execute("INSERT INTO ledger(slug,kind,amount,note) VALUES(?,?,?,?)", (slug, e["kind"], e["amount"], seal(e["note"].encode(), "ledger")))
        return jsonify(ok=True)
