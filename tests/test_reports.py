"""Reporter tab and Decision tab: git-style history, governance rules, validity checks, risk, and the whole report-to-article flow."""
from __future__ import annotations

import copy
import re

import pytest
from test_services import STORY, sign_in, stack

from dfot_common import markup
from dfot_core.domain import gitlike, logic, reportdoc
from dfot_core.domain.policy import PolicyError
from dfot_core.domain.risk import RiskScorer

SECTIONS = ("National", "World", "Business", "Sports", "Tech", "Culture", "Opinion")
PASS = "a-long-enough-passphrase"


def people():
    sa, ca, wa = stack()
    core = ca.extensions["core"]
    auth = core["auth"]
    for email, name, role in (("rep@example.org", "Rep Orter", "reporter"), ("rep2@example.org", "Other Rep", "reporter"), ("ed@example.org", "Ed Itor", "editor")):
        auth.create_user(email, name, PASS, role)
    who = {k: auth.verify_token(auth.login(f"{k}@example.org", PASS)[0]) for k in ("rep", "rep2", "ed")}
    who["admin"] = auth.verify_token(sign_in(ca))
    return sa, ca, wa, ca.extensions["reports"], who


def good_doc(**over):
    d = reportdoc.blank("Flood relief delays in the delta")
    d["key_text"] = "Relief reached the delta late, according to officials and families in three villages."
    d["body"] = STORY
    d["cards"] = [{**reportdoc.blank_card(), "title": "Ministry statement", "category": "Official statement", "url": "https://example.org/statement",
                   "evidence": "The ministry said boats were sent on Tuesday.", "textbooks": ["Disaster Management, ch. 4"], "findings": ["Boats arrived Wednesday"]}]
    d["defence"]["summary"] = "Two independent sources and one official record agree."
    d["defence"]["media_theory"] = ["Agenda-setting"]
    d["conclusion"]["propositions"] = ["Relief was late.", "Late relief raised the risk."]
    d["conclusion"]["formal_premises"] = ["Late -> Risk", "Late"]
    d["conclusion"]["formal_conclusion"] = "Risk"
    d.update(over)
    return d


def commit_good(rs, rep, rid, doc=None):
    rs.save_work(rep, rid, doc or good_doc())
    rs.git(rep, rid, "commit", message="First full draft")


def review_all(ds, ed, rid, ok=True):
    pack = ds.pack(ed, rid)
    ds.outreach_add(ed, rid, "email", "Ministry press office", "press@example.org", "Confirm boats were sent on Tuesday")
    oid = ds.pack(ed, rid)["outreach"][0]["id"]
    ds.outreach_update(ed, rid, oid, "confirmed", "confirmed by phone")
    ds.review_save(ed, rid, {"card_verdicts": {"0": "verified"}, "sources_ok": True, "legal": {k: "ok" for k, _ in __import__("dfot_core.decision_service", fromlist=["x"]).LEGAL_ITEMS},
                             "label": "Report", "theory_ok": True, "rating": 4, "notes": "Good work"})
    return pack


# ---------------- pure pieces ----------------
def test_propositional_validity_truth_tables():
    assert logic.check(["A -> B", "A"], "B")["status"] == "valid"                       # modus ponens
    bad = logic.check(["A -> B", "B"], "A")                                             # affirming the consequent
    assert bad["status"] == "invalid" and bad["counter"] == {"A": False, "B": True}
    assert logic.check(["not (A and B)", "A"], "not B")["status"] == "valid"
    assert logic.check(["A", "not A"], "C")["consistent"] is False                      # contradictory premises are flagged
    assert logic.check(["A &"], "B")["status"] == "error" and logic.check([], "")["status"] == "empty"
    assert logic.check([f"v{i}" for i in range(12)], "v0")["status"] == "error"


def test_markup_is_escaped_and_links_are_http_only():
    html = markup.render_html("# Title\n**bold** <script>alert(1)</script> [ok](https://a.org?x=1&y=2) [bad](javascript:alert(1))\n- a\n- b")
    assert "<script" not in html and "&lt;script&gt;" in html and "<strong>bold</strong>" in html and 'href="javascript' not in html and html.count("<a ") == 1 and "<ul><li>a</li>" in html
    assert markup.to_plain("# T\n**x** [l](https://a.org)\n- i") == "T\n\nx l (https://a.org)\n\n\u2013 i"


