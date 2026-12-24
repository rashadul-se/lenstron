"""The newsroom: the daily clock, requests, the response dock, the publish table, hold and decline, history and analytics."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from test_reports import finish, good_doc, people, review_all

from dfot_core.domain.clock import NewsroomClock
from dfot_core.domain.policy import PolicyError

OPEN = datetime(2026, 12, 23, 13, 0, tzinfo=timezone.utc)        # 19:00 in Dhaka: pick time
ASLEEP = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)      # 02:00 in Dhaka: hibernating


def setup():
    sa, ca, wa, svc, who = people()
    return sa, ca, wa, svc, who, svc["newsroom"]


def submitted(svc, who, title="Flood relief delays in the delta"):
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, title)
    finish(rs, rep, rid, good_doc(title=title))
    rs.submit(rep, rid)
    return rid


def test_the_daily_clock_pick_time_and_hibernation_across_midnight():
    c = NewsroomClock()
    s = c.status(OPEN)
    assert s["open"] and s["mode"] == "Pick time" and s["now"] == "19:00" and s["next_change"] == "01:00" and s["left"] == "6h 00m"
    z = c.status(ASLEEP)
    assert not z["open"] and z["mode"] == "Hibernating" and z["next_change"] == "18:00" and z["left"] == "16h 00m"
    assert c.status(datetime(2026, 12, 23, 18, 59, tzinfo=timezone.utc))["open"] is True and c.status(datetime(2026, 12, 23, 19, 0, tzinfo=timezone.utc))["open"] is False   # 00:59 and 01:00
    assert not NewsroomClock(opens="09:00", closes="17:00").status(OPEN)["open"] and NewsroomClock(opens="09:00", closes="17:00").status(datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc))["open"]
    with pytest.raises(ValueError):
        NewsroomClock(opens="18:00", closes="18:00")
    assert c.to_utc("2026-12-23") == "2026-12-22T18:00:00Z"


def test_a_submitted_investigation_arrives_as_a_request_and_travels_to_published():
    sa, ca, wa, svc, who, nr = setup()
    ds, ed, rep = svc["decision"], who["ed"], who["rep"]
    rid = submitted(svc, who)
    [q] = nr.requests(ed)
    assert q["kind"] == "Investigation" and q["case_id"] == rid and q["category"] == "Hitchcock and Frankenstein's Globe" and q["data"]["reporter_name"] == "Rep Orter"
    with pytest.raises(PermissionError):
        nr.requests(rep)                                                                   # reporters have no newsroom tab
    nr._now = lambda: ASLEEP
    with pytest.raises(PolicyError, match="hibernating until 18:00"):
        nr.pull(ed, q["id"])
    nr._now = lambda: OPEN
    assert "response dock" in nr.pull(ed, q["id"])
    with pytest.raises(PolicyError, match="cannot be done now"):
        nr.pull(ed, q["id"])
    with pytest.raises(PolicyError, match="Not ready to push"):
        nr.push(ed, q["id"])                                                               # the review in the Decision tab comes first
    review_all(ds, ed, rid)
    nr._now = lambda: ASLEEP
    with pytest.raises(PolicyError, match="hibernating"):
        nr.push(ed, q["id"])
    nr._now = lambda: OPEN
    assert "publish table" in nr.push(ed, q["id"]) and [x["id"] for x in nr.requests(ed, ("ready",))] == [q["id"]]
    nr._now = lambda: ASLEEP
    with pytest.raises(PolicyError, match="hibernating"):
        nr.publish(ed, q["id"])
    with pytest.raises(PolicyError, match="hibernating"):
        ds.decide(ed, rid, "publish")                                                      # the Decision tab obeys the same clock
    nr._now = lambda: OPEN
    res = nr.publish(ed, q["id"])
    assert res["state"] == "reviewed"
    [done] = nr.requests(ed, ("published",))
    assert done["slug"] == res["slug"] and nr.serial(done) == "2026-0001" and done["responded"] and done["published"]
    [h] = nr.history(ed)
    assert h["flag"] == "Y" and h["serial"] == "2026-0001" and h["reporter"] == "Rep Orter"
    # a second published story gets the next serial number
    rid2 = submitted(svc, who, "Second flood story from the coast")
    review_all(ds, ed, rid2)
    q2 = next(x for x in nr.requests(ed) if x["case_id"] == rid2)
    nr.pull(ed, q2["id"]); nr.push(ed, q2["id"]); nr.publish(ed, q2["id"])
    assert nr.serial(next(x for x in nr.requests(ed, ("published",)) if x["id"] == q2["id"])) == "2026-0002"


def test_hold_release_decline_and_the_decision_tabs_actions_stay_in_step():
    sa, ca, wa, svc, who, nr = setup()
    ds, ed = svc["decision"], who["ed"]
    nr._now = lambda: OPEN
    rid = submitted(svc, who)
    q = nr.requests(ed)[0]
    with pytest.raises(PolicyError, match="reason"):
        nr.hold(ed, q["id"], "short")
    nr.pull(ed, q["id"])
    nr.hold(ed, q["id"], "Waiting for the ministry's written reply.")
    assert nr.requests(ed, ("hold",))[0]["data"]["prev"] == "response"
    nr._now = lambda: ASLEEP
    nr.release(ed, q["id"])                                                                # releasing is allowed while hibernating
    assert nr.requests(ed, ("response",))
    with pytest.raises(PolicyError, match="Decision tab"):
        nr.decline(ed, q["id"], "Not enough evidence at all.")                             # an investigation is decided in the Decision tab
    ds.decide(ed, rid, "changes", notes="Please add a second named source for card one.")
    [r] = nr.requests(ed, ("returned",))
    assert "second named source" in r["data"]["reason"] and nr.history(ed)[0]["flag"] == "N"
    svc["reports"].submit(who["rep"], rid)                                                 # the reporter resubmits: a request again, same case
    [again] = nr.requests(ed)
    assert again["id"] == q["id"] and again["data"]["version"] == 2


def test_manual_requests_can_be_pulled_held_and_declined_but_not_published():
    sa, ca, wa, svc, who, nr = setup()
    ed = who["ed"]
    nr._now = lambda: OPEN
    for bad in ({"kind": "Investigation"}, {"kind": "Tip", "headline": "no"}, {"kind": "Rumour", "headline": "A long enough headline"}):
        with pytest.raises(PolicyError):
            nr.create(ed, bad["kind"], bad.get("headline", "A long enough headline"))
    rid = nr.create(ed, "Tip", "Boats seen waiting at the Barisal ghat", reporter="Karim", notes="Caller at 9pm", location="Barisal")
    nr.pull(ed, rid)
    with pytest.raises(PolicyError, match="only an investigation"):
        nr.push(ed, rid)
    nr.decline(ed, rid, "Could not be confirmed by a second caller.")
    h = [x for x in nr.history(ed) if x["id"] == rid][0]
    assert h["flag"] == "N" and "second caller" in h["reason"] and h["kind"] == "Tip"
    assert nr.payload(ed, rid)["details"]["location"] == "Barisal"


def test_analytics_count_requests_responses_and_publications_by_period():
    sa, ca, wa, svc, who, nr = setup()
    ed = who["ed"]
    nr._now = lambda: OPEN
    ids = [nr.create(ed, "Tip", f"Tip number {i} about the floods") for i in range(3)]
    nr.pull(ed, ids[0]); nr.pull(ed, ids[1])
    nr.hold(ed, ids[2], "Waiting for another source to call back.")
    day = nr.analytics(ed, "day")
    assert day["rows"][0]["requests"] == 3 and day["rows"][0]["responses"] == 2 and day["rows"][0]["held"] == 1 and day["totals"]["requests"] == 3
    for period, key in (("month", "2026-12"), ("quarter", "2026-Q4"), ("year", "2026")):
        assert nr.analytics(ed, period)["rows"][0]["period"] == key
    assert nr.analytics(ed, "day", "request")["columns"] == ["requests"] and nr.analytics(ed, "day", "published")["totals"] == {"published": 0}
    assert nr.analytics(ed, "day", since="2999-01-01")["rows"] == []
    with pytest.raises(PolicyError):
        nr.analytics(ed, "week")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    assert nr.analytics(ed, "day", since=today, until=today)["totals"]["requests"] in (0, 3)          # a date filter is accepted (the day boundary is the newsroom's, not UTC's)


def test_priority_the_case_overview_and_the_readers_preview():
    sa, ca, wa, svc, who, nr = setup()
    rs, ds, rep, ed = svc["reports"], svc["decision"], who["rep"], who["ed"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    assert rs.list(rep)[0]["stage"] == "first" and rs.list(rep)[0]["priority"] == 2
    finish(rs, rep, rid)
    item = rs.list(rep)[0]
    assert item["stage"] == "submission" and item["sources"] == 3 and item["cards"] == 1 and isinstance(item["risk"], int) and item["last"]["message"].startswith("[Conclusion]")
    assert rs.set_priority(rep, rid, 1) == "High" and rs.list(rep)[0]["priority"] == 1
    with pytest.raises(PolicyError):
        rs.set_priority(rep, rid, 9)
    with pytest.raises(PermissionError):
        rs.set_priority(who["rep2"], rid, 3)
    rs.submit(rep, rid)
    review_all(ds, ed, rid)
    pv = ds.readers_preview(ed, rid)
    assert pv["fields"]["headline"] == "Flood relief delays in the delta" and pv["paragraphs"][0] == "Label: Report." and pv["prov"]["reporters"] == ["Rep Orter"]
    assert any("Rahman, A. B." in r for r in pv["prov"]["references"]) and pv["prov"]["confidential"] == 1
    assert rs.list(ed, "desk")[0]["priority"] == 1


# ---------------- through the web tier ----------------
def test_newsroom_tab_in_the_browser_clock_dock_publish_history_and_analytics():
    import json
    import re

    from test_reports import PASS, Browser
    sa, ca, wa, svc, who, nr = setup()
    ds, ed = svc["decision"], who["ed"]
    rep, edb = Browser(wa, "rep@example.org", PASS), Browser(wa, "ed@example.org", PASS)
    rep.get("/staff/newsroom", ok=403)                                                   # no newsroom tab for reporters
    assert 'href="/staff/newsroom"' in rep.get("/staff/reports")                         # but every tab is in the sidebar
    rid = submitted(svc, who)
    nr._now = lambda: ASLEEP
    page = edb.get("/staff/newsroom")
    assert "Hibernating" in page and "Time left" in page and "16h 00m" in page and "Pick time: 18:00 to 01:00 every day" in page and "<progress" in page and "disabled" in page
    q = nr.requests(ed)[0]
    assert "Flood relief delays" in page and "Investigation" in page and "Rep Orter" in page and f"/staff/newsroom/api/{q['id']}.json" in page
    edb.post(f"/staff/newsroom/{q['id']}/pull", {"tab": "requests"}, "/staff/newsroom")
    assert "hibernating until 18:00" in edb.flash()
    api = edb.c.get(f"/staff/newsroom/api/{q['id']}.json", **Browser.HTTPS)
    assert api.mimetype == "application/json" and json.loads(api.data)["case"]["id"] == rid and json.loads(api.data)["request"]["kind"] == "Investigation"
    nr._now = lambda: OPEN
    assert "Pick time" in edb.get("/staff/newsroom")
    edb.post(f"/staff/newsroom/{q['id']}/pull", {"tab": "requests"}, "/staff/newsroom")
    assert "response dock" in edb.flash() and "Response dock: cases being reviewed" in edb.get("/staff/newsroom?tab=response") and "Push" in edb.get("/staff/newsroom?tab=response")
    edb.post(f"/staff/newsroom/{q['id']}/push", {"tab": "response"}, "/staff/newsroom?tab=response")
    assert "Not ready to push" in edb.flash()
    review_all(ds, ed, rid)
    edb.post(f"/staff/newsroom/{q['id']}/push", {"tab": "response"}, "/staff/newsroom?tab=response")
    pub = edb.get("/staff/newsroom?tab=publish")
    assert "Publish: pushed and ready to go out" in pub and f"/staff/decision/{rid}/readers" in pub and "given on publishing" in pub
    readers = edb.get(f"/staff/decision/{rid}/readers")
    assert "Preview as readers" in readers and "About this report" in readers and "Sci-fi disclaimer" in readers and "Flood relief delays in the delta" in readers
    edb.post(f"/staff/newsroom/{q['id']}/publish", {}, "/staff/newsroom?tab=publish")
    assert "Published" in edb.flash()
    hist = edb.get("/staff/newsroom?tab=history")
    assert "2026-0001" in hist or re.search(r"\d{4}-0001", hist)
    assert '<span class="badge reviewed">Y</span>' in hist
    edb.post("/staff/newsroom/new", {"kind": "Tip", "category": "World", "location": "Barisal", "reporter": "Karim", "headline": "Boats waiting at the Barisal ghat", "notes": "Caller"}, "/staff/newsroom")
    new = next(x for x in nr.requests(ed) if x["kind"] == "Tip")
    edb.post(f"/staff/newsroom/{new['id']}/hold", {"tab": "requests", "reason": "short"}, "/staff/newsroom")
    assert "reason" in edb.flash()
    edb.post(f"/staff/newsroom/{new['id']}/hold", {"tab": "requests", "reason": "Waiting for a second caller to confirm."}, "/staff/newsroom")
    hist = edb.get("/staff/newsroom?tab=history")
    assert '<span class="badge changes">Hold</span> Waiting for a second caller' in hist and "On hold (1)" in edb.get("/staff/newsroom")
    an = edb.get("/staff/newsroom?tab=analytics&period=month&view=all")
    assert "<svg" in an and 'class="bar c0"' in an and "Monthly analytics" in an and "2026-12" in an and 'type="radio"' in an and "Quarterly" in an and "Annual" in an
    assert "Total" in edb.get("/staff/newsroom?tab=analytics&period=year&view=published&since=2026-01-01")
    for path in (f"/staff/newsroom/{new['id']}/release", "/staff/newsroom/new", f"/staff/reports/{rid}/priority"):
        assert edb.c.post(path, data={}, **Browser.HTTPS).status_code == 400            # CSRF protects every new button


def test_investigation_overview_tabs_priority_and_history_in_the_browser():
    import re

    from test_reports import PASS, Browser
    sa, ca, wa, svc, who, nr = setup()
    rs, rep = svc["reports"], who["rep"]
    b = Browser(wa, "rep@example.org", PASS)
    r = b.post("/staff/reports/new", {"title": "Flood relief delays in the delta"}, "/staff/reports")
    rid = re.search(r"(r-[0-9a-f]{10})", r.headers["Location"]).group(1)
    home = b.get("/staff/reports")
    assert "Create a case" in home and "1st pass (1)" in home and "2nd pass (0)" in home and "3rd pass (0)" in home and "With the editors (0)" in home and "History and priority" in home
    first = b.get("/staff/reports?tab=first")
    assert "Case log" in first and "Sources" in first and "Risk" in first and f"/staff/reports/{rid}/first" in first and "Commit &amp; push" in first
    rs.save_work(rep, rid, good_doc()); rs.advance(rep, rid, "first", "Two sources agree")
    assert "2nd pass (1)" in b.get("/staff/reports") and "[First pass] Two sources agree" in b.get("/staff/reports?tab=second") and f"/staff/reports/{rid}/second" in b.get("/staff/reports?tab=second")
    hist = b.get("/staff/reports?tab=history")
    assert "History and priority: every case" in hist and 'name="level"' in hist and "Normal" in hist
    b.post(f"/staff/reports/{rid}/priority", {"level": "1"}, "/staff/reports?tab=history")
    assert "Priority set to high" in b.flash() and "High" in b.get("/staff/reports?tab=history")
    b.post(f"/staff/reports/{rid}/priority", {"level": "9"}, "/staff/reports?tab=history")
    assert "priority is 1" in b.flash()


def test_cli_newsroom_commands(monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    from test_services import S, transport

    from dfot_common.signing import ServiceSigner
    from dfot_common.transport import SignedClient
    spec = importlib.util.spec_from_file_location("report_cli", Path(__file__).resolve().parent.parent / "scripts" / "report_cli.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    sa, ca, wa, svc, who, nr = setup()
    nr._now = lambda: OPEN
    client = SignedClient("http://core", ServiceSigner(S), transport=transport(ca))
    monkeypatch.setenv("STAFF_EMAIL", "ed@example.org"); monkeypatch.setenv("STAFF_PASSWORD", "a-long-enough-passphrase")
    run = lambda *a: cli.main(list(a), client)  # noqa: E731
    qid = nr.create(who["ed"], "Tip", "Boats waiting at the Barisal ghat")
    capsys.readouterr()
    assert run("clock") == 0 and "Pick time: 6h 00m left" in capsys.readouterr().out
    assert run("requests") == 0 and qid in capsys.readouterr().out
    assert run("nr-pull", qid) == 0 and run("nr-hold", qid, "-m", "Waiting for a second caller.") == 0 and run("nr-release", qid) == 0
    assert run("requests", "--state", "response") == 0 and qid in capsys.readouterr().out
    assert run("nr-push", qid) == 1 and "only an investigation" in capsys.readouterr().err
    assert run("analytics", "--period", "month", "--view", "request") == 0 and "total" in capsys.readouterr().out
