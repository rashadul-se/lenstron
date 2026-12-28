"""The Reporter tab (develop a report with git-style commands) and the Decision tab (editors). Server-rendered, no scripts:
every action is a form post, with CSRF tokens, and the rules are enforced in the core tier."""
from __future__ import annotations

import base64
import binascii
import re
import secrets
from decimal import Decimal, InvalidOperation

from flask import Response, abort, g, redirect, render_template, request

from dfot_common import markup

from .core_client import Rejected
from .newsroom import add_newsroom

FLASH = "dfot_flash"
TABS = ("first", "second", "third", "conclusion", "submission")
NEXT = {"basics": "first", "first": "second", "second": "third", "third": "conclusion", "conclusion": "submission"}
TAB_LABEL = {"first": "First pass", "second": "Second pass", "third": "Third pass", "conclusion": "Conclusion", "submission": "Submission", "basics": "Basics"}


def _cents(text: str, what: str) -> int:
    try:
        n = int((Decimal((text or "").strip() or "0") * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        raise Rejected(f"enter {what} as a number such as 1250.50", 400) from None
    if n < 0:
        raise Rejected(f"{what} cannot be negative", 400)
    return n


def _lines(text: str) -> list:
    return [l.strip() for l in (text or "").replace("\r", "").split("\n") if l.strip()]


def _items(text: str) -> list:
    return [p.strip() for l in (text or "").replace("\r", "").split("\n") for p in l.split(",") if p.strip()]


def _multi(f, name: str) -> list:
    """Ticked options plus anything typed into the 'add new' box (separated by commas or new lines)."""
    return [*f.getlist(name), *_items(f.get(name + "_new", ""))]


def _single(f, name: str) -> str:
    return (f.get(name + "_new", "").strip() or f.get(name, "")).strip()


def _count(f, name: str, cap: int) -> int:
    v = f.get(name, "0")
    return min(int(v), cap) if v.isdigit() else 0


def parse_tab(tab: str, f) -> dict:
    """Turns one tab's form into the part of the report that tab owns. The core tier validates it again."""
    if tab == "basics":
        return {"title": f.get("title", ""), "section": f.get("section", ""), "location": f.get("location", ""), "sponsor": f.get("sponsor", ""), "sponsored_amount": _cents(f.get("sponsored_amount", ""), "the sponsored amount"),
                "key_text": f.get("key_text", ""), "key_image": f.get("key_image", ""), "key_wave": f.get("key_wave", "")}
    if tab == "first":
        srcs = [{"id": f.get(f"s{i}_id", ""), **{k: f.get(f"s{i}_{k}", "") for k in ("kind", "privacy", "title", "author", "year", "container", "detail", "url", "accessed", "note", "strength")}}
                for i in range(_count(f, "sn", 40))]
        cards = [{**{k: f.get(f"c{i}_{k}", "") for k in ("title", "category", "url", "evidence", "summary")}, "findings": _lines(f.get(f"c{i}_findings", "")), "refs": f.getlist(f"c{i}_refs")}
                 for i in range(_count(f, "cn", 30))]
        return {"sources": srcs, "cards": cards, "first": {k: f.get("f_" + k, "") for k in ("summary", "finding", "validity", "strength")}}
    if tab == "second":
        return {"second": {"competitors": _multi(f, "competitors"), "compare": _multi(f, "compare"), "contrast": _multi(f, "contrast"), "notes": f.get("notes", "")}, "body": f.get("body", "")}
    if tab == "third":
        return {"third": {**{k: _multi(f, k) for k in ("impact", "media_theory", "crisis_theory", "crim_theory")}, "summary": f.get("summary", "")}}
    if tab == "conclusion":
        return {"conclusion": {"map_mode": f.get("map_mode", "weight"), "map_words": _items(f.get("map_words", "")), "propositions": _lines(f.get("propositions", "")),
                               "argument_types": f.getlist("argument_types"), "arg_forms": _multi(f, "arg_forms"), "reasoning": _single(f, "reasoning"), "fuzzy_system": f.get("fuzzy_system", ""),
                               "degrees": _lines(f.get("degrees", "")), "validity": _single(f, "validity"), "formal_premises": _lines(f.get("formal_premises", "")),
                               "formal_conclusion": f.get("formal_conclusion", ""), "scope": f.get("scope", "Full report"), "evidence": _lines(f.get("evidence", "")),
                               "support": f.getlist("support"), "media_urls": [{"kind": f.get(f"m{i}_kind", ""), "url": f.get(f"m{i}_url", ""), "caption": f.get(f"m{i}_caption", "")}
                                                                              for i in range(_count(f, "mn", 12))]}}
    return {"requests": {"payout": _cents(f.get("payout", ""), "the payout"), "poll_question": f.get("poll_question", ""), "poll_options": _lines(f.get("poll_options", "")),
                         "focus_group": _lines(f.get("focus_group", ""))}}


def add_reports(bp, signed_in, core, secure: bool):
    from .app import options

    def flash(url: str, text: str, error: bool = False):
        resp = redirect(url)
        resp.set_cookie(FLASH, base64.urlsafe_b64encode((("e:" if error else "o:") + text[:300]).encode()).decode(), httponly=True, secure=secure,
                        samesite="Strict", path="/staff", max_age=60)
        return resp

    @bp.app_context_processor
    def _flash():
        raw, out = request.cookies.get(FLASH), None
        if raw:
            try:
                s = base64.urlsafe_b64decode(raw.encode()).decode()
                out = {"error": s.startswith("e:"), "text": s[2:]}
            except (binascii.Error, ValueError, UnicodeDecodeError):
                out = None
        return {"flash": out, "options": options(), "pulse": get_pulse}

    def get_pulse():
        """The editors' impression score and reader totals, fetched once per page and only when a template asks for it."""
        if not hasattr(g, "_pulse"):
            try:
                g._pulse = api("GET", "/v1/staff/pulse")
            except Exception:                                   # reporters have no pulse; a busy core must never break a page
                g._pulse = None
        return g._pulse

    @bp.after_request
    def _clear_flash(resp):
        if request.cookies.get(FLASH) and resp.status_code < 300:
            resp.delete_cookie(FLASH, path="/staff")
        return resp

    def api(method, path, payload=None, params=None):
        return core._json(method, path, payload, params, token=g.token)

    def failed(e: Rejected):
        if e.status in (401, 403):
            raise e
        return str(e)

    add_newsroom(bp, signed_in, api, flash, failed)

    # ---------------- photo journalism ----------------
    def photos_page(rid, error=None, posted=None, status=200):
        v, a = api("GET", f"/v1/staff/reports/{rid}"), api("GET", f"/v1/staff/reports/{rid}/album")
        if posted:
            for p in a["photos"]:
                p.update(posted["photos"].get(p["id"], {}))
            a["info"] = {**a["info"], **posted["info"]}
        return render_template("staff/report_photos.html", v=v, a=a, tab="photos", error=error, tab_label=TAB_LABEL), status

    @bp.get("/reports/<rid>/photos")
    @signed_in
    def report_photos(rid):
        return photos_page(rid)[0]

    @bp.get("/reports/<rid>/photos/<pid>")
    @signed_in
    def report_photo(rid, pid):
        try:
            m = api("GET", f"/v1/staff/reports/{rid}/album/{pid}")
        except Rejected as e:
            if e.status in (401, 403):
                raise
            abort(404)
        return Response(base64.b64decode(m["data"]), mimetype=m["mime"], headers={"Cache-Control": "private, no-store", "Content-Disposition": "inline"})

    def parse_album(f):
        photos = {}
        for i in range(_count(f, "pn", 5)):
            pid = f.get(f"p{i}_id", "")
            photos[pid] = {k: f.get(f"p{i}_{k}", "") for k in ("label", "event", "purpose", "people", "caption", "publisher_kind", "publisher_name", "rights", "tier", "claim", "verification", "coi")}
            photos[pid]["no_people"] = bool(f.get(f"p{i}_no_people"))
        info = {k: f.get(k, "") for k in ("mission", "key_findings", "connection", "missing_voices", "confidence")}
        info.update(audiences=_multi(f, "audiences"), no_links=bool(f.get("no_links")))
        return photos, info

    @bp.post("/reports/<rid>/photos")
    @signed_in
    def report_photos_post(rid):
        f, act = request.form, request.form.get("action", "save")
        photos, info = parse_album(f)
        here = f"/staff/reports/{rid}/photos"
        try:
            if act.startswith("usecolour-"):                                    # take the colour-psychology caption as the caption
                a = api("GET", f"/v1/staff/reports/{rid}/album")
                for p in a["photos"]:
                    if p["id"] == act[10:] and p["id"] in photos:
                        photos[p["id"]]["caption"] = p.get("suggested", "")
            api("PUT", f"/v1/staff/reports/{rid}/album", {"photos": photos, "info": info})
            up = request.files.get("photo_file")
            if up and up.filename:
                api("POST", f"/v1/staff/reports/{rid}/album/photo", {"name": up.filename, "data": base64.b64encode(up.read(700_001)).decode()})
            if act.startswith("delphoto-"):
                api("DELETE", f"/v1/staff/reports/{rid}/album/{act[9:]}")
                return flash(here + "#photos", "Photo removed from the album.")
            if act == "carry":
                return flash(here, api("POST", f"/v1/staff/reports/{rid}/album/carry")["message"])
            return flash(here + ("#photos" if up and up.filename else "#top"), "Album saved.")
        except Rejected as e:
            if e.status in (401, 403):
                raise
            return photos_page(rid, error=str(e), posted={"photos": photos, "info": {k: v for k, v in info.items() if k != "audiences"}}, status=400)

    # ---------------- the case file and the employees ----------------
    @bp.get("/case")
    @signed_in
    def case_search():
        cid = request.args.get("id", "").strip()
        if not cid:
            return render_template("staff/case_find.html")
        if not re.match(r"^[rq]-[0-9a-f]{10}$", cid):
            return flash(request.referrer and "/staff/reports?tab=history" or "/staff/reports?tab=history", "Enter a case number like r-1a2b3c4d5e or a request token like q-1a2b3c4d5e.", True)
        return redirect(f"/staff/case/{cid}")

    def case_page(cid, tab):
        try:
            tl = api("GET", f"/v1/staff/case/{cid}")
            fc = api("GET", f"/v1/staff/case/{cid}/faces", params={"kind": request.args.get("kind", "")}) if tab == "faces" else None
        except Rejected as e:
            return flash("/staff/reports?tab=history", failed(e), True)
        return render_template("staff/case_file.html", tl=tl, fc=fc, tab=tab, cid=cid)

    @bp.get("/case/<cid>")
    @signed_in
    def case_file(cid):
        return case_page(cid, "timeline")

    @bp.get("/case/<cid>/faces")
    @signed_in
    def case_faces(cid):
        return case_page(cid, "faces")

    @bp.get("/employees")
    @signed_in
    def employees():
        data = api("GET", "/v1/staff/employees", params={"category": request.args.get("category", ""), "sort": request.args.get("sort", "score")})
        return render_template("staff/employees.html", d=data)

    @bp.get("/employees/<int:uid>")
    @signed_in
    def employee(uid):
        data = api("GET", f"/v1/staff/employees/{uid}", params={"category": request.args.get("category", ""), "sort": request.args.get("sort", "contribution")})
        return render_template("staff/employee.html", d=data)

    # ---------------- the Reporter tab ----------------
    @bp.get("/reports")
    @signed_in
    def reports_home():
        items = sorted(api("GET", "/v1/staff/reports")["items"], key=lambda i: (i.get("priority") or 2, i["updated"]))
        for i in items:
            i["stage"] = i.get("stage") or "first"
        groups = {"create": [], "first": [i for i in items if i["state"] in ("draft", "changes") and i["stage"] == "first"],
                  "second": [i for i in items if i["state"] in ("draft", "changes") and i["stage"] == "second"],
                  "third": [i for i in items if i["state"] in ("draft", "changes") and i["stage"] == "third"],
                  "conclusion": [i for i in items if i["state"] in ("draft", "changes") and i["stage"] in ("conclusion", "submission")],
                  "decision": [i for i in items if i["state"] in ("submitted", "publishing")], "history": items}
        try:
            coedit = [i for i in api("GET", "/v1/staff/reports", params={"scope": "coedit"})["items"]]       # only editors may ask: others get none
        except Rejected:
            coedit = None
        for i in coedit or []:
            i["stage"] = i.get("stage") or "first"
        groups["coedit"] = coedit or []
        tab = request.args.get("tab", "create")
        tab = {"develop": "create", "archive": "history"}.get(tab, tab)
        return render_template("staff/reports.html", tab=tab if tab in groups else "create", groups=groups, coedit=coedit, archive=[i for i in items if i["state"] == "reviewed"], record=api("GET", "/v1/staff/record"))

    @bp.post("/reports/<rid>/priority")
    @signed_in
    def report_priority(rid):
        try:
            msg = api("PUT", f"/v1/staff/reports/{rid}/priority", {"level": int(request.form.get("level", "0") or 0)})["message"]
            return flash("/staff/reports?tab=history", f"Priority set to {msg.lower()}.")
        except Rejected as e:
            return flash("/staff/reports?tab=history", failed(e), True)

    @bp.post("/reports/new")
    @signed_in
    def reports_new():
        try:
            rid = api("POST", "/v1/staff/reports", {"title": request.form.get("title", ""), "fork": request.form.get("fork", "")})["id"]
            return flash(f"/staff/reports/{rid}", "Report started. Make your first commit when the draft is ready.")
        except Rejected as e:
            return flash("/staff/reports", failed(e), True)

    def tab_page(rid, tab, error=None, posted=None, status=200):
        v = api("GET", f"/v1/staff/reports/{rid}")
        if tab != "basics" and v["stages"].get(tab) == "locked":
            return flash(f"/staff/reports/{rid}/" + next(k for k in TABS if v["stages"][k] == "current"),
                         "Finish and commit the earlier pass first: each pass opens when the one before it is committed.", True), 302
        if posted:
            v["work"] = {**v["work"], **posted}
        ctx = {"v": v, "error": error, "tab": tab, "tab_label": TAB_LABEL, "next_tab": NEXT.get(tab)}
        if tab == "conclusion":
            q = {"mode": request.args.get("mode", ""), "words": request.args.get("words", "")} if request.args.get("mode") else None
            ctx["m"] = api("GET", f"/v1/staff/reports/{rid}/map", params=q)
        if tab == "submission":
            ctx["p"] = api("GET", f"/v1/staff/reports/{rid}/preview")
        return render_template(f"staff/report_{tab}.html", **ctx), status

    @bp.get("/reports/<rid>")
    @signed_in
    def report_basics(rid):
        return tab_page(rid, "basics")[0]

    @bp.get("/reports/<rid>/<any(first,second,third,conclusion,submission):tab>")
    @signed_in
    def report_tab(rid, tab):
        out = tab_page(rid, tab)
        return out[0]

    def handle(rid, tab):
        f, act = request.form, request.form.get("action", "save")
        posted = None
        try:
            data = parse_tab("basics" if tab == "basics" else tab, f)
            posted = data
            if tab == "first":
                if act.startswith("delsource-") and act[10:].isdigit() and int(act[10:]) < len(data["sources"]):
                    del data["sources"][int(act[10:])]
                if act == "addsource":
                    data["sources"].append({"id": secrets.token_hex(4), "kind": "book", "privacy": "public", "title": "", "author": "", "year": "", "container": "", "detail": "", "url": "", "accessed": "", "note": "", "strength": ""})
                if act.startswith("delcard-") and act[8:].isdigit() and int(act[8:]) < len(data["cards"]):
                    del data["cards"][int(act[8:])]
                if act == "addcard":
                    data["cards"].append({"title": "", "category": "", "url": "", "evidence": "", "summary": "", "findings": [], "refs": []})
            if tab == "conclusion":
                c = data["conclusion"]
                if act.startswith("delmedia-") and act[9:].isdigit() and int(act[9:]) < len(c["media_urls"]):
                    del c["media_urls"][int(act[9:])]
                if act == "addmedia":
                    c["media_urls"].append({"kind": "image", "url": "", "caption": ""})
                if act == "template":
                    t = api("GET", "/v1/staff/reasoning/template", params={"form": f.get("template_form", "")})
                    if t["premises"] is None:
                        raise Rejected("that argument form is not written with propositions (induction, pigeonhole and so on): describe it in the proposition list", 400)
                    c["formal_premises"], c["formal_conclusion"] = t["premises"], t["conclusion"]
                    c["arg_forms"] = [*c["arg_forms"], f.get("template_form", "")]
            api("PUT", f"/v1/staff/reports/{rid}/stage/{tab}", {"data": data})
        except Rejected as e:
            return tab_page(rid, tab, error=failed(e), posted=posted, status=400)
        try:
            for field, role in (("key_image_file", "key_image"), ("key_wave_file", "key_wave"), ("support_file", "support")):
                up = request.files.get(field)
                if up and up.filename:
                    api("POST", f"/v1/staff/reports/{rid}/media", {"role": role, "name": up.filename, "data": base64.b64encode(up.read(800_001)).decode()})
            here = f"/staff/reports/{rid}" + ("" if tab == "basics" else f"/{tab}")
            if act == "coedit_commit":
                msg = api("POST", f"/v1/staff/reports/{rid}/git", {"op": "commit", "message": f.get("message", "").strip() or f.get("preset", "")})["message"]
                return flash(here, msg)
            if act == "advance":
                msg = api("POST", f"/v1/staff/reports/{rid}/advance", {"stage": tab, "message": f.get("message", "").strip() or f.get("preset", "")})["message"]
                return flash(f"/staff/reports/{rid}/{NEXT[tab]}", msg)
            if act == "submit":
                if not f.get("confirm"):
                    raise Rejected("tick the box to confirm that you have read the final review", 400)
                return flash("/staff/reports?tab=decision", api("POST", f"/v1/staff/reports/{rid}/submit")["message"])
            if act == "preview":
                return redirect(f"/staff/reports/{rid}/preview")
            if act == "template":
                return flash(here + "#argument", "Argument template inserted. Edit the variables to match your propositions.")
            return flash(here + "#" + ("sources" if act.endswith("source") or act.startswith("delsource") else "cards" if "card" in act else "media" if "media" in act else "top"),
                         "Saved. Commit this pass when you are satisfied to move to the next one." if tab in NEXT else "Saved.")
        except Rejected as e:
            return flash(here, failed(e), True)

    @bp.post("/reports/<rid>")
    @signed_in
    def report_basics_post(rid):
        return handle(rid, "basics")

    @bp.post("/reports/<rid>/<any(first,second,third,conclusion,submission):tab>")
    @signed_in
    def report_tab_post(rid, tab):
        return handle(rid, tab)

    @bp.post("/reports/<rid>/git")
    @signed_in
    def report_git(rid):
        f = request.form
        back = "/staff/reports/" + rid + ("/history" if f.get("next") == "history" else "")
        payload = {"op": f.get("op", ""), **{k: f.get(k, "") for k in ("message", "name", "source", "field", "side", "to", "at", "branch") if f.get(k)}}
        payload["switch"] = bool(f.get("switch"))
        try:
            return flash(back, api("POST", f"/v1/staff/reports/{rid}/git", payload)["message"])
        except Rejected as e:
            return flash(back, failed(e), True)

    @bp.get("/reports/<rid>/history")
    @signed_in
    def report_history(rid):
        v = api("GET", f"/v1/staff/reports/{rid}")
        a, b = request.args.get("a", "head"), request.args.get("b", "work")
        diff, error = None, None
        try:
            diff = api("GET", f"/v1/staff/reports/{rid}/diff", params={"a": a, "b": b})["items"]
        except Rejected as e:
            error = failed(e)
        return render_template("staff/report_history.html", v=v, log=api("GET", f"/v1/staff/reports/{rid}/log")["items"], diff=diff, a=a, b=b, error=error, tab="history")

    @bp.get("/reports/<rid>/media/<mid>")
    @signed_in
    def report_media(rid, mid):
        m = api("GET", f"/v1/staff/reports/{rid}/media/{mid}")
        name = "".join(ch for ch in m["name"] if ch.isalnum() or ch in "._- ")[:80] or "file"
        return Response(base64.b64decode(m["data"]), mimetype=m["mime"], headers={"Cache-Control": "private, no-store", "Content-Disposition": f'inline; filename="{name}"'})

    @bp.route("/reports/<rid>/investigate", methods=["GET", "POST"])
    @signed_in
    def report_investigate(rid):
        v, result, error = api("GET", f"/v1/staff/reports/{rid}"), None, None
        if request.method == "POST":
            try:
                result = api("POST", f"/v1/staff/reports/{rid}/investigate", {"prompt": request.form.get("prompt", ""), "url": request.form.get("url", "")})
            except Rejected as e:
                error = failed(e)
        return render_template("staff/report_investigate.html", v=v, result=result, error=error, prompt=request.form.get("prompt", ""), url=request.form.get("url", ""), tab="investigate")

    @bp.post("/reports/<rid>/card")
    @signed_in
    def report_card(rid):
        f = request.form
        try:
            n = api("POST", f"/v1/staff/reports/{rid}/card", {"card": {k: f.get(k, "") for k in ("title", "category", "url", "evidence")}})["cards"]
            return flash(f"/staff/reports/{rid}/first#cards", f"Added as evidence card {n}. Fill in its sources and findings, then commit.")
        except Rejected as e:
            return flash(f"/staff/reports/{rid}/investigate", failed(e), True)

    @bp.get("/reports/<rid>/preview")
    @signed_in
    def report_preview(rid):
        return render_template("staff/report_preview.html", p=api("GET", f"/v1/staff/reports/{rid}/preview"), tab="preview")

    # ---------------- the Decision tab ----------------
    @bp.get("/decision")
    @signed_in
    def decision_home():
        return render_template("staff/decision.html", items=api("GET", "/v1/staff/decision")["items"], decided=api("GET", "/v1/staff/reports", params={"scope": "decided"})["items"])

    @bp.get("/decision/<rid>/readers")
    @signed_in
    def decision_readers(rid):
        return render_template("staff/decision_readers.html", p=api("GET", f"/v1/staff/decision/{rid}/readers"))

    @bp.get("/decision/<rid>")
    @signed_in
    def decision_review(rid):
        return render_template("staff/decision_review.html", p=api("GET", f"/v1/staff/decision/{rid}", params={"override": request.args.get("override", "")}))

    @bp.post("/decision/<rid>")
    @signed_in
    def decision_post(rid):
        f, act = request.form, request.form.get("action", "save")
        back = f"/staff/decision/{rid}"
        try:
            for oid in f.getlist("oid"):
                if "st-" + oid not in f and not f.get("rm-" + oid):
                    continue
                api("POST", f"/v1/staff/decision/{rid}/outreach", {"action": "update", "id": oid, "status": f.get("st-" + oid, ""), "note": f.get("nt-" + oid, ""), "remove": bool(f.get("rm-" + oid))})
            if f.get("o_name", "").strip() or f.get("o_purpose", "").strip():
                api("POST", f"/v1/staff/decision/{rid}/outreach", {"action": "add", "channel": f.get("o_channel"), "name": f.get("o_name"), "contact": f.get("o_contact"), "purpose": f.get("o_purpose")})
            srcs = {k[3:]: {"privacy": f.get(k, ""), "text": f.get("rt-" + k[3:], ""), "drop": bool(f.get("rd-" + k[3:]))} for k in f if k.startswith("rp-")}
            by = {"reporters": f.getlist("by_rep"), "extra": f.get("by_extra", ""), "desk": f.get("by_desk_new", "").strip() or f.get("by_desk", "")}
            review = {"dewey": f.get("dewey", ""), "stream": f.get("stream", "auto"), "risk": f.get("risk", ""), "risk_reason": f.get("risk_reason", ""), "sources": srcs, "byline": by,
                      "card_verdicts": {k[2:]: f[k] for k in f if k.startswith("v-") and f[k]}, "legal": {k[3:]: f[k] for k in f if k.startswith("lg-") and f[k]},
                      "sources_ok": bool(f.get("sources_ok")), "theory_ok": bool(f.get("theory_ok")), **{k: f.get(k, "") for k in ("label", "rating", "legal_notes", "theory_notes", "mass_notes", "notes")}}
            api("POST", f"/v1/staff/decision/{rid}/review", review)
            if act == "focus":
                n = api("POST", f"/v1/staff/decision/{rid}/outreach", {"action": "focus"})["added"]
                return flash(back, f"{n} focus-group letter(s) added.")
            if act in ("publish", "changes", "reject"):
                res = api("POST", f"/v1/staff/decision/{rid}/decide", {"action": act, "notes": f.get("notes", "").strip() or f.get("note_preset", ""), "override_reason": f.get("override_reason", "")})
                text = {"publish": f"Published. Impression score {res.get('impression')}. The report is archived in the reporter's tab.", "changes": "Sent back to the reporter with your notes.",
                        "reject": f"Rejected and archived with impression score {res.get('impression')}."}[act]
                return flash("/staff/decision", text)
            return flash(back, "Review saved.")
        except Rejected as e:
            return flash(back, failed(e), True)