def test_document_validation_refuses_instead_of_cutting():
    with pytest.raises(PolicyError):
        reportdoc.clean({"title": "x" * 200}, SECTIONS)
    with pytest.raises(PolicyError):
        reportdoc.clean({"title": "ok title", "cards": [{"url": "javascript:alert(1)"}]}, SECTIONS)
    with pytest.raises(PolicyError):
        reportdoc.clean({"title": "ok title", "key_image": "deadbeef"}, SECTIONS, media_ids=set())
    with pytest.raises(PolicyError):
        reportdoc.clean({"title": "ok title", "requests": {"poll_question": "Q?", "poll_options": ["one"]}}, SECTIONS)
    d = reportdoc.clean({"title": "ok title", "evil": "dropped", "conclusion": {"propositions": "a\n\nb"}}, SECTIONS)
    assert "evil" not in d and d["conclusion"]["propositions"] == ["a", "b"]


def test_risk_score_separates_calm_from_stressed_wording_and_shows_its_parts():
    s, d = RiskScorer(), good_doc()
    calm = s.score(d, "The council approved the budget on Monday after a short debate. " * 6, {"card_verdicts": {"0": "verified"}, "legal": {}})
    hot = s.score(d, "SHOCKING scandal! The corrupt minister ALWAYS lies and the devastating cover-up never ends. Alleged fraud, panic and a bloodbath! " * 5,
                  {"card_verdicts": {}, "legal": {}})
    assert hot["score"] > calm["score"] + 15 and hot["band"] in ("Moderate", "High") and {p["key"] for p in calm["parts"]} == {"stress", "sentiment", "evidence", "legal"}
    assert abs(sum(p["weight"] for p in calm["parts"]) - 1) < 1e-9


def test_merge3_takes_one_sided_changes_and_flags_real_conflicts():
    base, ours, theirs = {"a": 1, "b": 1, "c": 1}, {"a": 2, "b": 1, "c": 5}, {"a": 1, "b": 3, "c": 6}
    merged, conflicts = gitlike.merge3(base, ours, theirs)
    assert merged["a"] == 2 and merged["b"] == 3 and list(conflicts) == ["c"] and conflicts["c"] == {"ours": 5, "theirs": 6}


# ---------------- git-style history ----------------
def test_commit_branch_checkout_diff_log_tag_and_push_rules():
    sa, ca, wa, svc, who = people()
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "commit", message="")                                         # message required
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "branch", name="idea")                                        # needs a first commit
    commit_good(rs, rep, rid)
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "commit", message="again")                                    # nothing to commit
    rs.git(rep, rid, "branch", name="draft-2", switch=True)
    d = good_doc(); d["body"] = STORY + "\n\nA third paragraph with a new fact about shelters and boats in the district."
    rs.save_work(rep, rid, d)
    assert rs.view(rep, rid)["dirty"] and [c["field"] for c in rs.diff(rep, rid, "head", "work")] == ["body"]
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "checkout", name="main")                                      # uncommitted changes protect the work
    rs.git(rep, rid, "commit", message="Add shelters paragraph")
    rs.git(rep, rid, "checkout", name="main")
    assert "third paragraph" not in rs.view(rep, rid)["work"]["body"]
    assert "Fast-forwarded" in rs.git(rep, rid, "merge", source="draft-2") and "third paragraph" in rs.view(rep, rid)["work"]["body"]
    assert "Already up to date" in rs.git(rep, rid, "merge", source="draft-2")
    rs.git(rep, rid, "tag", name="v1")
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "tag", name="v1")                                             # tags are permanent
    assert "Pushed" in rs.git(rep, rid, "push") and "up to date" in rs.git(rep, rid, "push")
    log = rs.log(rep, rid)
    assert [c["message"] for c in log] == ["Add shelters paragraph", "First full draft"] and "tag: v1" in log[0]["refs"] and "origin/main" in log[0]["refs"]
    first = log[-1]["hash"]
    rs.git(rep, rid, "revert", to=first)
    assert "third paragraph" not in rs.view(rep, rid)["work"]["body"] and rs.view(rep, rid)["commits"] == 3     # history is kept, never rewritten
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "branch_delete", name="main")
    assert rs.verify(rid)["ok"]


