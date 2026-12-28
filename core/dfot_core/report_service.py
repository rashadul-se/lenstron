"""Reports with a git-style history. The reporter develops a report on a branch, commits, merges, tags and pushes it, then submits
it to the editors' Decision tab. Every action checks the actor's role and the report's state here, never in the web tier."""
from __future__ import annotations

import base64
import inspect
import logging
import os
import re
import secrets
from datetime import datetime, timezone

from .domain import citations, gitlike, reasoning, reportdoc, stages, vetting
from .domain.policy import Policy, PolicyError
from .domain.risk import RiskScorer
from .mapping import storymap

RID = re.compile(r"^r-[0-9a-f]{10}$")
HASH = re.compile(r"^[0-9a-f]{40}$")
MID = re.compile(r"^[0-9a-f]{16}$")
EDITABLE = ("draft", "changes")
COEDIT = os.getenv("COEDIT_DRAFTS", "1") != "0"                   # editors may work on drafts in the first and second pass (set 0 to turn off)
COEDIT_STAGES = ("first", "second")
MEDIA_LIMITS = {"image": 600_000, "audio": 700_000, "video": 700_000}
MAX_MEDIA, MAX_MEDIA_TOTAL = 12, 6_000_000


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sniff(raw: bytes) -> tuple:
    """(kind, mime) from the file's first bytes, never from its name."""
    if raw.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image", "image/webp"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        return "audio", "audio/wav"
    if raw[:3] == b"ID3" or (len(raw) > 2 and raw[0] == 0xFF and raw[1] & 0xE0 == 0xE0):
        return "audio", "audio/mpeg"
    if raw[4:8] == b"ftyp":
        return "video", "video/mp4"
    raise PolicyError("use a JPEG, PNG or WebP image, an MP3 or WAV sound, or an MP4 video")


class ReportGateway:
    """The only door from report logic to the storage service."""

    def __init__(self, client):
        self._c = client

    def call(self, method, path, payload=None, params=None, ok=(200, 201), missing=False):
        status, data = self._c.json(method, path, payload, params)
        if status == 409:
            raise PolicyError("someone changed this report a moment ago: reload the page and try again")
        if missing and status == 404:
            return None
        if status not in ok:
            raise PolicyError("the report store could not do that")
        return data

    def get(self, rid):
        return self.call("GET", f"/v1/reports/{rid}", missing=True)

    def commits(self, rid):
        return self.call("GET", f"/v1/reports/{rid}/commits")["items"]

    def commit(self, rid, h):
        c = self.call("GET", f"/v1/reports/{rid}/commits/{h}", missing=True)
        if c:
            c["doc"] = reportdoc.upgrade(c["doc"])                # reports written before the staged investigation still open
        return c


