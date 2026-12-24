#!/usr/bin/env python3
"""Work on reports from a terminal with git-style commands. It talks to the business-logic service, so every rule the Reporter tab
enforces (owner only, clean working copy before switching branch, fast-forward-only push, frozen after submit) applies here too.

    export SERVICE_SECRET=... CORE_URL=http://localhost:8002 STAFF_EMAIL=... STAFF_PASSWORD=...
    python scripts/report_cli.py new "Flood relief delays in the delta"
    python scripts/report_cli.py pull r-1a2b3c4d5e            # writes r-....json (the whole report) and r-....md (the report text)
    $EDITOR r-1a2b3c4d5e.md
    python scripts/report_cli.py save r-1a2b3c4d5e --body r-1a2b3c4d5e.md
    python scripts/report_cli.py commit r-1a2b3c4d5e -m "First draft"
    python scripts/report_cli.py advance r-1a2b3c4d5e first -m "Two sources agree"   # first|second|third|conclusion: commit a pass, open the next
    python scripts/report_cli.py map r-1a2b3c4d5e --mode entities                    # the story map as a weighted list
    python scripts/report_cli.py branch r-1a2b3c4d5e alt-lead --switch
    python scripts/report_cli.py checkout|merge|resolve|revert|tag|push|discard|log|diff|status|submit ...
    python scripts/report_cli.py investigate r-1a2b3c4d5e "The ministry says 4,000 families were moved" [--url https://...]
Editors also have:  queue | pack RID | decide RID publish|changes|reject --notes "..." [--override "reason"]
                    clock | requests | nr-pull|nr-push|nr-publish|nr-hold|nr-release QID | analytics --period month --view published"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common"))
from dfot_common.signing import ServiceSigner  # noqa: E402
from dfot_common.transport import SignedClient, UpstreamError  # noqa: E402


class CliError(Exception):
    pass


class Api:
    def __init__(self, client: SignedClient, email: str, password: str):
        self._c, self._token = client, None
        status, data = client.json("POST", "/v1/staff/login", {"email": email, "password": password})
        if status != 200:
            raise CliError(f"sign-in refused: {data.get('error', status)}")
        self._token = data["token"]

    def __call__(self, method: str, path: str, payload=None, params=None) -> dict:
        status, data = self._c.json(method, path, payload, params, headers={"Authorization": "Bearer " + self._token})
        if status >= 400:
            raise CliError(data.get("error") or f"request failed ({status})")
        return data


def show_changes(items: list) -> None:
    for c in items:
        print(f"  {c['field']}: +{c['added']} -{c['removed']}")
        for line in c["lines"][:40]:
            print("    " + line)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="report_cli", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    def cmd(name, *args, **opts):
        s = sub.add_parser(name, help=opts.get("help"))
        for a, kw in args:
            s.add_argument(a, **kw)
        return s
    rid = ("rid", {"help": "report id, like r-1a2b3c4d5e"})
    cmd("list", ("--scope", {"default": "mine", "choices": ["mine", "archive", "desk"]}), help="your reports (desk: reports waiting for editors)")
    cmd("new", ("title", {}), ("--fork", {"default": "", "help": "start from one of your reviewed reports"}), help="initiate a report (git init)")
    cmd("status", rid, help="branch, working copy and submission state")
    cmd("pull", rid, ("--dir", {"default": "."}), help="write the working report to <rid>.json and <rid>.md")
    cmd("save", rid, ("--file", {"help": "a report .json to upload as the working copy"}), ("--body", {"help": "a text file that replaces the report text"}), help="save the working copy")
    cmd("commit", rid, ("-m", {"dest": "message", "required": True}))
    cmd("branch", rid, ("name", {}), ("--switch", {"action": "store_true"}))
    cmd("branch-delete", rid, ("name", {}))
    cmd("checkout", rid, ("name", {}))
    cmd("merge", rid, ("source", {}))
    cmd("resolve", rid, ("field", {}), ("side", {"choices": ["ours", "theirs", "keep"]}))
    cmd("merge-abort", rid)
    cmd("revert", rid, ("to", {"help": "40-character commit hash to restore (as a new commit)"}))
    cmd("tag", rid, ("name", {}))
    cmd("push", rid, ("branch", {"nargs": "?", "default": ""}))
    cmd("discard", rid, help="reset the working copy to the last commit")
    cmd("log", rid, ("--branch", {"default": ""}))
    cmd("diff", rid, ("a", {"nargs": "?", "default": "head"}), ("b", {"nargs": "?", "default": "work"}), help="revisions: work, head, a branch, a tag, origin/<branch>, submitted or a hash")
    cmd("advance", rid, ("stage", {"choices": ["first", "second", "third", "conclusion"]}), ("-m", {"dest": "message", "required": True}),
        help="commit one pass with a commit line and open the next (the same rule as the Move on button)")
    cmd("map", rid, ("--mode", {"default": "", "choices": ["", "weight", "entities", "characters", "words"]}), ("--words", {"default": ""}), ("--top", {"default": 12, "type": int}),
        help="the story map as a list: nodes weighted by Shannon diversity")
    cmd("submit", rid, help="send the committed report to the Decision tab")
    cmd("investigate", rid, ("prompt", {}), ("--url", {"default": ""}))
    cmd("clock", help="editors: pick time or hibernating, and the time left")
    cmd("requests", ("--state", {"default": "request", "choices": ["request", "response", "ready", "hold"]}), help="editors: the newsroom's request book")
    for name, h in (("pull", "pull a request into the response dock"), ("push", "push a reviewed case to the publish table"), ("publish", "publish a pushed case"),
                    ("release", "release a request from hold")):
        cmd("nr-" + name, ("qid", {"help": "request id, like q-1a2b3c4d5e"}), help="editors: " + h)
    cmd("nr-hold", ("qid", {}), ("-m", {"dest": "reason", "required": True}), help="editors: put a request on hold with a reason")
    cmd("analytics", ("--period", {"default": "day", "choices": ["day", "month", "quarter", "year"]}), ("--view", {"default": "all", "choices": ["all", "request", "response", "published"]}),
        ("--since", {"default": ""}), ("--until", {"default": ""}), help="editors: requests, responses and publications by period")
    cmd("queue", help="editors: reports waiting for a decision")
    cmd("pack", rid, help="editors: the review pack (risk score, blockers, outreach)")
    cmd("decide", rid, ("action", {"choices": ["publish", "changes", "reject"]}), ("--notes", {"default": ""}), ("--override", {"default": ""}))
    return p


def run(args, api: Api) -> int:
    base = f"/v1/staff/reports/{getattr(args, 'rid', '')}"
    git = lambda op, **kw: print(api("POST", base + "/git", {"op": op, **kw})["message"])  # noqa: E731
    c = args.cmd
    if c == "list":
        for i in api("GET", "/v1/staff/reports", params={"scope": args.scope})["items"]:
            print(f"{i['id']}  {i['state']:<10} {i['branch']:<12} {'' if i['impression'] is None else 'impression ' + str(i['impression']):<15} {i['title']}")
    elif c == "new":
        print(api("POST", "/v1/staff/reports", {"title": args.title, "fork": args.fork})["id"])
    elif c == "status":
        v = api("GET", base)
        print(f"{v['id']}  {v['state']}  branch {v['branch']} at {(v['head'] or 'no commits')[:8]}  {'UNCOMMITTED CHANGES' if v['dirty'] else 'clean'}  {v['commits']} commit(s)")
        if v["merging"]:
            print("merging", v["merging"]["source"], "conflicts:", ", ".join(v["merging"]["conflicts"]) or "none left")
        show_changes(v["changes"])
        for pr in v["problems"]:
            print("  to do before submit:", pr)
    elif c == "pull":
        v = api("GET", base)
        out = Path(args.dir)
        (out / f"{args.rid}.json").write_text(json.dumps(v["work"], indent=2, ensure_ascii=False))
        (out / f"{args.rid}.md").write_text(v["work"]["body"])
        print(f"wrote {out / (args.rid + '.json')} and {out / (args.rid + '.md')}")
    elif c == "save":
        doc = json.loads(Path(args.file).read_text()) if args.file else api("GET", base)["work"]
        if args.body:
            doc["body"] = Path(args.body).read_text()
        api("PUT", base + "/work", {"doc": doc})
        print("working copy saved")
    elif c == "commit":
        git("commit", message=args.message)
    elif c == "branch":
        git("branch", name=args.name, switch=args.switch)
    elif c == "branch-delete":
        git("branch_delete", name=args.name)
    elif c == "checkout":
        git("checkout", name=args.name)
    elif c == "merge":
        git("merge", source=args.source)
    elif c == "resolve":
        git("resolve", field=args.field, side=args.side)
    elif c == "merge-abort":
        git("merge_abort")
    elif c == "revert":
        git("revert", to=args.to)
    elif c == "tag":
        git("tag", name=args.name)
    elif c == "push":
        git("push", **({"branch": args.branch} if args.branch else {}))
    elif c == "discard":
        git("discard")
    elif c == "log":
        for e in api("GET", base + "/log", params={"branch": args.branch} if args.branch else None)["items"]:
            refs = f" ({', '.join(e['refs'])})" if e["refs"] else ""
            print(f"{e['short']}{' merge' if e['merge'] else ''}  {e['at']}  {e['message']}{refs}")
    elif c == "diff":
        show_changes(api("GET", base + "/diff", params={"a": args.a, "b": args.b})["items"])
    elif c == "advance":
        print(api("POST", base + "/advance", {"stage": args.stage, "message": args.message})["message"])
    elif c == "map":
        params = {k: v for k, v in (("mode", args.mode), ("words", args.words), ("top", args.top)) if v}
        m = api("GET", base + "/map", params=params)
        d = m["diversity"]
        print(f"mode {m['mode']}: {m['note']}\nShannon H {d['H']}, evenness {d['evenness']}, effective words {d['effective']} of {d['distinct']}")
        for n in m["nodes"]:
            print(f"  {n['weight']:.2f}  {n['label']}  ({n['count']} mentions, {n['degree']} links)")
    elif c == "submit":
        print(api("POST", base + "/submit")["message"])
    elif c == "investigate":
        r = api("POST", base + "/investigate", {"prompt": args.prompt, "url": args.url})
        for cl in r["claims"]:
            print(f"- {cl['text']}  [{', '.join(cl['tags'])}]")
            for q in cl["questions"]:
                print("    ask:", q)
        for f in r["legal"]:
            print(f"legal ({f['area']}): {f['note']}")
        lg = r["language"]
        print(f"wording: loaded {lg['loaded']['label']}, stress {lg['stress']}, mass sentiment {lg['sentiment']}")
        print(r["limits"])
    elif c == "clock":
        k = api("GET", "/v1/staff/newsroom")["clock"]
        print(f"{k['mode']}: {k['left']} left until {k['next_change']} ({k['tz']}, now {k['now']}). Pick time {k['opens']} to {k['closes']}.")
    elif c == "requests":
        for q in api("GET", "/v1/staff/newsroom")[args.state]:
            print(f"{q['id']}  {q['kind']:<14} {q['arrived']}  {q['data'].get('reporter_name', ''):<18} {q['data'].get('headline', '')}")
    elif c.startswith("nr-"):
        act = c[3:]
        payload = {"reason": args.reason} if act == "hold" else {}
        r = api("POST", f"/v1/staff/newsroom/requests/{args.qid}/{act}", payload)
        print(r.get("message") or json.dumps(r))
    elif c == "analytics":
        d = api("GET", "/v1/staff/newsroom/analytics", params={k: v for k, v in (("period", args.period), ("view", args.view), ("since", args.since), ("until", args.until)) if v})
        print("period".ljust(12) + "".join(col.rjust(11) for col in d["columns"]))
        for row in d["rows"]:
            print(row["period"].ljust(12) + "".join(str(row[col]).rjust(11) for col in d["columns"]))
        print("total".ljust(12) + "".join(str(d["totals"][col]).rjust(11) for col in d["columns"]))
    elif c == "queue":
        for i in api("GET", "/v1/staff/decision")["items"]:
            print(f"{i['id']}  v{i['version']}  {i['author']:<20} {i['title']}{'  (your own: another editor decides)' if i['own'] else ''}")
    elif c == "pack":
        p = api("GET", f"/v1/staff/decision/{args.rid}", params={"override": ""})
        print(f"{p['doc']['title']}  by {p['owner_name']}  risk {p['risk']['score']} ({p['risk']['band']}, limit {p['risk_max']})  integrity {'ok' if p['integrity']['ok'] else 'FAILED'}")
        for b in p["blockers"] or ["all checks passed"]:
            print("  -", b)
    elif c == "decide":
        print(json.dumps(api("POST", f"/v1/staff/decision/{args.rid}/decide", {"action": args.action, "notes": args.notes, "override_reason": args.override})))
    return 0


def main(argv=None, client: SignedClient | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        client = client or SignedClient(os.environ["CORE_URL"], ServiceSigner(os.environ["SERVICE_SECRET"]))
        return run(args, Api(client, os.environ["STAFF_EMAIL"], os.environ["STAFF_PASSWORD"]))
    except KeyError as e:
        print(f"set {e.args[0]} in the environment (see the top of this file)", file=sys.stderr)
    except (CliError, UpstreamError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