def test_merge_conflicts_are_resolved_per_field_and_make_a_two_parent_commit():
    sa, ca, wa, svc, who = people()
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    commit_good(rs, rep, rid)
    rs.git(rep, rid, "branch", name="alt", switch=True)
    d = good_doc(key_text="Alt version of the key text, written on the alt branch for review."); rs.save_work(rep, rid, d); rs.git(rep, rid, "commit", message="alt key text")
    rs.git(rep, rid, "checkout", name="main")
    d = good_doc(key_text="Main version of the key text, which the editor liked better than alt."); d["sponsor"] = ""; rs.save_work(rep, rid, d); rs.git(rep, rid, "commit", message="main key text")
    assert "1 conflicting" in rs.git(rep, rid, "merge", source="alt")
    v = rs.view(rep, rid)
    assert list(v["merging"]["conflicts"]) == ["key_text"] and v["dirty"]
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "commit", message="too early")
    rs.git(rep, rid, "resolve", field="key_text", side="theirs")
    rs.git(rep, rid, "commit", message="Merge alt")
    log = rs.log(rep, rid)
    assert log[0]["merge"] and log[0]["parent2"] and "Alt version" in rs.view(rep, rid)["work"]["key_text"]


def test_only_the_owner_edits_and_editors_see_only_submitted_reports():
    sa, ca, wa, svc, who = people()
    rs = svc["reports"]
    rid = rs.create(who["rep"], "Flood relief delays in the delta")
    for other in (who["rep2"], who["ed"], who["admin"]):
        with pytest.raises(PermissionError):
            rs.view(other, rid)                                                        # drafts are private
        with pytest.raises(PermissionError):
            rs.git(other, rid, "commit", message="hijack")
    with pytest.raises(PermissionError):
        rs.create({"role": "reader", "uid": 99, "name": "r"}, "A reader title")
    with pytest.raises(PolicyError):
        rs.load(who["rep"], "../../etc/passwd")                                        # ids are validated before they reach a URL


def test_media_is_sniffed_by_content_and_limited():
    sa, ca, wa, svc, who = people()
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    assert rs.view(rep, rid) and rs.save_work(rep, rid, good_doc()) is not None
    mid = rs.add_media(rep, rid, "key_image", "photo.exe", png)                        # the name is ignored; the bytes decide
    assert rs.view(rep, rid)["work"]["key_image"] == mid and rs.media(rep, rid, mid)["mime"] == "image/png"
    with pytest.raises(PolicyError):
        rs.add_media(rep, rid, "key_image", "x.png", b"MZ not an image at all")
    with pytest.raises(PolicyError):
        rs.add_media(rep, rid, "key_wave", "x.png", png)                               # a picture is not a wave
    wav = b"RIFF\x00\x00\x00\x00WAVEfmt " + b"0" * 50
    assert rs.add_media(rep, rid, "key_wave", "clip.wav", wav) and rs.add_media(rep, rid, "support", "c.mp4", b"\x00\x00\x00\x18ftypmp42" + b"0" * 40)
    with pytest.raises(PolicyError):
        rs.add_media(rep, rid, "support", "big.mp3", b"ID3" + b"0" * 800_000)


# ---------------- submit, decide, publish, archive ----------------
def test_submit_requires_a_clean_complete_report_and_freezes_it():
    sa, ca, wa, svc, who = people()
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    with pytest.raises(PolicyError):
        rs.submit(rep, rid)                                                            # no commit yet
    rs.save_work(rep, rid, reportdoc.blank("Flood relief delays in the delta")); rs.git(rep, rid, "commit", message="Skeleton")
    with pytest.raises(PolicyError, match="Not ready"):
        rs.submit(rep, rid)
    rs.save_work(rep, rid, good_doc())
    with pytest.raises(PolicyError):
        rs.submit(rep, rid)                                                            # uncommitted changes
    rs.git(rep, rid, "commit", message="Complete draft")
    rs.submit(rep, rid)
    v = rs.view(rep, rid)
    assert v["state"] == "submitted" and v["remotes"]["main"] == v["head"]             # submit pushes first
    with pytest.raises(PolicyError):
        rs.save_work(rep, rid, good_doc(title="Sneaky edit after submit"))
    with pytest.raises(PolicyError):
        rs.git(rep, rid, "commit", message="x")


