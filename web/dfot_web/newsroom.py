"""The Newsroom tab for editors: the daily clock, requests, the response dock, the publish table, history and analytics.
Every button is a form post with a CSRF token; the rules (the clock, the gates, who may do what) are enforced in the core tier."""
from __future__ import annotations

from flask import Response, json, redirect, render_template, request

from .core_client import Rejected

TABS = (("requests", "Requests"), ("response", "Response dock"), ("publish", "Publish"), ("history", "History and editorials"), ("analytics", "Analytics"))
PERIODS = (("day", "Daily"), ("month", "Monthly"), ("quarter", "Quarterly"), ("year", "Annual"))
VIEWS = (("all", "All"), ("request", "Requests"), ("response", "Responses"), ("published", "Published"))


def add_newsroom(bp, signed_in, api, flash, failed):
    @bp.get("/newsroom")
    @signed_in
    def newsroom():
        tab = request.args.get("tab", "requests")
        tab = tab if tab in dict(TABS) else "requests"
        home = api("GET", "/v1/staff/newsroom")
        ctx = {"tab": tab, "tabs": TABS, "home": home, "clock": home["clock"], "counts": {k: len(home[k]) for k in ("request", "response", "ready", "hold")}}
        if tab == "history":
            since, until = request.args.get("since", ""), request.args.get("until", "")
            ctx.update(items=api("GET", "/v1/staff/newsroom/history", params={"since": since, "until": until})["items"], since=since, until=until)
        if tab == "analytics":
            q = {"period": request.args.get("period", "day"), "view": request.args.get("view", "all"), "since": request.args.get("since", ""), "until": request.args.get("until", "")}
            ctx.update(data=api("GET", "/v1/staff/newsroom/analytics", params={k: v for k, v in q.items() if v}), q=q, periods=PERIODS, views=VIEWS)
        return render_template("staff/newsroom.html", **ctx)

    @bp.post("/newsroom/new")
    @signed_in
    def newsroom_new():
        f = request.form
        try:
            api("POST", "/v1/staff/newsroom/requests", {k: f.get(k, "") for k in ("kind", "headline", "reporter", "notes", "category", "location")})
            return flash("/staff/newsroom?tab=requests", "Request added to the book.")
        except Rejected as e:
            return flash("/staff/newsroom?tab=requests", failed(e), True)

    @bp.post("/newsroom/<qid>/<any(pull,push,publish,hold,release,decline):action>")
    @signed_in
    def newsroom_action(qid, action):
        f = request.form
        back = "/staff/newsroom?tab=" + {"pull": "requests", "push": "response", "publish": "publish", "hold": f.get("tab", "requests"), "release": f.get("tab", "requests"), "decline": f.get("tab", "requests")}[action]
        try:
            res = api("POST", f"/v1/staff/newsroom/requests/{qid}/{action}", {"reason": f.get("reason", "").strip() or f.get("preset", ""), "override_reason": f.get("override_reason", "")})
            if action == "publish":
                return flash("/staff/newsroom?tab=history", f"Published. Impression score {res.get('impression')}; the report is archived in the reporter's tab.")
            return flash(back, res.get("message", "Done."))
        except Rejected as e:
            return flash(back, failed(e), True)

    @bp.get("/newsroom/api/<qid>.json")
    @signed_in
    def newsroom_api(qid):
        """The API column: what the editorials and the publishers' dock pull for one request."""
        data = api("GET", f"/v1/staff/newsroom/requests/{qid}")
        return Response(json.dumps(data, indent=2, ensure_ascii=False), mimetype="application/json", headers={"Cache-Control": "private, no-store"})