class ReportService:
    def __init__(self, store, client, news, policy: Policy | None = None):
        self._store, self._news, self._policy = store, news, policy or Policy()
        self.gw = ReportGateway(client)
        self._risk = RiskScorer()
        self._author: dict = {}
        self.on_album_purge = None                                # the album listens here: submitting deletes the photos for good
        self.on_submit = None                                     # the newsroom listens here: a submitted report becomes a request

    # ---------- access ----------
    def _need(self, actor, perm):
        if not actor or not self._policy.can(actor.get("role", ""), perm):
            raise PermissionError("you do not have permission to do that")

    def coedit_ok(self, actor: dict, r: dict) -> bool:
        """An editor may work on someone else's draft while it is in the first or second pass: add, delete, update and modify, but not move it on or submit it."""
        return bool(COEDIT and self._policy.can(actor.get("role", ""), "decide") and r["state"] in EDITABLE and ((r["head"] or {}).get("stage") or "first") in COEDIT_STAGES)

    def load(self, actor: dict, rid: str, write: bool = False, coedit: bool = False) -> dict:
        self._need(actor, "report")
        if not RID.match(rid or ""):
            raise PolicyError("no such report")
        r = self.gw.get(rid)
        if not r:
            raise PolicyError("no such report")
        owner = r["owner"] == actor["uid"]
        shared = not owner and self.coedit_ok(actor, r)
        if write:
            if not owner and not (coedit and shared):
                raise PermissionError("only the reporter can change this report" + (" (editors can edit drafts in the first and second pass)" if self._policy.can(actor["role"], "decide") else ""))
            if r["state"] not in EDITABLE:
                raise PolicyError(f"a {r['state']} report cannot be changed")
        elif not owner and not shared and not (self._policy.can(actor["role"], "decide") and r["state"] != "draft"):
            raise PermissionError("you do not have permission to see this report")
        r["refs"] = r.get("refs", [])
        r["work"] = reportdoc.upgrade(r["work"]) if r.get("work") else r["work"]
        return r

    def _clean(self, raw: dict, rid: str) -> dict:
        return reportdoc.clean(raw, self._policy.sections, self._media_ids(rid), self._policy.section_name)

    @staticmethod
    def refs(r: dict, kind: str) -> dict:
        return {x["name"]: x["hash"] for x in r["refs"] if x["kind"] == kind}

    def _head_doc(self, r) -> tuple:
        head = self.refs(r, "branch").get(r["branch"])
        c = self.gw.commit(r["id"], head) if head else None
        return head, (c["doc"] if c else None)

    def _meta(self, r, **changes) -> dict:
        meta = {**r["meta"], **changes}
        for k, v in changes.items():
            if v is None:
                meta.pop(k, None)
        self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"meta": meta})
        r["meta"] = meta
        return meta

    def _audit(self, actor, action, rid, ok=True):
        self._store.audit(actor["uid"], action, rid, ok)

    def _media_ids(self, rid) -> set:
        return {m["id"] for m in self.gw.call("GET", f"/v1/reports/{rid}/media")["items"]}

    # ---------- create, list, view ----------
    def create(self, actor: dict, title: str, fork: str = "") -> str:
        self._need(actor, "report")
        title = str(title or "").strip()
        if not 5 <= len(title) <= 160:
            raise PolicyError("the title must be 5 to 160 characters")
        rid, doc, meta = "r-" + secrets.token_hex(5), reportdoc.blank(title), {"owner_name": actor["name"]}
        media = []
        if fork:
            src = self.load(actor, fork)
            arch = src["meta"].get("archive")
            if src["owner"] != actor["uid"] or src["state"] != "reviewed" or not arch:
                raise PolicyError("you can start from one of your own reviewed reports")
            doc = {**self.gw.commit(fork, arch["hash"])["doc"], "title": title}
            meta["forked_from"] = {"report": fork, "hash": arch["hash"], "title": src["head"].get("title", "")}
            media = [m for m in self.gw.call("GET", f"/v1/reports/{fork}/media")["items"]]
        self.gw.call("POST", "/v1/reports", {"id": rid, "owner": actor["uid"], "state": "draft", "branch": "main", "meta": meta, "work": doc,
                                             "head": {"title": title, "author": actor["name"], "section": doc["section"], "stage": "first", "priority": 2}}, ok=(201,))
        if media:
            remap = {}
            for m in media:
                full = self.gw.call("GET", f"/v1/reports/{fork}/media/{m['id']}")
                new = secrets.token_hex(8)
                self.gw.call("POST", f"/v1/reports/{rid}/media", {"id": new, "kind": full["kind"], "mime": full["mime"], "name": full["name"], "data": full["data"]}, ok=(201,))
                remap[m["id"]] = new
            doc["key_image"], doc["key_wave"] = remap.get(doc["key_image"], ""), remap.get(doc["key_wave"], "")
            doc["conclusion"]["support"] = [remap[s] for s in doc["conclusion"]["support"] if s in remap]
            self.gw.call("PATCH", f"/v1/reports/{rid}", {"work": doc})
        self._audit(actor, "report.create", rid)
        return rid

    def list(self, actor: dict, scope: str = "mine") -> list:
        self._need(actor, "report")
        if scope == "desk":
            self._need(actor, "decide")
            params = {"states": "submitted"}
        elif scope == "coedit":
            self._need(actor, "decide")
            params = {"states": "draft,changes"}
        elif scope == "decided":
            self._need(actor, "decide")
            params = {"states": "reviewed,rejected"}
        else:
            params = {"owner": actor["uid"]}
            if scope == "archive":
                params["states"] = "reviewed,rejected"
        items = self.gw.call("GET", "/v1/reports", params=params | {"limit": 100})["items"]
        if scope == "coedit":
            items = [i for i in items if i["owner"] != actor["uid"] and COEDIT and ((i["head"] or {}).get("stage") or "first") in COEDIT_STAGES]
        return [{"id": i["id"], "title": (i["head"] or {}).get("title", ""), "author": (i["head"] or {}).get("author", ""), "state": i["state"], "branch": i["branch"],
                 "updated": i["updated"], "impression": i["impression"], "owner": i["owner"], "section": (i["head"] or {}).get("section", ""), **{k: (i["head"] or {}).get(k) for k in ("stage", "sources", "cards", "risk", "priority", "last", "location", "slug", "decision")}} for i in items]

    def record(self, actor: dict, uid: int | None = None) -> dict:
        """A reporter's track record from reviewed reports: the impression scores that guide future reports."""
        self._need(actor, "report")
        uid = actor["uid"] if uid is None else uid
        if uid != actor["uid"]:
            self._need(actor, "decide")
        items = self.gw.call("GET", "/v1/reports", params={"owner": uid, "states": "reviewed,rejected", "limit": 200})["items"]
        scores = [i["impression"] for i in items if i["impression"] is not None]
        return {"reports": len(items), "published": sum(i["state"] == "reviewed" for i in items),
                "average": round(sum(scores) / len(scores)) if scores else None}

    def view(self, actor: dict, rid: str) -> dict:
        r = self.load(actor, rid)
        mine = r["owner"] == actor["uid"]
        commits = {c["hash"]: c for c in self.gw.commits(rid)}
        branches, head = self.refs(r, "branch"), self.refs(r, "branch").get(r["branch"])
        _, head_doc = self._head_doc(r)
        work = r["work"] or reportdoc.blank()
        remotes, merging = self.refs(r, "remote"), r["meta"].get("merging")
        dirty = (head_doc is None) or work != head_doc or bool(merging)
        info = []
        for name, h in sorted(branches.items()):
            rh = remotes.get(name)
            info.append({"name": name, "hash": h, "current": name == r["branch"], "pushed": rh == h, "remote": rh, "vet": self._vet_view(self.vetting(r, h), actor, True),
                         "ahead": len([x for x in gitlike.ancestors(commits, h) if x not in set(gitlike.ancestors(commits, rh))]) if rh != h else 0})
        res = reasoning.evaluate(work["conclusion"])
        return {"id": rid, "owner": r["owner"], "owner_name": r["meta"].get("owner_name", ""), "state": r["state"], "branch": r["branch"], "head": head,
                "dirty": dirty, "unborn": head is None, "work": work, "head_doc": head_doc, "branches": info, "tags": self.refs(r, "tag"), "remotes": remotes,
                "merging": merging, "commits": len(commits), "submissions": r["meta"].get("submissions", []), "forked_from": r["meta"].get("forked_from"),
                "changes": gitlike.diff(head_doc, work) if head_doc is not None else [], "media": self.gw.call("GET", f"/v1/reports/{rid}/media")["items"],
                "reasoning": res, "reasoning_verdict": reasoning.verdict(res), "stages": stages.open_tabs(work), "gate": {k: stages.gate(work, k) for k in stages.ORDER},
                "citations": citations.match(work, public=True), "problems": stages.submission_problems(work), "desk_notes": (r["meta"].get("desk") or {}).get("notes", "") if r["state"] == "changes" else "",
                "impression": r["impression"], "archive": r["meta"].get("archive"), "mine": mine, "coedit": not mine and self.coedit_ok(actor, r), "payout_requested": bool(work["requests"]["payout"])}

    # ---------- working copy ----------
    def save_work(self, actor: dict, rid: str, raw: dict) -> dict:
        self.load(actor, rid, write=True)
        doc = self._clean(raw, rid)
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"work": doc})
        return doc

    OWNED = {"basics": ("title", "section", "location", "sponsor", "sponsored_amount", "key_text", "key_image", "key_wave"), "first": ("sources", "cards", "first"),
             "second": ("second", "body"), "third": ("third",), "conclusion": ("conclusion",), "submission": ("requests",)}

    def save_stage(self, actor: dict, rid: str, stage: str, data: dict) -> dict:
        """Saves only the part of the report that one tab owns, so tabs never overwrite each other's work."""
        r = self.load(actor, rid, write=True, coedit=True)
        if r["owner"] != actor["uid"]:
            self._audit(actor, "report.coedit", rid)
        if stage not in self.OWNED or not isinstance(data, dict):
            raise PolicyError("unknown tab")
        doc = self._clean({**r["work"], **{k: v for k, v in data.items() if k in self.OWNED[stage]}}, rid)
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"work": doc})
        return doc

    def advance(self, actor: dict, rid: str, stage: str, message: str = "") -> str:
        """Commits the work of one pass with a commit line and opens the next pass. The earlier passes must be done and the pass must be complete."""
        r = self.load(actor, rid, write=True)
        if stage not in stages.ORDER:
            raise PolicyError("unknown pass")
        work, message = r["work"], str(message or "").strip()
        if any(not work["progress"][k] for k in stages.ORDER[:stages.ORDER.index(stage)]):
            raise PolicyError("finish the earlier passes first")
        if not 3 <= len(message) <= 400:
            raise PolicyError("write a commit line for this pass (3 to 400 characters)")
        problems = stages.gate(work, stage)
        if problems:
            raise PolicyError("Not ready to move on. " + " ".join(problems))
        work["progress"][stage] = True
        if stage == "first" and not work["body"]:
            work["body"] = work["first"]["finding"]               # the second pass starts by rewriting the first-pass finding
        work = self._clean(work, rid)
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"work": work})
        r["work"] = work
        label = stages.LABEL[stage]
        nxt = stages.ORDER[stages.ORDER.index(stage) + 1] if stage != stages.ORDER[-1] else "submission"
        self._op_commit(actor, r, message=f"[{label}] {message}")
        self._audit(actor, f"report.advance.{stage}", rid)
        return f"{label} committed. Next: {stages.LABEL[nxt]}."

    def story_map(self, actor: dict, rid: str, mode: str = "", words: list | None = None, top: int = 24) -> dict:
        r = self.load(actor, rid)
        c = r["work"]["conclusion"]
        text = reportdoc.full_text(r["work"])
        return storymap.build(text, mode or c["map_mode"], words if words is not None else c["map_words"], top)

    # ---------- git operations ----------
    def git(self, actor: dict, rid: str, op: str, **a) -> str:
        r = self.load(actor, rid, write=True, coedit=(op == "commit"))
        fn = getattr(self, f"_op_{op}", None)
        if not fn:
            raise PolicyError("unknown command")
        wanted = inspect.signature(fn).parameters                     # each command takes only the arguments it declares
        msg = fn(actor, r, **{k: v for k, v in a.items() if k in wanted})
        self._audit(actor, f"report.{op}", rid)
        return msg

    def _branch_name(self, name: str) -> str:
        name = str(name or "").strip().lower()
        if not gitlike.BRANCH.match(name):
            raise PolicyError("names use lower-case letters, digits, dots, dashes and underscores (up to 39 characters)")
        return name

    def _make_commit(self, actor, r, doc, message, parent, parent2=None) -> str:
        self._author = {"name": actor.get("name", "")}
        at = now()
        h = gitlike.commit_hash(doc, parent, parent2, actor["uid"], at, message)
        self.gw.call("POST", f"/v1/reports/{r['id']}/commits", {"hash": h, "parent": parent, "parent2": parent2, "author": actor["uid"], "at": at, "message": message,
                     "doc": doc, "ref": {"kind": "branch", "name": r["branch"], "hash": h, "expect": [parent]}}, ok=(201,))
        r["refs"] = [x for x in r["refs"] if not (x["kind"] == "branch" and x["name"] == r["branch"])] + [{"kind": "branch", "name": r["branch"], "hash": h}]
        self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"work": doc, "head": self._summary(r, doc, message, at)})
        self._vet(r, doc, h)
        return h

    def _vet(self, r: dict, doc: dict, commit: str) -> None:
        """Checks the commit against everyone else's committed work, then adds its fingerprints to the index. A failure here never blocks a commit."""
        try:
            hashes = vetting.shingles(reportdoc.full_text(doc))
            matches = self.gw.call("POST", "/v1/shingles/match", {"hashes": hashes, "exclude": r["id"]})["matches"] if hashes else []
            others = {}
            for m in matches:
                o = self.gw.get(m["rid"])
                if o:
                    others[m["rid"]] = {"title": (o["head"] or {}).get("title", ""), "state": o["state"], "slug": ((o["meta"] or {}).get("archive") or {}).get("slug", "")}
            result = vetting.verdict(len(hashes), matches, doc, others)
            self.gw.call("POST", "/v1/shingles/add", {"rid": r["id"], "hashes": hashes})
            vet = {**(r["meta"].get("vet") or {}), commit: result}
            self._meta(r, vet=dict(list(vet.items())[-200:]), by=dict(list({**(r["meta"].get("by") or {}), commit: self._author.get("name", "")}.items())[-300:]))
        except Exception:                                                  # vetting is a safeguard, not a gate on writing
            logging.getLogger("reports").exception("could not vet commit %s", commit)

    def vetting(self, r: dict, commit: str | None) -> dict | None:
        return (r["meta"].get("vet") or {}).get(commit) if commit else None

    def _summary(self, r: dict, doc: dict, message: str = "", at: str = "") -> dict:
        """The few facts the case lists show without opening the report: stage, counts, risk, priority and the last commit line."""
        old = r.get("head") or {}
        return {"title": doc["title"], "author": r["meta"].get("owner_name", ""), "section": doc["section"], "location": doc.get("location", ""), "stage": stages.current(doc),
                "sources": len([x for x in doc["sources"] if x["title"]]), "cards": len(stages.usable_cards(doc)), "priority": old.get("priority", 2),
                "risk": self._risk.score(doc, reportdoc.full_text(doc))["score"], "last": {"message": message or (old.get("last") or {}).get("message", ""), "at": at or (old.get("last") or {}).get("at", "")}}

    def set_priority(self, actor: dict, rid: str, level) -> str:
        """1 high, 2 normal, 3 low. The reporter sets it for their own cases; editors can for any submitted case."""
        r = self.load(actor, rid)
        if r["owner"] != actor["uid"] and not self._policy.can(actor["role"], "decide"):
            raise PermissionError("you cannot change the priority of this report")
        if level not in (1, 2, 3):
            raise PolicyError("priority is 1 (high), 2 (normal) or 3 (low)")
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"head": {**(r["head"] or {}), "priority": level}})
        self._audit(actor, "report.priority", rid)
        return {1: "High", 2: "Normal", 3: "Low"}[level]

    def _op_commit(self, actor, r, message="") -> str:
        message = str(message or "").strip()
        if not 3 <= len(message) <= 500:
            raise PolicyError("describe the change in a commit message (3 to 500 characters)")
        head, head_doc = self._head_doc(r)
        work, merging = r["work"], r["meta"].get("merging")
        if r["owner"] != actor["uid"]:
            message = f"[Edited by {actor['name']}] {message}"[:500]
        if merging and merging["conflicts"]:
            raise PolicyError("resolve every merge conflict first (choose ours, theirs or keep your edit)")
        if head_doc is not None and work == head_doc and not merging:
            raise PolicyError("nothing to commit: the working copy matches the last commit")
        if len(work["title"]) < 5:
            raise PolicyError("give the report a title (at least 5 characters) before committing")
        h = self._make_commit(actor, r, work, message, head, merging["source_hash"] if merging else None)
        if merging:
            self._meta(r, merging=None)
        return f"Committed {h[:8]} on {r['branch']}."

    def _op_branch(self, actor, r, name="", switch=False) -> str:
        name = self._branch_name(name)
        head, _ = self._head_doc(r)
        if not head:
            raise PolicyError("make a first commit before creating branches")
        if r["meta"].get("merging"):
            raise PolicyError("finish or abort the merge first")
        self.gw.call("POST", f"/v1/reports/{r['id']}/refs", {"kind": "branch", "name": name, "hash": head, "expect": [None]})
        r["refs"].append({"kind": "branch", "name": name, "hash": head})
        if switch:
            return self._op_checkout(actor, r, name=name)
        return f"Created branch {name} at {head[:8]}."

    def _op_branch_delete(self, actor, r, name="") -> str:
        name = self._branch_name(name)
        branches = self.refs(r, "branch")
        if name == r["branch"] or name == "main" or name not in branches:
            raise PolicyError("you cannot delete the current branch, main, or a branch that does not exist")
        commits = {c["hash"]: c for c in self.gw.commits(r["id"])}
        head, _ = self._head_doc(r)
        if not gitlike.is_ancestor(commits, branches[name], head) and name not in self.refs(r, "remote"):
            raise PolicyError("that branch has commits that are neither merged nor pushed; merge or push it first")
        self.gw.call("POST", f"/v1/reports/{r['id']}/refs", {"kind": "branch", "name": name, "hash": None, "expect": [branches[name]]})
        return f"Deleted branch {name}."

    def _op_checkout(self, actor, r, name="") -> str:
        name = self._branch_name(name)
        head, head_doc = self._head_doc(r)
        if r["meta"].get("merging"):
            raise PolicyError("finish or abort the merge first")
        if head_doc is None or r["work"] != head_doc:
            raise PolicyError("you have uncommitted changes: commit them or discard them before switching branch")
        target = self.refs(r, "branch").get(name)
        if not target:
            raise PolicyError("no such branch")
        doc = self.gw.commit(r["id"], target)["doc"]
        self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"branch": name, "work": doc})
        return f"Switched to {name}."

    def _op_discard(self, actor, r) -> str:
        _, head_doc = self._head_doc(r)
        self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"work": head_doc or reportdoc.blank(r["head"].get("title", ""))})
        self._meta(r, merging=None)
        return "Working copy reset to the last commit."

    def _op_merge(self, actor, r, source="") -> str:
        source = self._branch_name(source)
        branches = self.refs(r, "branch")
        head, head_doc = self._head_doc(r)
        if source == r["branch"] or source not in branches:
            raise PolicyError("choose a different, existing branch to merge")
        if head_doc is None or r["work"] != head_doc or r["meta"].get("merging"):
            raise PolicyError("commit or discard your changes before merging")
        commits = {c["hash"]: c for c in self.gw.commits(r["id"])}
        theirs = branches[source]
        if gitlike.is_ancestor(commits, theirs, head):
            return f"Already up to date with {source}."
        theirs_doc = self.gw.commit(r["id"], theirs)["doc"]
        if gitlike.is_ancestor(commits, head, theirs):                       # fast-forward
            self.gw.call("POST", f"/v1/reports/{r['id']}/refs", {"kind": "branch", "name": r["branch"], "hash": theirs, "expect": [head]})
            self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"work": theirs_doc})
            return f"Fast-forwarded {r['branch']} to {theirs[:8]}."
        base = gitlike.merge_base(commits, head, theirs)
        merged, conflicts = gitlike.merge3(self.gw.commit(r["id"], base)["doc"] if base else None, head_doc, theirs_doc)
        merged = self._clean(merged, r["id"])
        if not conflicts:
            h = self._make_commit(actor, r, merged, f"Merge branch '{source}' into {r['branch']}", head, theirs)
            return f"Merged {source} into {r['branch']} ({h[:8]})."
        self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"work": merged})
        self._meta(r, merging={"source": source, "source_hash": theirs, "conflicts": conflicts})
        return f"{len(conflicts)} conflicting field(s). Choose a side for each, then commit to finish the merge."

    def _op_resolve(self, actor, r, field="", side="") -> str:
        merging = r["meta"].get("merging")
        if not merging or field not in merging["conflicts"] or side not in ("ours", "theirs", "keep"):
            raise PolicyError("nothing to resolve")
        work = dict(r["work"])
        if side != "keep":
            work[field] = merging["conflicts"][field][side]
            work = self._clean(work, r["id"])
            self.gw.call("PATCH", f"/v1/reports/{r['id']}", {"work": work})
        merging["conflicts"].pop(field)
        self._meta(r, merging=merging)
        return f"Resolved {field}." + (" Commit to finish the merge." if not merging["conflicts"] else "")

    def _op_merge_abort(self, actor, r) -> str:
        if not r["meta"].get("merging"):
            raise PolicyError("no merge in progress")
        return self._op_discard(actor, r).replace("Working copy reset", "Merge aborted; working copy reset")

    def _op_revert(self, actor, r, to="") -> str:
        head, head_doc = self._head_doc(r)
        if not HASH.match(str(to)) or head_doc is None or r["work"] != head_doc or r["meta"].get("merging"):
            raise PolicyError("commit or discard your changes first, then choose a commit to restore")
        old = self.gw.commit(r["id"], to)
        if not old:
            raise PolicyError("no such commit")
        if old["doc"] == head_doc:
            raise PolicyError("that is already the current content")
        h = self._make_commit(actor, r, old["doc"], f"Restore the content of {to[:8]}: {old['message'][:200]}", head)
        return f"Restored {to[:8]} as a new commit {h[:8]}; the history is kept."

    def _op_tag(self, actor, r, name="", at="") -> str:
        name = self._branch_name(name)
        head, _ = self._head_doc(r)
        target = at if HASH.match(str(at)) else head
        if not target:
            raise PolicyError("make a commit first")
        self.gw.call("POST", f"/v1/reports/{r['id']}/refs", {"kind": "tag", "name": name, "hash": target, "expect": [None]})
        return f"Tagged {target[:8]} as {name}. Tags are permanent."

    def _op_push(self, actor, r, branch="") -> str:
        branch = self._branch_name(branch or r["branch"])
        local = self.refs(r, "branch").get(branch)
        if not local:
            raise PolicyError("nothing to push: that branch has no commits")
        remote = self.refs(r, "remote").get(branch)
        if remote == local:
            return "Everything up to date."
        commits = {c["hash"]: c for c in self.gw.commits(r["id"])}
        if remote and not gitlike.is_ancestor(commits, remote, local):
            raise PolicyError("rejected (non-fast-forward): the newsroom copy has commits this branch lacks. Force pushes are not allowed.")
        self.gw.call("POST", f"/v1/reports/{r['id']}/refs", {"kind": "remote", "name": branch, "hash": local, "expect": [remote]})
        return f"Pushed {branch} to the newsroom ({local[:8]})."

    # ---------- read-only git views ----------
    def log(self, actor: dict, rid: str, branch: str = "") -> list:
        r = self.load(actor, rid)
        commits = {c["hash"]: c for c in self.gw.commits(rid)}
        branches, tags, remotes = self.refs(r, "branch"), self.refs(r, "tag"), self.refs(r, "remote")
        start = branches.get(branch or r["branch"])
        labels = {}
        for refs, prefix in ((branches, ""), (tags, "tag: "), (remotes, "origin/")):
            for n, h in refs.items():
                labels.setdefault(h, []).append(prefix + n)
        vet = r["meta"].get("vet") or {}
        mine = self._policy.can(actor["role"], "decide") or r["owner"] == actor["uid"]
        return [{**commits[h], "short": h[:8], "refs": labels.get(h, []), "merge": bool(commits[h]["parent2"]), "by": (r["meta"].get("by") or {}).get(h, ""), "vet": self._vet_view(vet.get(h), actor, mine)} for h in gitlike.ancestors(commits, start)]

    def _vet_view(self, v: dict | None, actor: dict, show: bool) -> dict | None:
        """Reporters see the tag and the overlap; other people's drafts are named only to editors, and only once they are submitted."""
        if not v:
            return None
        editor = self._policy.can(actor["role"], "decide")
        return {"tag": v["tag"], "label": v["label"], "overlap": v["overlap"], "note": v.get("note", ""),
                "with": [{"title": w["title"] if editor and w["state"] not in ("draft", "") else "another report in this newsroom", "overlap": w["overlap"], "credited": w["credited"], "tag": w["tag"], "report": w["report"] if editor else ""}
                         for w in v["with"]]}

    def resolve_spec(self, r: dict, spec: str):
        spec = (spec or "work").strip()
        if spec == "work":
            return r["work"]
        if spec == "head":
            return self._head_doc(r)[1]
        h = self.refs(r, "branch").get(spec) or self.refs(r, "tag").get(spec) or (self.refs(r, "remote").get(spec[7:]) if spec.startswith("origin/") else None) \
            or (spec if HASH.match(spec) else None)
        if spec == "submitted":
            h = (r["meta"].get("submissions") or [{}])[-1].get("hash")
        c = self.gw.commit(r["id"], h) if h else None
        if not c:
            raise PolicyError(f"unknown revision: {spec[:40]}")
        return c["doc"]

    def diff(self, actor: dict, rid: str, a: str = "head", b: str = "work") -> list:
        r = self.load(actor, rid)
        return gitlike.diff(self.resolve_spec(r, a), self.resolve_spec(r, b))

    def verify(self, rid: str) -> dict:
        """Recomputes every commit hash from its stored content: a changed document, message, author or parent shows up here."""
        bad = []
        items = self.gw.commits(rid)
        for c in items:
            full = self.gw.commit(rid, c["hash"])
            if gitlike.commit_hash(full["doc"], full["parent"], full["parent2"], full["author"], full["at"], full["message"]) != c["hash"]:
                bad.append(c["hash"][:8])
        return {"ok": not bad, "checked": len(items), "bad": bad}

    # ---------- media ----------
    def add_media(self, actor: dict, rid: str, role: str, name: str, raw: bytes) -> str:
        r = self.load(actor, rid, write=True, coedit=True)
        if role not in ("key_image", "key_wave", "support"):
            raise PolicyError("unknown file role")
        kind, mime = sniff(raw)
        if len(raw) > MEDIA_LIMITS[kind]:
            raise PolicyError(f"{kind} files can be at most {MEDIA_LIMITS[kind] // 1000} KB here; link larger files in an evidence card")
        if role == "key_image" and kind != "image":
            raise PolicyError("the key image must be a picture")
        if role == "key_wave" and kind not in ("audio", "video"):
            raise PolicyError("the key wave must be an MP3, WAV or MP4 file")
        items = self.gw.call("GET", f"/v1/reports/{rid}/media")["items"]
        if len(items) >= MAX_MEDIA or sum(i["size"] for i in items) + len(raw) > MAX_MEDIA_TOTAL:
            raise PolicyError("this report has reached its file limit (12 files or 6 MB)")
        mid = secrets.token_hex(8)
        self.gw.call("POST", f"/v1/reports/{rid}/media", {"id": mid, "kind": kind, "mime": mime, "name": re.sub(r"[^\w. -]", "_", name or "file")[:120],
                                                          "data": base64.b64encode(raw).decode()}, ok=(201,))
        work = r["work"]
        if role == "support":
            work["conclusion"]["support"] = [*work["conclusion"]["support"], mid][-12:]
        else:
            work[role] = mid
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"work": work})
        self._audit(actor, "report.media", rid)
        return mid

    def media(self, actor: dict, rid: str, mid: str) -> dict:
        self.load(actor, rid)
        if not MID.match(mid or ""):
            raise PolicyError("no such file")
        m = self.gw.call("GET", f"/v1/reports/{rid}/media/{mid}", missing=True)
        if not m:
            raise PolicyError("no such file")
        return m

    # ---------- submit ----------
    def submit(self, actor: dict, rid: str) -> str:
        r = self.load(actor, rid, write=True)
        head, head_doc = self._head_doc(r)
        if head is not None and r["work"] != head_doc and not r["meta"].get("merging") and {c["field"] for c in gitlike.diff(head_doc, r["work"])} <= {"requests"}:
            self._op_commit(actor, r, message="Submission details: focused-group poll and payout request")      # the Submission tab's own fields are committed for you
            head, head_doc = self._head_doc(r)
        if head is None or r["work"] != head_doc or r["meta"].get("merging"):
            raise PolicyError("commit all your changes before submitting")
        problems = stages.submission_problems(head_doc)
        if problems:
            raise PolicyError("Not ready to submit. " + " ".join(problems))
        self._op_push(actor, r, branch=r["branch"])
        subs = [*r["meta"].get("submissions", []), {"hash": head, "branch": r["branch"], "at": now(), "n": len(r["meta"].get("submissions", [])) + 1}]
        old = r["meta"].get("desk") or {}
        desk = {"outreach": old.get("outreach", []), "card_verdicts": {}, "legal": {}, "notes": ""}
        self._meta(r, submissions=subs, desk=desk, merging=None)
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"state": "submitted", "expect_state": list(EDITABLE)})
        self._audit(actor, "report.submit", rid)
        if self.on_submit:
            self.on_submit(r, head_doc, subs[-1])
        purged = self.on_album_purge(r) if self.on_album_purge else 0
        return "Submitted to the Decision tab." + (f" The photo album ({purged} photo{'s' if purged != 1 else ''}) was deleted permanently." if purged else "")

    def add_card(self, actor: dict, rid: str, card: dict) -> int:
        """Appends an accountability card (for example from an investigation) to the working copy."""
        r = self.load(actor, rid, write=True, coedit=True)
        work = r["work"]
        cards = [c for c in work["cards"] if any(c[k] for k in ("title", "evidence", "url", "category", "summary"))]
        cards.append({**reportdoc.blank_card(), **{k: card.get(k, "") for k in ("title", "category", "url", "evidence", "summary")}})
        work["cards"] = cards
        doc = self._clean(work, rid)
        self.gw.call("PATCH", f"/v1/reports/{rid}", {"work": doc})
        return len(doc["cards"])
