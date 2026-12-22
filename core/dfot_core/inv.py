"""Investigative reports: draft with commits, editor checks, risk score, publish, archive."""
import base64, hashlib, hmac, json, re, secrets, time
from flask import g, jsonify, request
from .domain.policy import PolicyError
from .extras import MAGIC
from .insights import EMOTIONS, NEG

OPTIONS = ["Convincing", "Needs more evidence", "Not convincing"]
http = lambda u: str(u or "").strip()[:500] if str(u or "").strip().startswith(("http://", "https://")) else ""

def clean(c):
    t = lambda v, n=4000: str(v or "").strip()[:n]
    def lines(v, n=300):
        v = v if isinstance(v, list) else str(v or "").splitlines()
        return [str(x).strip()[:n] for x in v if str(x).strip()][:20]
    def evidence(v):
        if isinstance(v, list):
            return v[:20]
        out = []
        for ln in str(v or "").splitlines()[:20]:
            p = [x.strip() for x in ln.split("|")]
            if len(p) >= 2 and http(p[1]):
                out.append({"cat": p[0][:60], "url": http(p[1]), "summary": " | ".join(p[2:])[:400]})
            elif ln.strip():
                out.append({"cat": "", "url": "", "summary": ln.strip()[:400]})
        return out
    cards = [{"title": t(x.get("title"), 120), "evidence": evidence(x.get("evidence")),
              "sources": {k: t((x.get("sources") or x).get(k), 600) for k in ("textbooks", "field", "industry", "corporate")},
              "findings": lines(x.get("findings")), "summary": t(x.get("summary"), 1000)} for x in (c.get("cards") or [])[:12]]
    P, K, Q = c.get("passes") or {}, c.get("conclusion") or {}, None
    return {"title": t(c.get("title"), 160), "sponsor": max(0, int(c.get("sponsor") or 0)), "key_text": t(c.get("key_text"), 2000),
            "key_wave": http(c.get("key_wave")), "cards": cards,
            "passes": {k: t(P.get(k), 2000) for k in ("summary", "sources", "strength", "competitors", "compare", "impact", "media_theory", "crisis_theory", "criminology")},
            "conclusion": {"propositions": lines(K.get("propositions"), 400), "arg_type": t(K.get("arg_type"), 200), "validity": t(K.get("validity"), 200),
                           "scope": "full report" if K.get("scope") == "full report" else "statements", "evidence": t(K.get("evidence"), 1500),
                           "support": [u for u in map(http, lines(K.get("support"), 500)) if u]}}

def risk(rec, votes):
    c, v = rec["content"], rec["validity"]
    text = " ".join([c["key_text"], *(x["summary"] + " ".join(x["findings"]) for x in c["cards"]), *c["passes"].values(), *c["conclusion"]["propositions"]])
    words = re.findall(r"[A-Za-z']+", text)
    vocab = NEG | {w for e in EMOTIONS.values() for w in e.split()}
    hits = sum(w.lower() in vocab or (len(w) > 3 and w.isupper()) for w in words) + text.count("!")
    stress = min(1, 100 * hits / max(1, len(words)) / 10)
    gap = (sum(not any(e["url"] for e in x["evidence"]) or not any(x["sources"].values()) for x in c["cards"]) / len(c["cards"])) if c["cards"] else 1
    if v:
        gap = (gap + sum(x["status"] != "confirmed" for x in v) / len(v)) / 2
    total = sum(votes)
    base = 0.4 * stress + 0.3 * gap
    against = (votes[1] * 0.5 + votes[2]) / total if total else None
    score = round(100 * (base + 0.3 * against if total else base / 0.7))
    mass = round(100 * (votes[0] - votes[2]) / total) if total else None
    impression = round(0.5 * (100 - score) + 0.5 * (50 + mass / 2)) if total else 100 - score
    return {"score": min(100, score), "band": "Low" if score < 35 else "Medium" if score < 60 else "High", "stress": round(100 * stress),
            "gap": round(100 * gap), "mass": mass, "votes": votes, "impression": impression}