def test_decision_flow_gates_publishing_and_archives_with_an_impression_score():
    sa, ca, wa, svc, who = people()
    rs, ds, rep, ed = svc["reports"], svc["decision"], who["rep"], who["ed"]
    news = ca.extensions["core"]["news"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    d = good_doc(sponsor="Delta Relief Fund", sponsored_amount=500000)
    d["requests"].update(payout=25000, poll_question="Was the relief fast enough?", poll_options=["Yes", "No"], focus_group=["Village elder Rahim"])
    commit_good(rs, rep, rid, d)
    rs.submit(rep, rid)
    with pytest.raises(PermissionError):
        ds.queue(rep)                                                                  # reporters have no Decision tab
    assert [q["id"] for q in ds.queue(ed)] == [rid]
    with pytest.raises(PolicyError, match="Cannot publish"):
        ds.decide(ed, rid, "publish")                                                  # nothing reviewed yet
    pack = ds.pack(ed, rid)
    assert pack["integrity"]["ok"] and pack["logic"]["status"] == "valid" and pack["blockers"] and pack["auto"]["claims"] is not None
    assert ds.focus_group_to_letters(ed, rid) == 1
    review_all(ds, ed, rid)
    assert ds.pack(ed, rid)["desk"]["label"] == "Sponsored report"       # sponsorship is always labelled, whatever label the editor picked
    res = ds.decide(ed, rid, "publish")
    assert res["state"] == "reviewed" and 0 < res["impression"] <= 100
    art = news.article(res["slug"])
    assert art["author"] == "Rep Orter" and art["paragraphs"][0] == "Label: Sponsored report." and "Delta Relief Fund" in art["paragraphs"][1]
    assert any("Conclusions" == p for p in art["paragraphs"])
    r = rs.view(rep, rid)
    assert r["state"] == "reviewed" and r["impression"] == res["impression"] and rs.record(rep)["average"] == res["impression"]
    assert [x["id"] for x in rs.list(rep, "archive")] == [rid] and ds.queue(ed) == []
    # the poll and the payout claim arrived with the article
    status, poll = ca.extensions["core"]["store"]._c.json("GET", f"/v1/extras/{res['slug']}", None, None)
    assert poll["poll"]["question"].startswith("Was the relief") and poll["owner"] == rep["uid"]
    status, claims = ca.extensions["core"]["store"]._c.json("GET", "/v1/meta/payout", None, None)
    assert claims[res["slug"]]["status"] == "claimed" and claims[res["slug"]]["amount"] == 25000 and claims[res["slug"]]["uid"] == rep["uid"]
    # starting from a reviewed report copies it into a fresh repository
    again = rs.create(rep, "Follow-up: flood relief a month later", fork=rid)
    assert rs.view(rep, again)["work"]["body"] == STORY and rs.view(rep, again)["forked_from"]["report"] == rid


def test_editor_cannot_decide_own_report_and_risk_needs_an_admin_override():
    sa, ca, wa, svc, who = people()
    rs, ds, ed, admin = svc["reports"], svc["decision"], who["ed"], who["admin"]
    rid = rs.create(ed, "Editor's own investigation of relief")
    commit_good(rs, ed, rid); rs.submit(ed, rid)
    with pytest.raises(PermissionError):
        ds.decide(ed, rid, "publish")                                                  # no self-approval
    rid2 = rs.create(who["rep"], "Flood relief delays in the delta")
    hot = good_doc(body=("SHOCKING scandal! The corrupt minister ALWAYS lies and the devastating cover-up never ends. Alleged fraud and panic! " * 12))
    commit_good(rs, who["rep"], rid2, hot); rs.submit(who["rep"], rid2)
    review_all(ds, ed, rid2)
    pack = ds.pack(ed, rid2)
    assert pack["risk"]["score"] > pack["risk_max"] and any("Risk score" in b for b in pack["blockers"])
    with pytest.raises(PolicyError, match="Risk score"):
        ds.decide(ed, rid2, "publish", override_reason="I would like to publish it anyway please")     # an editor cannot override
    with pytest.raises(PolicyError, match="Risk score"):
        ds.decide(admin, rid2, "publish", override_reason="too short")
    assert ds.decide(admin, rid2, "publish", override_reason="Legal reviewed the wording; the quotes are verbatim and on record.")["state"] == "reviewed"
    assert any(e["action"] == "decision.publish.override" for e in ca.extensions["core"]["news"].audit_log(admin))


def test_changes_requested_returns_the_report_and_reject_caps_the_impression():
    sa, ca, wa, svc, who = people()
    rs, ds, rep, ed = svc["reports"], svc["decision"], who["rep"], who["ed"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    commit_good(rs, rep, rid); rs.submit(rep, rid)
    with pytest.raises(PolicyError):
        ds.decide(ed, rid, "changes", notes="short")
    ds.decide(ed, rid, "changes", notes="Please add a second named source for card one.")
    v = rs.view(rep, rid)
    assert v["state"] == "changes" and "second named source" in v["desk_notes"]
    d = good_doc(); d["cards"][0]["findings"].append("Second source confirms"); rs.save_work(rep, rid, d)
    rs.git(rep, rid, "commit", message="Add second source"); rs.submit(rep, rid)
    assert ds.pack(ed, rid)["submission"]["n"] == 2
    ds.review_save(ed, rid, {"rating": 2})
    res = ds.decide(ed, rid, "reject", notes="Sources could not be verified after outreach.")
    assert res["state"] == "rejected" and res["impression"] <= 40


def test_outreach_validates_contacts_and_builds_messages():
    sa, ca, wa, svc, who = people()
    rs, ds, rep, ed = svc["reports"], svc["decision"], who["rep"], who["ed"]
    rid = rs.create(rep, "Flood relief delays in the delta"); commit_good(rs, rep, rid); rs.submit(rep, rid)
    for ch, contact in (("email", "not-an-email"), ("text", "call me maybe"), ("fax", "x")):
        with pytest.raises(PolicyError):
            ds.outreach_add(ed, rid, ch, "Name", contact, "Check the boat claim")
    ds.outreach_add(ed, rid, "text", "Village head", "+880 1700-000000", "Check the boat claim")
    ds.outreach_add(ed, rid, "letter", "Guest", "", "Invitation to discuss the report")
    out = ds.pack(ed, rid)["outreach"]
    assert out[0]["draft"].startswith("Daily Flaws of Tomorrow") and out[1]["contact"] == "to be arranged" and "Flood relief delays" in out[1]["draft"]


# ---------------- through the web tier, as a browser would ----------------
class Browser:
    HTTPS = {"base_url": "https://news.example"}

    def __init__(self, wa, email, password):
        self.c = wa.test_client()
        tok = self.csrf(self.get("/staff/login"))
        r = self.c.post("/staff/login", data={"email": email, "password": password, "csrf": tok}, **self.HTTPS)
        assert r.status_code == 302, r.data

    def get(self, path, ok=200):
        r = self.c.get(path, **self.HTTPS)
        assert r.status_code == ok, (path, r.status_code, r.get_data(as_text=True)[:300])
        self.last = r
        return r.get_data(as_text=True)

    def flash(self):
        """The one-shot message set by the last response."""
        for header in self.last.headers.getlist("Set-Cookie"):
            m = re.match(r"dfot_flash=([^;]+)", header)
            if m:
                return __import__("base64").urlsafe_b64decode(m.group(1).encode()).decode()

    @staticmethod
    def csrf(html):
        return re.search(r'name="csrf" value="([^"]+)"', html).group(1)

    def post(self, path, data, page, ok=(302,), files=None):
        data = {**data, "csrf": self.csrf(self.get(page))}
        if files:
            data.update(files)
        r = self.c.post(path, data=data, content_type="multipart/form-data" if files else None, **self.HTTPS)
        assert r.status_code in ok, (path, r.status_code, r.get_data(as_text=True)[:400])
        self.last = r
        return r


def form_for_work(**over):
    f = {"title": "Flood relief delays in the delta", "section": "National", "sponsor": "", "sponsored_amount": "", "key_text": good_doc()["key_text"], "body": STORY,
         "cards": "1", "c0_title": "Ministry statement", "c0_category": "Official statement", "c0_url": "https://example.org/statement",
         "c0_evidence": "The ministry said boats were sent on Tuesday.", "c0_textbooks": "Disaster Management, ch. 4", "c0_findings": "Boats arrived Wednesday",
         "d_summary": "Two independent sources agree.", "media_theory": "Agenda-setting", "propositions": "Relief was late.\nLate relief raised the risk.",
         "formal_premises": "Late -> Risk\nLate", "formal_conclusion": "Risk", "form": "Full report", "payout": "250", "action": "save"}
    f.update(over)
    return f


def test_whole_workflow_in_the_browser_reporter_tab_to_published_article():
    sa, ca, wa, svc, who = people()
    rep, ed = Browser(wa, "rep@example.org", PASS), Browser(wa, "ed@example.org", PASS)
    home = rep.get("/staff/reports")
    assert "Initiate report" in home and 'href="/staff/reports"' in home and 'href="/staff/decision"' in home          # both tabs are in the menu
    r = rep.post("/staff/reports/new", {"title": "Flood relief delays in the delta"}, "/staff/reports")
    rid = re.search(r"/staff/reports/(r-[0-9a-f]{10})", r.headers["Location"]).group(1)
    page = rep.get(f"/staff/reports/{rid}")
    assert "Formatting guide" in page and "Chartered accountability" in page and "Defending the report" in page and "Submit to Decision" in page
    assert "<script" not in page and "style=" not in page                                                                # the strict CSP still holds
    # a bad link is refused and the typed text is kept
    bad = rep.post(f"/staff/reports/{rid}", form_for_work(c0_url="javascript:alert(1)", body="Keep this text please"), f"/staff/reports/{rid}", ok=(400,))
    assert b"must start with http" in bad.data and b"Keep this text please" in bad.data
    rep.post(f"/staff/reports/{rid}", form_for_work(action="addcard"), f"/staff/reports/{rid}")
    assert "Card 2" in rep.get(f"/staff/reports/{rid}")
    rep.post(f"/staff/reports/{rid}", form_for_work(cards="2", action="delcard-1"), f"/staff/reports/{rid}")
    assert "Card 2" not in rep.get(f"/staff/reports/{rid}")
    # commit with a key image uploaded in the same form
    png = __import__("io").BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
    rep.post(f"/staff/reports/{rid}", form_for_work(action="commit", message="First full draft"), f"/staff/reports/{rid}", files={"key_image_file": (png, "pic.png")})
    page = rep.get(f"/staff/reports/{rid}")
    assert "Committed" in page and "working copy clean" in page and f"/staff/reports/{rid}/media/" in page
    media = re.search(r'src="(/staff/reports/[^"]+/media/[0-9a-f]+)"', page).group(1)
    got = rep.c.get(media, **Browser.HTTPS)
    assert got.status_code == 200 and got.mimetype == "image/png" and "media-src 'self'" in got.headers["Content-Security-Policy"]
    assert rep.c.get(media.replace(rid, "r-0000000000"), **Browser.HTTPS).status_code in (400, 404)
    # git commands from the history page
    hist = f"/staff/reports/{rid}/history"
    rep.post(f"/staff/reports/{rid}/git", {"op": "branch", "name": "alt-lead", "switch": "1", "next": "history"}, hist)
    assert "Switched to alt-lead" in rep.get(hist)
    rep.post(f"/staff/reports/{rid}", form_for_work(action="commit", message="Rewrite the lead", key_text="A new lead written on the alt branch to test merging properly."), f"/staff/reports/{rid}")
    rep.post(f"/staff/reports/{rid}/git", {"op": "checkout", "name": "main", "next": "history"}, hist)
    rep.post(f"/staff/reports/{rid}/git", {"op": "merge", "source": "alt-lead", "next": "history"}, hist)
    page = rep.get(hist)
    assert "Fast-forwarded" in page and "Rewrite the lead" in page and "diff to working copy" in page
    rep.post(f"/staff/reports/{rid}/git", {"op": "tag", "name": "ready", "next": "history"}, hist)
    rep.post(f"/staff/reports/{rid}/git", {"op": "push", "next": "history"}, hist)
    assert "tag: ready" in rep.get(hist) and "origin/main" in rep.get(hist)
    assert "No differences" in rep.get(hist + "?a=ready&b=work")
    # force-pushing or switching with unsaved work is refused with a plain message
    rep.post(f"/staff/reports/{rid}", form_for_work(key_text="Unsaved experiment that is not committed at all yet."), f"/staff/reports/{rid}")
    rep.post(f"/staff/reports/{rid}/git", {"op": "checkout", "name": "alt-lead", "next": "history"}, hist)
    assert "uncommitted changes" in rep.get(hist)
    rep.post(f"/staff/reports/{rid}/git", {"op": "discard", "next": "history"}, hist)
    # investigate from a real prompt, then add a card from the result
    prompt = 'Minister Abdul Karim said that 4,000 families were moved to shelters and "no one went hungry", while critics alleged a fraud in relief funds.'
    inv = rep.post(f"/staff/reports/{rid}/investigate", {"prompt": prompt, "url": ""}, f"/staff/reports/{rid}/investigate", ok=(200,)).get_data(as_text=True)
    assert "Claims to check" in inv and "Defamation" in inv and "Add as an evidence card" in inv
    rep.post(f"/staff/reports/{rid}/investigate", {"prompt": "short", "url": ""}, f"/staff/reports/{rid}/investigate", ok=(200,))
    card = {k: re.search(rf'name="{k}" value="([^"]*)"', inv).group(1) for k in ("title", "category", "evidence")}
    rep.post(f"/staff/reports/{rid}/card", {**card, "url": ""}, f"/staff/reports/{rid}/investigate")
    assert "Card 2" in rep.get(f"/staff/reports/{rid}")
    rep.post(f"/staff/reports/{rid}", form_for_work(cards="2", c1_title=card["title"], c1_category=card["category"], c1_evidence=card["evidence"], action="discard-not-a-thing"), f"/staff/reports/{rid}")
    rep.post(f"/staff/reports/{rid}/git", {"op": "discard", "next": "history"}, hist)
    # preview renders formatted text safely
    rep.post(f"/staff/reports/{rid}", form_for_work(body="# Heading\n**bold** <script>alert(1)</script>\n- point", action="preview"), f"/staff/reports/{rid}")
    prev = rep.get(f"/staff/reports/{rid}/preview")
    assert "<h3>Heading</h3>" in prev and "<strong>bold</strong>" in prev and "<script>alert" not in prev and "Risk preview" in prev
    # editors cannot reach into a reporter's draft, and reporters have no Decision tab
    ed.get(f"/staff/reports/{rid}", ok=403)
    rep.get("/staff/decision", ok=403)
    # commit the final version and submit
    rep.post(f"/staff/reports/{rid}", form_for_work(action="commit", message="Final wording"), f"/staff/reports/{rid}")
    sub = rep.post(f"/staff/reports/{rid}", form_for_work(action="submit"), f"/staff/reports/{rid}")
    assert sub.headers["Location"].endswith("tab=decision")
    assert "frozen" not in rep.get("/staff/reports?tab=decision") and "Flood relief delays" in rep.get("/staff/reports?tab=decision")
    # editor: Decision tab
    assert "Flood relief delays" in ed.get("/staff/decision")
    review = ed.get(f"/staff/decision/{rid}")
    assert "Not ready to publish" in review and "Risk score" in review and "history verified" in review and "Source validity requests" in review
    ed.post(f"/staff/decision/{rid}", {"action": "publish"}, f"/staff/decision/{rid}")
    assert "Cannot publish yet" in ed.get("/staff/decision/" + rid)                                                    # gates hold
    legal = {f"lg-{k}": "ok" for k in ("defamation", "privacy", "contempt", "copyright", "minors", "disclosure")}
    ed.post(f"/staff/decision/{rid}", {"action": "save", "v-0": "verified", "sources_ok": "1", "label": "Report", "theory_ok": "1", "rating": "4",
                                      "o_channel": "email", "o_name": "Ministry press office", "o_contact": "press@example.org", "o_purpose": "Confirm boats were sent on Tuesday", **legal}, f"/staff/decision/{rid}")
    page = ed.get(f"/staff/decision/{rid}")
    assert "mailto:press@example.org" in page and "All checks passed" in page
    done = ed.post(f"/staff/decision/{rid}", {"action": "publish", "v-0": "verified", "sources_ok": "1", "label": "Report", "theory_ok": "1", "rating": "4", **{k: v for oid in [re.search(r'name="oid" value="([0-9a-f]+)"', page).group(1)] for k, v in (("oid", oid), (f"st-{oid}", "confirmed"), (f"nt-{oid}", "confirmed by phone"))}, **legal}, f"/staff/decision/{rid}")
    assert done.headers["Location"].endswith("/staff/decision"), ed.flash()
    # the article is public, the report is archived with an impression score, and the payout claim waits for approval
    reader = wa.test_client()
    front = reader.get("/").get_data(as_text=True)
    slug = re.search(r'href="/a/([a-z0-9-]+)"', front).group(1)
    art = reader.get(f"/a/{slug}").get_data(as_text=True)
    assert "Flood relief delays" in art and "Label: Report." in art
    arch = rep.get("/staff/reports?tab=archive")
    assert "Flood relief delays" in arch and "<meter" in arch and "average impression score" in arch
    assert "claimed" in rep.get("/staff/payouts")
    prev = rep.get(f"/staff/reports/{rid}/preview")
    assert "Impression score" in prev and "read the published article" in prev
    # CSRF protects every new route
    for path in (f"/staff/reports/{rid}", f"/staff/reports/{rid}/git", "/staff/reports/new", f"/staff/decision/{rid}", f"/staff/reports/{rid}/card"):
        assert rep.c.post(path, data={"op": "push"}, **Browser.HTTPS).status_code == 400


def test_report_data_is_encrypted_at_rest():
    sa, ca, wa, svc, who = people()
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, "A very distinctive confidential title zebra")
    d = good_doc(title="A very distinctive confidential title zebra", body="Secret body text about the okapi source that must never be readable on disk. " * 3)
    commit_good(rs, rep, rid, d)
    rs.add_media(rep, rid, "key_image", "p.png", b"\x89PNG\r\n\x1a\n" + b"UNIQUEPIXELDATA" * 5)
    db = sa.extensions["store"]["db"]
    db.optimise()
    raw = b"".join(open(p, "rb").read() for p in (db._path, db._path + "-wal") if __import__("os").path.exists(p))
    for secret in (b"confidential title zebra", b"okapi source", b"UNIQUEPIXELDATA", b"First full draft"):
        assert secret not in raw


# ---------------- the command-line script ----------------
def test_cli_runs_the_same_rules_from_a_terminal(tmp_path, monkeypatch, capsys):
    import importlib.util
    import json
    from pathlib import Path

    from test_services import S, transport

    from dfot_common.signing import ServiceSigner
    from dfot_common.transport import SignedClient
    spec = importlib.util.spec_from_file_location("report_cli", Path(__file__).resolve().parent.parent / "scripts" / "report_cli.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    sa, ca, wa, svc, who = people()
    client = SignedClient("http://core", ServiceSigner(S), transport=transport(ca))
    monkeypatch.setenv("STAFF_EMAIL", "rep@example.org")
    monkeypatch.setenv("STAFF_PASSWORD", PASS)
    run = lambda *a: cli.main(list(a), client)  # noqa: E731
    assert run("new", "Flood relief delays in the delta") == 0
    rid = capsys.readouterr().out.strip().splitlines()[-1]
    monkeypatch.chdir(tmp_path)
    assert run("pull", rid) == 0 and (tmp_path / f"{rid}.json").exists()
    doc = good_doc()
    (tmp_path / "doc.json").write_text(json.dumps(doc))
    (tmp_path / "body.md").write_text("# Heading\n\nA new body written in an editor, long enough to be a real report body for this test.")
    assert run("save", rid, "--file", "doc.json", "--body", "body.md") == 0
    assert run("commit", rid, "-m", "From the terminal") == 0
    assert run("branch", rid, "alt", "--switch") == 0 and run("checkout", rid, "main") == 0
    assert run("push", rid) == 0 and run("tag", rid, "v1") == 0
    capsys.readouterr()
    assert run("log", rid) == 0 and "From the terminal" in capsys.readouterr().out
    assert run("checkout", rid, "nope") == 1 and "no such branch" in capsys.readouterr().err        # rules apply here too
    assert run("investigate", rid, 'Minister Abdul Karim said that 4,000 families were moved and "no one went hungry".') == 0
    assert "ask:" in capsys.readouterr().out
    assert run("submit", rid) == 0 and run("status", rid) == 0 and "submitted" in capsys.readouterr().out
    monkeypatch.setenv("STAFF_EMAIL", "ed@example.org")
    assert run("queue") == 0 and rid in capsys.readouterr().out
    assert run("pack", rid) == 0 and "risk" in capsys.readouterr().out
    assert run("decide", rid, "publish") == 1 and "Cannot publish yet" in capsys.readouterr().err
    monkeypatch.setenv("STAFF_PASSWORD", "wrong-password-here")
    assert run("queue") == 1 and "sign-in refused" in capsys.readouterr().err
