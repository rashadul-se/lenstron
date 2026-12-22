"""Finance statements and newsroom analytics. Sentiment and emotion are simple English word counts."""
import re
from flask import g, jsonify, request
from .domain.policy import PolicyError

# kind: (label, effect on each account)
KINDS = {"sale": ("Revenue received", {"cash": 1, "revenue": 1}), "cost": ("Expense paid", {"cash": -1, "expense": 1}),
         "invoice": ("Revenue owed to us", {"receivable": 1, "revenue": 1}), "collect": ("Money owed to us received", {"cash": 1, "receivable": -1}),
         "bill": ("Expense we owe", {"payable": 1, "expense": 1}), "pay": ("Bill paid", {"cash": -1, "payable": -1}),
         "equipment": ("Equipment bought", {"cash": -1, "equipment": 1}), "capital": ("Owner investment", {"cash": 1, "capital": 1}),
         "loan": ("Loan received", {"cash": 1, "loan": 1}), "repay": ("Loan repaid", {"cash": -1, "loan": -1})}
POS = set("win won success growth improve improved gain safe hope good great support relief benefit peace progress recover strong celebrate".split())
NEG = set("loss lost fail failed crisis death dead kill killed attack flood fire fear risk bad poor damage violence war decline protest corruption".split())
EMOTIONS = {"Joy": "happy joy celebrate win won proud delight", "Sadness": "sad death dead loss lost mourn grief victim",
            "Anger": "anger angry protest attack outrage violence corruption", "Fear": "fear risk danger threat panic warning flood",
            "Trust": "trust support agree confirm safe promise", "Surprise": "surprise sudden unexpected shock"}

def statements(items):
    t = dict.fromkeys("cash receivable equipment payable loan capital revenue expense".split(), 0)
    flow = dict.fromkeys(("Operating", "Investing", "Financing"), 0)
    for i in items:
        effect = KINDS[i["kind"]][1]
        for account, sign in effect.items():
            t[account] += sign * i["amount"]
        group = "Investing" if i["kind"] == "equipment" else "Financing" if i["kind"] in ("capital", "loan", "repay") else "Operating"
        flow[group] += effect.get("cash", 0) * i["amount"]
    profit = t["revenue"] - t["expense"]
    return {"Income statement": [("Revenue", t["revenue"]), ("Expenses", t["expense"]), ("Net profit", profit)],
            "Cash flow": [(k + " activities", v) for k, v in flow.items()] + [("Cash at end", t["cash"])],
            "Balance sheet": [("Cash", t["cash"]), ("Receivables", t["receivable"]), ("Equipment", t["equipment"]),
                              ("Total assets", t["cash"] + t["receivable"] + t["equipment"]), ("Payables", t["payable"]), ("Loans", t["loan"]),
                              ("Owner capital", t["capital"]), ("Retained profit", profit),
                              ("Total liabilities and equity", t["payable"] + t["loan"] + t["capital"] + profit)]}

def register(app, client, store, news, staff):
    def call(method, payload=None):
        status, data = client.json(method, "/v1/ledger", payload, None)
        if status >= 300:
            raise PolicyError("the ledger is unavailable")
        return data

    @app.route("/v1/staff/finance/<slug>", methods=["GET", "POST"])
    @staff
    def finance(slug):
        news._require(g.actor, "publish")
        if not store.get_article(slug):
            raise PolicyError("no such story")
        if request.method == "POST":
            d = request.get_json(force=True)
            amount = d.get("amount")
            if d.get("kind") not in KINDS or not isinstance(amount, int) or not 0 < abs(amount) < 10**13:
                raise PolicyError("choose a type and enter an amount")
            call("POST", {"slug": slug, "kind": d["kind"], "amount": amount, "note": str(d.get("note", ""))[:200]})
        items = [i for i in call("GET")["items"] if i["slug"] == slug]
        return jsonify(items=items, kinds={k: v[0] for k, v in KINDS.items()}, income=statements(items)["Income statement"])

    @app.get("/v1/staff/statements")
    @staff
    def all_statements():
        news._require(g.actor, "audit")
        return jsonify(statements(call("GET")["items"]))

    @app.get("/v1/staff/insights")
    @staff
    def insights():
        news._require(g.actor, "publish")
        listing = store.list_articles(("published",), limit=100)
        authors, keywords, emotions, stream = {}, {}, dict.fromkeys(EMOTIONS, 0), {}
        stories, political = [], 0
        verdicts = client.json("GET", "/v1/meta/stream", None, None)[1]
        for item in listing["items"]:
            a = news.article(item["slug"])
            if not a:
                continue
            an = a["analytics"]
            words = re.findall(r"[a-z]+", " ".join(a["paragraphs"]).lower())
            p, n = sum(w in POS for w in words), sum(w in NEG for w in words)
            score = round(100 * (p - n) / (p + n)) if p + n else 0
            stories.append({"title": a["headline"], "slug": item["slug"], "words": an["words"], "score": score})
            r = authors.setdefault(a.get("author") or "Staff", [0, 0, 0])
            r[0], r[1], r[2] = r[0] + 1, r[1] + an["words"], r[2] + score
            for word, _ in an["keywords"][:8]:
                keywords[word] = keywords.get(word, 0) + 1
            for name, vocab in EMOTIONS.items():
                emotions[name] += sum(w in vocab.split() for w in words)
            choice = verdicts.get(item["slug"], {}).get("choice", "auto")
            pct = {choice: 100} if choice not in ("auto", "none", "hidden") else {}
            if choice == "auto" and an.get("stream") and an["stream"].get("political"):
                pct = an["stream"]["pct"]
            political += bool(pct)
            for k, v in pct.items():
                stream[k] = stream.get(k, 0) + v
        done = [r for r in client.json("GET", "/v1/meta/inv", None, None)[1].values() if r["status"] in ("published", "archived") and r.get("final")]
        reports = [{"title": r["content"]["title"], "name": r["name"], "risk": r["final"]["score"], "impression": r["final"]["impression"], "status": r["status"]} for r in done]
        return jsonify(reports=reports, total=listing["total"], stories=stories, political=political,
                       reporters=[{"name": k, "stories": v[0], "words": v[1], "score": round(v[2] / v[0])} for k, v in authors.items()],
                       keywords=sorted(keywords.items(), key=lambda x: -x[1])[:15], emotions=list(emotions.items()),
                       stream=[(k.replace("_", " "), round(v / political)) for k, v in stream.items()])