def register(app, client, store, news, staff, secret):
    def call(method, path, payload=None):
        status, data = client.json(method, path, payload, None)
        if status == 409:
            raise PolicyError("this report was changed by someone else; reload the page")
        if status >= 300:
            raise PolicyError("could not save or read that")
        return data

    def load(rid):
        rec = call("GET", "/v1/meta/inv").get(rid)
        if not rec:
            raise PolicyError("no such report")
        return rec

    def votes(rid):
        poll = call("GET", f"/v1/extras/inv-{rid}")["poll"]
        return poll["votes"] if poll else [0, 0, 0]

    def put(rec, expect=None):
        call("POST", "/v1/meta/inv", {"slug": rec["id"], "data": rec, **({"expect": expect} if expect else {})})

    def view(rec):
        out = {k: v for k, v in rec.items() if k != "commits"}
        out["commits"] = [{k: v for k, v in x.items() if k != "content"} for x in rec["commits"]]
        out["risk"] = risk(rec, votes(rec["id"])) if rec["status"] in ("draft", "submitted") else rec.get("final")
        return out

    def commit(rec, msg):
        prev = rec["commits"][-1]["id"] if rec["commits"] else ""
        cid = hashlib.sha256((prev + json.dumps(rec["content"], sort_keys=True)).encode()).hexdigest()[:8]
        rec["commits"].append({"id": cid, "at": time.strftime("%Y-%m-%d %H:%M"), "by": g.actor["name"], "msg": (msg or "update")[:120], "content": rec["content"]})
        del rec["commits"][:-20]

    def editor():
        news._require(g.actor, "publish")

    @app.route("/v1/staff/inv", methods=["GET", "POST"])
    @staff
    def inv_list():
        news._require(g.actor, "submit")
        me, ed = g.actor["uid"], g.actor["role"] in ("editor", "admin")
        if request.method == "POST":
            d = request.get_json(force=True)
            content = clean({"title": d.get("title"), "sponsor": d.get("sponsor"), "key_text": d.get("key_text")})
            if not content["title"]:
                raise PolicyError("a report needs a title")
            rid = re.sub(r"[^a-z0-9]+", "-", content["title"].lower())[:40].strip("-") + "-" + secrets.token_hex(2)
            rec = {"id": rid, "owner": me, "name": g.actor["name"], "status": "draft", "content": content, "commits": [], "validity": [], "token": "", "override": ""}
            commit(rec, "initiate")
            put(rec)
            return jsonify(id=rid)
        return jsonify(rows=[{"id": r["id"], "title": r["content"]["title"], "status": r["status"], "name": r["name"]}
                             for r in call("GET", "/v1/meta/inv").values() if ed or r["owner"] == me])

    @app.route("/v1/staff/inv/<rid>", methods=["GET", "POST"])
    @staff
    def inv_one(rid):
        news._require(g.actor, "submit")
        rec, me, admin = load(rid), g.actor["uid"], g.actor["role"] == "admin"
        ed = g.actor["role"] in ("editor", "admin")
        mine = rec["owner"] == me
        if not (mine or ed):
            raise PermissionError("not your report")
        if request.method == "GET":
            return jsonify(view(rec) | {"me": mine, "editor": ed})
        d, step, st = request.get_json(force=True), None, rec["status"]
        step = d.get("step")
        need_owner = lambda *ok: (mine and st in ok) or (_ for _ in ()).throw(PolicyError("you cannot do that at this stage"))
        need_editor = lambda *ok: (editor(), (mine and not admin) and (_ for _ in ()).throw(PermissionError("someone else must review your report")),
                                   st in ok or (_ for _ in ()).throw(PolicyError("you cannot do that at this stage")))
        if step == "save":
            need_owner("draft")
            rec["content"] = clean(d["content"])
            commit(rec, d.get("msg"))
        elif step == "restore":
            need_owner("draft")
            snap = next((x for x in rec["commits"] if x["id"] == d.get("commit")), None)
            if not snap:
                raise PolicyError("no such commit")
            rec["content"] = clean(snap["content"])
            commit(rec, f"restore {snap['id']}")
        elif step == "submit":
            need_owner("draft")
            if not rec["content"]["cards"] or not rec["content"]["conclusion"]["propositions"]:
                raise PolicyError("add at least one card and one proposition first")
            rec["status"] = "submitted"
        elif step == "key_image":
            need_owner("draft")
            raw = base64.b64decode(d.get("data") or "")
            mime = next((t for k, t in MAGIC.items() if raw.startswith(k)), None)
            if not mime or len(raw) > 600_000:
                raise PolicyError("use a JPEG, PNG or WebP image up to 600 KB")
            for old in call("GET", f"/v1/extras/inv-{rid}")["images"]:
                call("POST", f"/v1/extras/inv-{rid}", {"owner": me, "remove": old["id"]})
            call("POST", f"/v1/extras/inv-{rid}", {"owner": me, "image": {"mime": mime, "data": d["data"], "caption": "key"}})
            return jsonify(ok=True)
        elif step == "community":
            if not (mine or ed) or st == "archived":
                raise PolicyError("you cannot do that at this stage")
            rec["token"] = rec["token"] or secrets.token_urlsafe(12)
            call("POST", f"/v1/extras/inv-{rid}", {"owner": me, "poll": {"question": f"Is this investigation convincing: {rec['content']['title']}", "options": OPTIONS}})
        elif step == "validity_add":
            need_editor("submitted")
            ch = d.get("channel")
            if ch not in ("email", "text", "call", "invite"):
                raise PolicyError("choose email, text, call or invite")
            rec["validity"].append({"channel": ch, "to": str(d.get("to", ""))[:120], "text": str(d.get("text", ""))[:600], "status": "requested"})
        elif step == "validity_mark":
            need_editor("submitted")
            rec["validity"][int(d["index"])]["status"] = "confirmed" if d.get("result") == "confirmed" else "unreachable"
        elif step == "return":
            need_editor("submitted")
            rec["status"] = "draft"
            commit(rec, "returned by editor: " + str(d.get("note", ""))[:80])
        elif step == "publish":
            need_editor("submitted")
            r = risk(rec, votes(rid))
            if r["score"] >= 60 and not str(d.get("override", "")).strip():
                raise PolicyError("risk is high: lower it, or write the reason for publishing anyway")
            rec.update(status="published", final=r, override=str(d.get("override", ""))[:300])
        elif step == "archive":
            need_editor("published")
            rec.update(status="archived", final=risk(rec, votes(rid)))
        else:
            raise PolicyError("unknown step")
        put(rec, expect=[st])
        return jsonify(ok=True)

    def image(rid, public):
        rec = load(rid)
        if public and rec["status"] not in ("published", "archived"):
            raise PolicyError("not published")
        imgs = call("GET", f"/v1/extras/inv-{rid}")["images"]
        if not imgs:
            raise PolicyError("no image")
        return jsonify(call("GET", f"/v1/media/inv-{rid}/{imgs[-1]['id']}"))

    @app.get("/v1/staff/inv/<rid>/image")
    @staff
    def inv_image(rid):
        news._require(g.actor, "submit")
        if load(rid)["owner"] != g.actor["uid"]:
            editor()
        return image(rid, False)

    @app.get("/v1/public/report/<rid>")
    def public_report(rid):
        rec = load(rid)
        if rec["status"] not in ("published", "archived"):
            raise PolicyError("not published")
        return jsonify(id=rid, name=rec["name"], content=rec["content"], risk=rec.get("final"), validity=sum(v["status"] == "confirmed" for v in rec["validity"]))

    @app.get("/v1/public/report/<rid>/image")
    def public_image(rid):
        return image(rid, True)

    @app.route("/v1/public/review/<rid>/<token>", methods=["GET", "POST"])
    def review(rid, token):
        rec = load(rid)
        if not rec["token"] or not hmac.compare_digest(rec["token"], token) or rec["status"] == "archived":
            raise PolicyError("this review link is not valid")
        if request.method == "POST":
            d = request.get_json(force=True)
            if not 0 <= int(d.get("choice", -1)) < 3:
                raise PolicyError("choose one of the options")
            voter = hmac.new(secret.encode(), f"inv-{rid}|{d.get('ip')}".encode(), hashlib.sha256).hexdigest()
            call("POST", f"/v1/extras/inv-{rid}", {"owner": rec["owner"], "voter": voter, "choice": int(d["choice"])})
        c = rec["content"]
        return jsonify(title=c["title"], key_text=c["key_text"], propositions=c["conclusion"]["propositions"], options=OPTIONS)
