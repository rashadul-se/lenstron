"""The editor's political-stream conclusion, and reporters' payout claims."""
from flask import g, jsonify, request
from .domain.policy import PolicyError

STREAMS = {"auto": "Automatic estimate", "far_left": "Far left", "left": "Left", "centre": "Centre", "right": "Right",
           "far_right": "Far right", "none": "No political leaning", "hidden": "Hide the line"}

def register(app, client, store, news, staff):
    def call(method, path, payload=None):
        status, data = client.json(method, path, payload, None)
        if status == 409:
            raise PolicyError("this claim was already changed; reload the page")
        if status >= 300:
            raise PolicyError("could not save or read that")
        return data

    @app.get("/v1/public/stream/<slug>")
    def public_stream(slug):
        return jsonify(call("GET", "/v1/meta/stream").get(slug, {"choice": "auto"}))

    @app.route("/v1/staff/stream/<slug>", methods=["GET", "POST"])
    @staff
    def staff_stream(slug):
        news._require(g.actor, "publish")
        if not store.get_article(slug):
            raise PolicyError("no such story")
        if request.method == "POST":
            choice = request.get_json(force=True).get("choice")
            if choice not in STREAMS:
                raise PolicyError("choose a stream")
            call("POST", "/v1/meta/stream", {"slug": slug, "data": {"choice": choice, "by": g.actor["uid"]}})
        return jsonify(choice=call("GET", "/v1/meta/stream").get(slug, {}).get("choice", "auto"), options=STREAMS)

    @app.route("/v1/staff/payouts", methods=["GET", "POST"])
    @staff
    def payouts():
        news._require(g.actor, "submit")
        me, editor = g.actor["uid"], g.actor["role"] in ("editor", "admin")
        claims = call("GET", "/v1/meta/payout")
        stories = {i["slug"]: i["head"]["title"] if "head" in i else i.get("title", i["slug"])
                   for i in store.list_articles(("published",), limit=100)["items"]}
        def info(slug):
            if slug.startswith("inv-"):
                r = call("GET", "/v1/meta/inv").get(slug[4:])
                return (r["owner"], r["status"] in ("published", "archived")) if r else (0, False)
            a = store.get_article(slug)
            return (call("GET", f"/v1/extras/{slug}")["owner"] if a else 0), bool(a) and a["status"] == "published"
        owner = lambda slug: call("GET", f"/v1/extras/{slug}")["owner"]
        if request.method == "POST":
            d = request.get_json(force=True)
            slug, step = d.get("slug"), d.get("step")
            old = claims.get(slug)
            if step == "claim":
                amount = d.get("amount")
                holder = info(slug)[0]
                if holder != me and not (holder is None and slug in stories):
                    raise PolicyError("you can claim only your own story")
                if not isinstance(amount, int) or not 0 < amount < 10**13:
                    raise PolicyError("enter an amount above zero")
                call("POST", "/v1/meta/payout", {"slug": slug, "expect": [None, "rejected"],
                     "data": {"status": "claimed", "amount": amount, "uid": me, "name": g.actor["name"]}})
            else:
                news._require(g.actor, "publish")
                moves = {"approve": ("claimed", "approved", "bill"), "reject": ("claimed", "rejected", None), "paid": ("approved", "paid", "pay")}
                if step not in moves or not old:
                    raise PolicyError("unknown step")
                if old["uid"] == me and g.actor["role"] != "admin":
                    raise PermissionError("someone else must handle your own claim")
                before, after, kind = moves[step]
                if step == "approve" and not info(slug)[1]:
                    raise PolicyError("publish the story before approving its payout")
                body = {"slug": slug, "expect": [before], "data": {**old, "status": after}}
                if kind:
                    body["ledger"] = {"kind": kind, "amount": old["amount"], "note": f"Payout to {old['name']}"}
                call("POST", "/v1/meta/payout", body)
            return jsonify(ok=True)
        rows = []
        for slug in {**stories, **claims}:
            claim = claims.get(slug)
            if editor and claim or claim and claim["uid"] == me or slug in stories and owner(slug) in (None, me):
                rows.append({"slug": slug, "title": stories.get(slug, slug), "claim": claim, "published": slug in stories or info(slug)[1]})
        return jsonify(rows=rows, editor=editor)
