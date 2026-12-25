"""Originality vetting, time to decision, the pulse, the employee catalogue, and the case file with Real Faces."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from test_reports import STORY, finish, good_doc, review_all

from dfot_core.domain import estimate, impression, reportdoc, vetting
from dfot_core.domain.policy import PolicyError
from dfot_core.mapping import faces
from test_newsroom import OPEN, setup, submitted

NAMES = ("Minister Abdul Karim said on 23 December 2026 that Tk 5 crore was spent and 40% of the 4,000 families reached shelters in Khulna. The Ministry of Relief denied delays on Monday. "
         "Abdul Karim told reporters in Dhaka that boats reached Barisal. Critics in Khulna disagreed with Abdul Karim and the Ministry of Relief.")


# ---------- pure modules ----------
def test_shingles_overlap_tags_and_attribution():
    a = "the ministry said boats were sent on tuesday to the delta villages but families in three villages say they arrived a day later than promised " * 2
    assert len(vetting.shingles(a)) > 10 and vetting.shingles(a) == vetting.shingles(a.upper())               # one-way, case-insensitive fingerprints
    assert vetting.tag(0.05, False) == 1 and vetting.tag(0.3, False) == 0 and vetting.tag(0.3, True) == 1 and vetting.tag(0.6, False) == -1 and vetting.tag(0.6, True) == 0
    doc = {"sources": [{"title": "Flood relief in the delta", "url": "", "author": ""}], "cards": [], "conclusion": {"evidence": []}}
    assert vetting.attributed({"title": "Flood relief in the delta"}, doc) and not vetting.attributed({"title": "Another title entirely"}, doc)
    assert vetting.verdict(5, [], doc, {})["tag"] == 1                                                      # too short to compare


def test_time_to_decision_uses_queueing_and_the_hick_hyman_law_and_tags_the_delay():
    assert estimate.hick_hyman(0) == pytest.approx(2.0) and estimate.hick_hyman(7) == pytest.approx(2.0 + 1.6 * 3)
    e = estimate.estimate(open_checks=7, ahead=3, service=40)
    assert e["queue"] == 120 and e["decision"] == 6.8 and e["minutes"] == 127 and e["fitted"]
    assert estimate.estimate(1, 0, None)["service"] == 30 and not estimate.estimate(1, 0, None)["fitted"]
    assert [estimate.delay_tag(w, 60)["tag"] for w in (30, 45, 60, 74, 75, 120)] == [1, 1, 0, 0, -1, -1]
    assert estimate.delay_tag(10, None)["tag"] == 0 and estimate.typical([10, 30, 20, None]) == 20 and estimate.human(135) == "2h 15m"
    assert impression.interpret(90)["band"] == "Outstanding" and impression.interpret(10)["band"] == "Needs work" and impression.interpret(None)["score"] is None


def test_real_faces_ner_with_shannon_scores():
    f = faces.build(NAMES)
    by = {r["name"]: r for r in f["rows"]}
    assert by["Abdul Karim"]["kind"] == "person" and by["Abdul Karim"]["mentions"] == 3 and by["Khulna"]["kind"] == "place" and by["Ministry of Relief"]["kind"] == "organisation"
    assert by["23 December 2026"]["kind"] == "date" and by["40%"]["kind"] == "percent" and any(r["kind"] == "money" for r in f["rows"]) and any(r["kind"] == "quantity" for r in f["rows"])
    assert "December" not in by and "Monday" in by                                                          # a month inside a date is not a separate entity
    assert abs(sum(r["share"] for r in f["rows"]) - 100) < 1.5 and f["H"] > 2 and by["Abdul Karim"]["initials"] == "AK" and f["rows"] == sorted(f["rows"], key=lambda r: (-r["shannon"], r["name"]))
    assert {r["kind"] for r in faces.build(NAMES, "person")["rows"]} == {"person"} and faces.build("")["rows"] == []


# ---------- originality vetting through the report service ----------
def test_copying_between_reports_is_tagged_on_commits_and_branches_and_blocks_until_the_copyright_check():
    sa, ca, wa, svc, who, nr = setup()
    rs, ds, ed = svc["reports"], svc["decision"], who["ed"]
    a = rs.create(who["rep"], "Flood relief delays in the delta"); finish(rs, who["rep"], a)
    assert rs.log(who["rep"], a)[0]["vet"]["tag"] == 1                                                      # nothing to copy from: original
    b = rs.create(who["rep2"], "A very similar story from the coast")
    rs.save_work(who["rep2"], b, good_doc(title="A very similar story from the coast")); rs.git(who["rep2"], b, "commit", message="Draft")
    head = rs.log(who["rep2"], b)[0]
    assert head["vet"]["tag"] == -1 and head["vet"]["label"] == "Possible copying" and head["vet"]["overlap"] > 0.4
    assert head["vet"]["with"][0]["title"] == "another report in this newsroom"                             # a reporter never sees another reporter's draft title
    assert rs.view(who["rep2"], b)["branches"][0]["vet"]["tag"] == -1
    for stage in ("first", "second", "third", "conclusion"):
        rs.advance(who["rep2"], b, stage, f"{stage} done")
    rs.submit(who["rep2"], b)
    pack = ds.pack(ed, b)
    assert pack["originality"]["tag"] == -1 and any("Originality vetting" in x for x in pack["blockers"])
    ds.review_save(ed, b, {"card_verdicts": {"0": "verified"}, "sources_ok": True, "label": "Report", "theory_ok": True, "rating": 4, "legal": {k: "ok" for k in ("defamation", "privacy", "contempt", "minors", "disclosure")}})
    assert any("Originality vetting" in x for x in ds.pack(ed, b)["blockers"])
    ds.review_save(ed, b, {"card_verdicts": {"0": "verified"}, "sources_ok": True, "label": "Report", "theory_ok": True, "rating": 4, "legal": {k: "ok" for k in ("defamation", "privacy", "contempt", "copyright", "minors", "disclosure")}})
    assert not any("Originality" in x for x in ds.pack(ed, b)["blockers"])                                  # the editor has confirmed permission
    # crediting the other report moves the tag from copying to attribution
    d = good_doc(title="A very similar story from the coast"); d["sources"][0]["title"] = "Flood relief delays in the delta"; d["sources"].append({**reportdoc.blank_source(), "title": "A very similar story from the coast", "strength": 3})
    c = rs.create(who["rep2"], "Credited coastal story"); rs.save_work(who["rep2"], c, {**d, "title": "Credited coastal story"}); rs.git(who["rep2"], c, "commit", message="Draft with credit")
    assert rs.log(who["rep2"], c)[0]["vet"]["tag"] == 0 and all(w["credited"] for w in rs.log(who["rep2"], c)[0]["vet"]["with"])


# ---------- delay against history ----------
def test_delay_against_history_tag_and_estimate_in_the_review_pack():
    sa, ca, wa, svc, who, nr = setup()
    ds, ed = svc["decision"], who["ed"]
    t0 = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    nr._now = lambda: t0
    first = submitted(svc, who, "First flood story from the delta")
    review_all(ds, ed, first)
    nr._now = lambda: t0 + timedelta(minutes=60)
    q = nr.requests(ed)[0]
    nr.pull(ed, q["id"]); nr.push(ed, q["id"]); nr.publish(ed, q["id"])                                     # decided after 60 minutes: the history
    assert nr.typical(ed["uid"]) == 60
    nr._now = lambda: t0 + timedelta(minutes=120)
    second = submitted(svc, who, "Second flood story from the coast")
    for minutes, tag in ((20, 1), (60, 0), (80, -1)):
        nr._now = lambda m=minutes: t0 + timedelta(minutes=120 + m)
        t = ds.pack(ed, second)["timing"]
        assert t["tag"] == tag and t["typical"] == 60 and t["waited"] == minutes and t["estimate"]["fitted"] and t["estimate"]["service"] == 60 and "log2" in t["estimate"]["formula"]
    assert t["estimate"]["minutes"] == t["estimate"]["queue"] + round(t["estimate"]["decision"]) and nr.requests(ed)[0]["timing"]["tag"] == -1


# ---------- readers, impression, employees ----------
def test_readers_today_week_month_are_anonymous_daily_totals_and_the_pulse_follows_the_impression():
    sa, ca, wa, svc, who, nr = setup()
    pu, ed = svc["pulse"], who["ed"]
    day = datetime(2026, 12, 23, 13, 0, tzinfo=timezone.utc)
    for back, n in ((10, 3), (3, 2), (0, 5)):
        nr._now = lambda b=back: day - timedelta(days=b)
        assert pu.record_views({"flood-story": n, "Bad Slug!": 9}) == 1
    nr._now = lambda: day
    assert pu.readers() == {"today": 5, "week": 7, "month": 10}
    assert pu.pulse(ed)["score"] is None and pu.pulse(ed)["band"] == "No score yet"
    with pytest.raises(PermissionError):
        pu.pulse(who["rep"])
    rid = submitted(svc, who); review_all(svc["decision"], ed, rid)
    q = nr.requests(ed)[0]; nr.pull(ed, q["id"]); nr.push(ed, q["id"]); nr.publish(ed, q["id"])
    p = pu.pulse(ed)
    assert 0 < p["score"] <= 100 and p["band"] in ("Outstanding", "Strong", "Solid", "Mixed", "Needs work") and p["note"] and p["reports"] == 1 and p["readers"]["week"] == 7


def test_employee_catalogue_performance_contribution_payout_and_category_filter():
    sa, ca, wa, svc, who, nr = setup()
    rs, ds, pu, ed = svc["reports"], svc["decision"], svc["pulse"], who["ed"]
    rid = rs.create(who["rep"], "Flood relief delays in the delta")
    d = good_doc(); d["requests"]["payout"] = 25000
    finish(rs, who["rep"], rid, d); rs.submit(who["rep"], rid); review_all(ds, ed, rid)
    q = nr.requests(ed)[0]; nr.pull(ed, q["id"]); nr.push(ed, q["id"]); nr.publish(ed, q["id"])
    tab = pu.employees(ed)
    rep = next(r for r in tab["rows"] if r["name"] == "Rep Orter")
    assert rep["reports"] == 1 and rep["published"] == 1 and rep["score"] and rep["contribution"] == 100.0 and rep["payout"]["claimed"] == 25000 and rep["payout_total"] == 25000 and rep["band"]
    assert any(r["name"] == "Other Rep" and r["reports"] == 0 and r["score"] is None for r in tab["rows"]) and tab["rows"][0]["name"] == "Rep Orter"
    assert next(r for r in pu.employees(ed, "World")["rows"] if r["name"] == "Rep Orter")["reports"] == 0                    # the category filter
    assert [r["name"] for r in pu.employees(ed, sort="payout")["rows"]][0] == "Rep Orter"
    with pytest.raises(PolicyError):
        pu.employees(ed, "Nonsense")
    with pytest.raises(PermissionError):
        pu.employees(who["rep"])
    e = pu.employee(ed, who["rep"]["uid"])
    assert e["name"] == "Rep Orter" and e["reports"][0]["title"] == "Flood relief delays in the delta" and e["reports"][0]["share"] == 100.0 and e["reports"][0]["payout"] == 25000 and e["payout_total"] == 25000
    assert pu.employee(ed, who["rep"]["uid"], "World")["reports"] == []


# ---------- the case file ----------
def test_case_file_timeline_final_result_and_faces_for_a_case_number_or_a_token():
    sa, ca, wa, svc, who, nr = setup()
    rs, ds, cf, ed, rep = svc["reports"], svc["decision"], svc["casefile"], who["ed"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    finish(rs, rep, rid, good_doc(body=NAMES + " " + STORY)); rs.submit(rep, rid); review_all(ds, ed, rid)
    q = nr.requests(ed)[0]
    mid = cf.timeline(ed, rid)
    assert mid["final"]["outcome"] == "In progress" and {e["kind"] for e in mid["events"]} >= {"commit", "submit", "newsroom", "outreach"}
    nr.pull(ed, q["id"]); nr.push(ed, q["id"]); nr.publish(ed, q["id"])
    for any_id in (rid, q["id"]):
        t = cf.timeline(ed, any_id)
        assert t["case"] == rid and t["request"] == q["id"] and t["title"] == "Flood relief delays in the delta"
        assert t["final"]["outcome"] == "Published" and t["final"]["impression"] and t["final"]["serial"].endswith("-0001") and t["final"]["by"] == "Ed Itor"
        assert [e["at"] for e in t["events"]] == sorted(e["at"] for e in t["events"]) and t["events"][-1]["kind"] in ("decision", "newsroom")
        assert any(e["kind"] == "commit" and e["tag"] == 1 and e["title"].startswith("[First pass]") for e in t["events"])
    with pytest.raises(PolicyError):
        cf.timeline(ed, "not-an-id")
    with pytest.raises(PermissionError):
        cf.timeline(who["rep2"], rid)                                                                        # another reporter cannot read this case
    with pytest.raises(PermissionError):
        cf.timeline(rep, q["id"])                                                                            # a token needs the editors' newsroom access
    assert "outreach" not in {e["kind"] for e in cf.timeline(rep, rid)["events"]}                            # the reporter sees their own case without the editors' source checks
    f = cf.faces(ed, rid)
    assert f["source"] == "the version sent to the editors" and {"person", "place", "organisation", "date"} <= set(f["kinds"]) and f["rows"][0]["shannon"] >= f["rows"][-1]["shannon"]
    assert {r["kind"] for r in cf.faces(ed, q["id"], "place")["rows"]} == {"place"}


# ---------- through the web tier ----------
def test_pulse_readers_timing_case_file_faces_and_employees_in_the_browser():
    import json
    import re

    from test_reports import PASS, Browser
    sa, ca, wa, svc, who, nr = setup()
    rs, ds, ed = svc["reports"], svc["decision"], who["ed"]
    rep, edb = Browser(wa, "rep@example.org", PASS), Browser(wa, "ed@example.org", PASS)
    rid = rs.create(who["rep"], "Flood relief delays in the delta")
    d = good_doc(body=NAMES + " " + STORY); d["requests"]["payout"] = 25000
    finish(rs, who["rep"], rid, d); rs.submit(who["rep"], rid); review_all(ds, ed, rid)
    # the impression score sits top right on the editors' pages, with readers today, this week and this month
    dec = edb.get("/staff/decision")
    assert 'class="pulse' in dec and "readers today" in dec and "this week" in dec and "this month" in dec and "Impression score" in dec and "No score yet" in dec
    assert 'class="pulse' not in rep.get("/staff/reports")                                                      # reporters do not get the editors' pulse
    review = edb.get(f"/staff/decision/{rid}")
    assert 'class="timing"' in review and "Time to decision" in review and "Little 1961" in review and "Hick" in review and 'title="+1 faster' in review and "Originality vetting" in review and "Quick note to the reporter" in review
    news = edb.get("/staff/newsroom")
    assert "Waiting vs history" in news and "Quick reason" in news and "Waiting for a second source" in news
    q = nr.requests(ed)[0]
    edb.post(f"/staff/newsroom/{q['id']}/pull", {"tab": "requests"}, "/staff/newsroom")
    edb.post(f"/staff/newsroom/{q['id']}/hold", {"tab": "response", "preset": "Waiting for a legal check", "reason": ""}, "/staff/newsroom?tab=response")
    assert "On hold" in edb.flash() and nr.requests(ed, ("hold",))[0]["data"]["reason"] == "Waiting for a legal check"          # one tap, no typing
    edb.post(f"/staff/newsroom/{q['id']}/release", {"tab": "requests"}, "/staff/newsroom")
    nr.push(ed, q["id"]); nr.publish(ed, q["id"])
    dec = edb.get("/staff/decision")
    assert re.search(r'class="score">\d+<', dec) and "Published cases" in dec
    # readers: anonymous counts from the public article route
    reader = wa.test_client()
    slug = re.search(r'href="/a/([a-z0-9-]+)"', reader.get("/").get_data(as_text=True)).group(1)
    for _ in range(3):
        reader.get(f"/a/{slug}")
    assert reader.get("/a/not-a-real-story").status_code == 404
    assert wa.extensions["views"].flush() == 1
    assert svc["pulse"].readers()["today"] == 3
    assert "<b>3</b>readers today" in edb.get("/staff/decision")
    # the case file: historical log, final result, real faces
    for cid in (rid, q["id"]):
        page = edb.get(f"/staff/case/{cid}")
        assert "Historical log" in page and "Final result" in page and "Published" in page and "[First pass]" in page and 'class="timeline"' in page and 'class="vet p1"' in page and "Arrived as a request" in page
    faces = edb.get(f"/staff/case/{rid}/faces")
    assert "Real faces" in faces and "Abdul Karim" in faces and 'class="face k-person"' in faces and "Shannon score" in faces and "no photos and no face recognition" in faces and "Khulna" in faces
    only = edb.get(f"/staff/case/{rid}/faces?kind=place")
    assert "Khulna" in only and "Abdul Karim" not in only.split("<tbody>")[1]
    edb.get("/staff/case")
    edb.get("/staff/case?id=zzz", ok=302)
    assert "Enter a case number" in edb.flash()
    rep.get(f"/staff/case/{rid}")
    rep.get(f"/staff/case/{q['id']}", ok=403)
    # employees: performance, contribution, payout, catalogue, filters
    emp = edb.get("/staff/employees")
    assert "Reporter catalogue" in emp and "Rep Orter" in emp and "View reports" in emp and "250.00 claimed" in emp and 'class="pulse' in emp and "Performance" in emp and "Contribution" in emp
    assert "Rep Orter" in edb.get("/staff/employees?sort=payout&category=Hitchcock%20and%20Frankenstein%27s%20Globe")
    one = edb.get(f"/staff/employees/{who['rep']['uid']}")
    assert "Reports by Rep Orter" in one and "Flood relief delays in the delta" in one and "250.00" in one and "real faces" in one and "100.0%" in one
    assert "No reports in this view" in edb.get(f"/staff/employees/{who['rep']['uid']}?category=World")
    rep.get("/staff/employees", ok=403)
    sidebar = edb.get("/staff/newsroom")
    assert 'href="/staff/employees"' in sidebar and 'href="/staff/case"' in sidebar
    # the book: chapters in one sheet table, the evidence box, presets, colour per chapter
    base = f"/staff/reports/{rid}"
    first = rep.get(base + "/first")
    assert 'data-ch="first"' in first and 'class="book"' in first and 'class="sheet"' in first and "The evidence box: your sources" in first and first.count('<table class="sheet">') == 1 and "Chapter 1" in first
    second = rep.get(base + "/second")
    assert 'data-ch="second"' in second and "The evidence box: your first pass" in second and "Sources used" in second and second.count('<table class="sheet">') == 1
    assert 'data-ch="conclusion"' in rep.get(base + "/conclusion") and "Chapter 5" in rep.get(base + "/submission")
    for html in (first, second, dec, emp, faces):
        assert "<script" not in html and "style=" not in html                                                  # the strict content-security policy still holds


def test_a_preset_commit_line_moves_the_page_without_typing():
    import re

    from test_reports import PASS, Browser, first_form
    sa, ca, wa, svc, who, nr = setup()
    b = Browser(wa, "rep@example.org", PASS)
    r = b.post("/staff/reports/new", {"title": "Flood relief delays in the delta"}, "/staff/reports")
    rid = re.search(r"(r-[0-9a-f]{10})", r.headers["Location"]).group(1)
    done = b.post(f"/staff/reports/{rid}/first", first_form(action="advance", message="", preset="Two independent sources agree"), f"/staff/reports/{rid}/first")
    assert done.headers["Location"].endswith("/second") and "[First pass] Two independent sources agree" in [c["message"] for c in svc["reports"].log(who["rep"], rid)]


# ---------- the scripts' look and feel ----------
def test_terminal_tables_align_stay_plain_in_pipes_and_cli_shows_the_new_views(monkeypatch, capsys):
    import importlib.util
    import sys
    from pathlib import Path

    from test_services import S, transport

    from dfot_common.signing import ServiceSigner
    from dfot_common.transport import SignedClient
    scripts = Path(__file__).resolve().parent.parent / "scripts"
    sys.path.insert(0, str(scripts))
    term = importlib.import_module("_term")
    out = term.table(["Name", "N"], [["alpha", 1], ["beta-long-name", 22]], "Demo", right=(1,))
    lines = out.splitlines()
    assert "\x1b[" not in out and len({len(l) for l in lines[1:]}) == 1 and lines[0] == "Demo" and "┌" in out and " 22 │" in out        # aligned, plain when piped
    assert term.chip(1).strip() == "+1" and term.chip(0).strip() == "0" and term.chip(-1).strip() == "-1" and term.bar(50, 100, 10) == "█████░░░░░"
    monkeypatch.setenv("NO_COLOR", "1")
    assert term.paint("x", "ok") == "x"
    spec = importlib.util.spec_from_file_location("report_cli", scripts / "report_cli.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    sa, ca, wa, svc, who, nr = setup()
    rs, ds, ed = svc["reports"], svc["decision"], who["ed"]
    rid = rs.create(who["rep"], "Flood relief delays in the delta")
    finish(rs, who["rep"], rid, good_doc(body=NAMES + " " + STORY)); rs.submit(who["rep"], rid); review_all(ds, ed, rid)
    q = nr.requests(ed)[0]; nr.pull(ed, q["id"]); nr.push(ed, q["id"]); nr.publish(ed, q["id"])
    client = SignedClient("http://core", ServiceSigner(S), transport=transport(ca))
    monkeypatch.setenv("STAFF_EMAIL", "ed@example.org"); monkeypatch.setenv("STAFF_PASSWORD", "a-long-enough-passphrase")
    run = lambda *a: cli.main(list(a), client)  # noqa: E731
    capsys.readouterr()
    assert run("pulse") == 0 and "Impression score" in capsys.readouterr().out
    assert run("employees") == 0 and "Rep Orter" in capsys.readouterr().out
    assert run("case", rid) == 0
    o = capsys.readouterr().out
    assert "Historical log" in o and "Final result: Published" in o and "[First pass]" in o
    assert run("faces", q["id"], "--kind", "person") == 0 and "Abdul Karim" in capsys.readouterr().out
    assert run("log", rid) == 0 and "Orig" in capsys.readouterr().out
