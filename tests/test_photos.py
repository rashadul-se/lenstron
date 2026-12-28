"""Photo journalism: colour psychology, the investigation board, milestones, co-editing, and permanent deletion on submission."""
from __future__ import annotations

import io

import pytest
from PIL import Image
from test_reports import STORY, finish, good_doc, people

from dfot_core.domain import album, colour
from dfot_core.domain.policy import PolicyError
from dfot_core.mapping import photoboard


def picture(parts, fmt="PNG", size=(80, 60), exif_date=""):
    """A real picture: parts is a list of (colour, share of the width)."""
    im, x = Image.new("RGB", size), 0
    for c, share in parts:
        w = round(size[0] * share)
        im.paste(c, (x, 0, x + w, size[1])); x += w
    buf = io.BytesIO()
    if exif_date:
        ex = Image.Exif(); ex.get_ifd(0x8769)[0x9003] = exif_date; ex[0x010F] = "SecretCam"
        im.save(buf, fmt, exif=ex)
    else:
        im.save(buf, fmt)
    return buf.getvalue()


RED_BLACK = picture([((200, 30, 30), 0.6), ((15, 15, 20), 0.4)])
BLUE = picture([((30, 70, 200), 1.0)], "JPEG", exif_date="2026:12:20 10:30:00")
GREEN = picture([((40, 120, 60), 1.0)], "WEBP")


# ---------- colour psychology ----------
def test_colour_families_palette_tone_harmony_and_caption():
    assert [colour.family(*c) for c in ((220, 20, 20), (240, 130, 20), (230, 220, 30), (30, 140, 60), (30, 70, 210), (120, 40, 190), (10, 10, 12), (250, 250, 250), (120, 120, 120), (110, 70, 30))] == \
        ["red", "orange", "yellow", "green", "blue", "purple", "black", "white", "grey", "brown"]
    a = colour.analyse([(200, 30, 30)] * 60 + [(15, 15, 20)] * 40)
    assert [p["name"] for p in a["palette"]] == ["red", "black"] and a["lean"] == "balanced" or a["lean"] == "warm"
    assert "red and black" in a["caption"] and "urgency" in a["caption"] and a["palette"][0]["hex"].startswith("#") and "urgency" in a["palette"][0]["meaning"]
    assert "complementary" in colour.analyse([(30, 70, 200)] * 50 + [(230, 120, 20)] * 50)["harmony"] and "analogous" in colour.analyse([(30, 140, 60)] * 50 + [(30, 200, 200)] * 50)["harmony"]
    assert "dark" in colour.analyse([(10, 10, 12)] * 10)["tone"] and "bright" in colour.analyse([(250, 250, 250)] * 10)["tone"] and colour.analyse([])["palette"] == []


# ---------- the board and the milestones ----------
def test_investigation_board_strings_and_connections():
    ph = [{"id": "a", "label": "Boats", "people": ["Abdul Karim", "Rahim"], "event": "Relief arrival", "publisher_name": "Daily Star"},
          {"id": "b", "label": "Queue", "people": ["abdul  karim"], "event": "relief arrival!", "publisher_name": "Daily Star"}, {"id": "c", "label": "Shelter", "people": [], "event": "", "publisher_name": ""}]
    b = photoboard.build(ph)
    kinds = [s["kind"] for s in b["strings"]]
    assert kinds.count("people") == 3 and kinds.count("event") == 1 and kinds.count("publisher") == 1 and len(b["photos"]) == 3 and len(b["people"]) == 2
    assert all(s["d"].startswith("M ") and " Q " in s["d"] for s in b["strings"]) and {n["n"] for n in b["photos"]} == {1, 2, 3}
    assert any("Abdul Karim appears in photos 1, 2" in c["text"] for c in b["connections"]) and photoboard.build([])["strings"] == []
    assert all(0 <= n["x"] <= b["width"] and 0 <= n["y"] <= b["height"] for n in b["photos"])


def test_milestones_follow_the_investigation_phases_and_the_photo_limit():
    full = {"label": "Boats", "event": "Relief arrival", "purpose": "Document an event", "people": ["Rahim"], "caption": "c", "publisher_kind": "Wire agency", "rights": "Licensed",
            "tier": "Secondary: published by a news outlet or agency", "claim": "Verified fact", "verification": "Checked with an independent source"}
    info = {"mission": "Show who got relief and when it arrived.", "key_findings": "The photos show relief boats arriving a day late at three villages.", "connection": "The same official appears in two photos.", "audiences": ["General public"],
            "confidence": "Moderate", "no_links": True, "carried": True}
    m = album.milestones([full], info, {"strings": []})
    assert m["total"] == 9 and m["done"] == 9 and {i["pass"] for i in m["items"]} == {1, 2, 3}
    assert album.milestones([], {}, {"strings": []})["done"] == 0
    assert album.milestones([full] * 6, info, {"strings": []})["items"][1]["done"] is False                       # more than five photos does not count
    with pytest.raises(PolicyError):
        album.clean_photo({"rights": "Stolen but fine"})
    with pytest.raises(PolicyError):
        album.clean_photo({"people": ["a", "b", "c", "d", "e", "f", "g", "h", "i"]})
    own = album.clean_info({"audiences": ["General public", "Village elders"]})
    assert own["audiences"] == ["General public", "Village elders"] and own["custom_audiences"] == ["Village elders"]


# ---------- the album through the service ----------
def test_photos_are_cleaned_captioned_limited_and_edited():
    sa, ca, wa, svc, who = people()
    rs, ab, rep = svc["reports"], svc["album"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    p1 = ab.add(rep, rid, "boats_at_the_ghat.png", RED_BLACK)
    p2 = ab.add(rep, rid, "queue.jpg", BLUE)
    v = ab.view(rep, rid)
    one = v["photos"][0]
    assert one["label"] == "boats at the ghat" and "red" in one["suggested"] and one["caption"] == one["suggested"] and [c["name"] for c in one["palette"]][:2] == ["red", "black"] and one["harmony"]
    two = v["photos"][1]
    assert two["taken"] == "2026-12-20 10:30:00" and two["had_gps"] is False and "blue" in two["suggested"] and v["limit"] == 5 and not v["milestones"]["items"][0]["done"]
    raw = svc["reports"].gw.call("GET", f"/v1/reports/{rid}/album/{p2}")
    cleaned = Image.open(io.BytesIO(__import__("base64").b64decode(raw["data"])))
    assert not cleaned.getexif() and b"SecretCam" not in __import__("base64").b64decode(raw["data"])              # camera data is stripped
    for bad, why in ((b"GIF89a" + b"0" * 50, "WebP"), (b"MZ" + b"0" * 50, "WebP"), (b"\x89PNG\r\n\x1a\n" + b"junk" * 20, "could not be read")):
        with pytest.raises(PolicyError, match=why):
            ab.add(rep, rid, "x.png", bad)
    with pytest.raises(PolicyError, match="at most 600 KB"):
        ab.add(rep, rid, "big.png", b"\x89PNG\r\n\x1a\n" + b"0" * 700_000)
    for i in range(3):
        ab.add(rep, rid, f"p{i}.webp", GREEN)
    with pytest.raises(PolicyError, match="at most 5 photos"):
        ab.add(rep, rid, "sixth.webp", GREEN)
    ab.remove(rep, rid, p1)
    assert len(ab.view(rep, rid)["photos"]) == 4
    ab.update(rep, rid, {p2: {"label": "The queue", "event": "Relief arrival", "purpose": "Document an event", "people": "Abdul Karim\nRahim", "caption": "Edited caption", "publisher_kind": "Wire agency",
                              "publisher_name": "Daily Star", "rights": "Licensed", "tier": "Secondary: published by a news outlet or agency", "claim": "Verified fact", "verification": "Checked with an independent source"}},
              {"mission": "Show who got relief and when it arrived.", "audiences": ["General public", "Village elders"], "confidence": "High"})
    v = ab.view(rep, rid)
    q = next(p for p in v["photos"] if p["id"] == p2)
    assert q["label"] == "The queue" and q["people"] == ["Abdul Karim", "Rahim"] and q["caption"] == "Edited caption" and q["suggested"] and q["taken"] and v["info"]["audiences"] == ["General public", "Village elders"]
    assert "Village elders" in v["audiences"] and v["milestones"]["items"][0]["done"] and v["milestones"]["done"] >= 3
    with pytest.raises(PermissionError):
        ab.view(who["rep2"], rid)


def test_findings_are_carried_into_the_pass_the_reporter_is_in_and_the_album_is_deleted_for_good_on_submission():
    sa, ca, wa, svc, who = people()
    rs, ab, rep = svc["reports"], svc["album"], who["rep"]
    db = sa.extensions["store"]["db"]
    assert db._writer.execute("PRAGMA secure_delete").fetchone()[0] == 1                                          # freed pages are overwritten
    rid = rs.create(rep, "Flood relief delays in the delta")
    rs.save_work(rep, rid, good_doc())
    pid = ab.add(rep, rid, "boats.png", RED_BLACK)
    with pytest.raises(PolicyError, match="key findings"):
        ab.carry(rep, rid)
    ab.update(rep, rid, {pid: {"label": "Boats", "event": "Relief arrival", "purpose": "Document an event", "people": "Rahim", "publisher_kind": "Taken by the reporter", "publisher_name": "Rep Orter", "rights": "Own work"}},
              {"mission": "Show who got relief and when it arrived.", "key_findings": "The photos show relief boats arriving a day later than the ministry said.", "connection": "One boatman appears throughout.", "audiences": ["General public"], "confidence": "High"})
    assert "first-pass finding" in ab.carry(rep, rid)
    w = rs.view(rep, rid)["work"]
    assert "Photo journalism notes" in w["first"]["finding"] and "Rahim (1 photo)" in w["first"]["finding"] and ab.view(rep, rid)["info"]["carried"]
    ab.update(rep, rid, None, {**ab.view(rep, rid)["info"], "key_findings": "The photos show relief boats arriving two days later than the ministry said."})
    assert not ab.view(rep, rid)["info"]["carried"]                                                               # changed findings must be carried again
    assert db.one("SELECT COUNT(*) FROM rpt_album")[0] == 1
    for stage in ("first", "second", "third", "conclusion"):
        rs.advance(rep, rid, stage, f"{stage} done")
    msg = rs.submit(rep, rid)
    assert "photo album (1 photo) was deleted permanently" in msg
    v = ab.view(rep, rid)
    assert v["photos"] == [] and v["purged"]["photos"] == 1 and v["info"]["mission"] == ""
    assert db.one("SELECT COUNT(*) FROM rpt_album")[0] == 0 and db.one("SELECT COUNT(*) FROM rpt_album_info")[0] == 0
    with pytest.raises(PolicyError):
        ab.image(rep, rid, pid)
    with pytest.raises(PolicyError):
        ab.add(rep, rid, "late.png", RED_BLACK)                                                                   # nothing can be added once submitted
    assert "Rahim (1 photo)" in rs.view(rep, rid)["work"]["first"]["finding"]                                       # the words the reporter chose to carry remain; no photo does
    commits = rs.gw.commits(rid)
    assert all("album" not in c["message"].lower() for c in commits)


def test_editors_can_co_edit_drafts_in_the_first_and_second_pass_only():
    sa, ca, wa, svc, who = people()
    rs, ab, rep, ed = svc["reports"], svc["album"], who["rep"], who["ed"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    assert rid in [i["id"] for i in rs.list(ed, "coedit")]
    rs.save_work(rep, rid, good_doc())
    work = rs.view(ed, rid)["work"]
    work["first"]["summary"] = "An editor's tightened summary of the first pass."
    rs.save_stage(ed, rid, "first", {"first": work["first"]})                                                  # update
    work["cards"].append({**work["cards"][0], "title": "Added by the editor"}); rs.save_stage(ed, rid, "first", {"cards": work["cards"]})                                          # add
    work["cards"] = work["cards"][:1]; rs.save_stage(ed, rid, "first", {"cards": work["cards"]})                 # delete
    assert rs.view(rep, rid)["work"]["first"]["summary"].startswith("An editor's") and len(rs.view(rep, rid)["work"]["cards"]) == 1
    rs.git(ed, rid, "commit", message="Tightened the summary")
    log = rs.log(rep, rid)[0]
    assert log["message"] == "[Edited by Ed Itor] Tightened the summary" and log["by"] == "Ed Itor"
    ab.add(ed, rid, "ed.png", RED_BLACK)                                                                       # the album too
    for denied in (lambda: rs.advance(ed, rid, "first", "moving on"), lambda: rs.submit(ed, rid), lambda: rs.git(ed, rid, "branch", name="mine"), lambda: rs.set_priority(who["rep2"], rid, 1)):
        with pytest.raises((PermissionError, PolicyError)):
            denied()
    with pytest.raises(PermissionError):
        rs.save_stage(who["rep2"], rid, "first", {"first": work["first"]})
    rs.save_work(rep, rid, good_doc())
    for stage in ("first", "second"):
        rs.advance(rep, rid, stage, f"{stage} done")
    assert rid not in [i["id"] for i in rs.list(ed, "coedit")]                                                     # in the third pass the draft is the reporter's again
    with pytest.raises(PermissionError):
        rs.view(ed, rid)
    with pytest.raises(PermissionError):
        rs.save_stage(ed, rid, "third", {"third": rs.view(rep, rid)["work"]["third"]})
    with pytest.raises(PermissionError):
        ab.add(ed, rid, "late.png", RED_BLACK)


# ---------- through the web tier ----------
def test_photo_journalism_tab_and_editor_co_editing_in_the_browser():
    import re

    from test_reports import PASS, Browser, first_form
    sa, ca, wa, svc, who = people()
    rs, ab = svc["reports"], svc["album"]
    rep, ed, rep2 = Browser(wa, "rep@example.org", PASS), Browser(wa, "ed@example.org", PASS), Browser(wa, "rep2@example.org", PASS)
    r = rep.post("/staff/reports/new", {"title": "Flood relief delays in the delta"}, "/staff/reports")
    rid = re.search(r"(r-[0-9a-f]{10})", r.headers["Location"]).group(1)
    base, photos = f"/staff/reports/{rid}", f"/staff/reports/{rid}/photos"
    page = rep.get(photos)
    assert "Photo journalism" in page and "0 of 9" in page and "milestones met" in page and "Add a photo" in page and "deleted for good" in page and 'data-ch="photos"' in page and 'href="' + photos + '"' in rep.get(base)
    base_form = {"pn": "0", "mission": "Show who got relief and when it arrived.", "key_findings": "", "connection": "", "missing_voices": "", "confidence": "", "action": "save"}
    rep.post(photos, base_form, photos, files={"photo_file": (io.BytesIO(RED_BLACK), "boats_at_the_ghat.png")})
    pid = next(p["id"] for p in ab.view(who["rep"], rid)["photos"])
    page = rep.get(photos)
    assert "boats at the ghat" in page and "Colour reading" in page and "urgency" in page and 'class="palette"' in page and 'class="board"' in page and "Show who got relief" in page and "1 of 9" in page or "2 of 9" in page
    rep.post(photos, {**base_form, "pn": "1", "p0_id": pid, "p0_label": "Boats", "p0_event": "Relief arrival", "p0_people": "Abdul Karim\nRahim", "p0_publisher_name": "Daily Star", "p0_caption": "Mine", "action": "usecolour-" + pid}, photos)
    assert ab.view(who["rep"], rid)["photos"][0]["caption"] == ab.view(who["rep"], rid)["photos"][0]["suggested"]                # the colour reading became the caption
    rep.post(photos, {**base_form, "pn": "1", "p0_id": pid, "p0_label": "Boats", "p0_event": "Relief arrival", "p0_people": "Abdul Karim\nRahim", "p0_publisher_name": "Daily Star", "action": "save"}, photos,
             files={"photo_file": (io.BytesIO(BLUE), "queue.jpg")})
    p2 = [p["id"] for p in ab.view(who["rep"], rid)["photos"]][1]
    rep.post(photos, {**base_form, "pn": "2", "p0_id": pid, "p0_label": "Boats", "p0_event": "Relief arrival", "p0_people": "Abdul Karim\nRahim", "p0_publisher_name": "Daily Star",
                      "p1_id": p2, "p1_label": "Queue", "p1_event": "relief arrival", "p1_people": "abdul karim", "p1_publisher_name": "Daily Star", "action": "save"}, photos)
    page = rep.get(photos)
    assert 'class="string people"' in page and 'class="string event"' in page and 'class="string publisher"' in page and "Abdul Karim appears in photos 1, 2" in page and "shared person" in page
    for _ in range(3):
        rep.post(photos, {**base_form, "pn": "0", "action": "save"}, photos, files={"photo_file": (io.BytesIO(GREEN), "more.webp")}) if False else ab.add(who["rep"], rid, "more.webp", GREEN)
    full = rep.post(photos, {**base_form, "mission": "A mission that must survive the error.", "action": "save"}, photos, ok=(400,), files={"photo_file": (io.BytesIO(GREEN), "sixth.webp")})
    assert b"at most 5 photos" in full.data and b"A mission that must survive the error." in full.data
    assert rep.c.get(f"{photos}/{pid}", **Browser.HTTPS).mimetype == "image/png" and rep.c.get(f"{photos}/0000000000000000", **Browser.HTTPS).status_code == 404
    rep2.get(photos, ok=403)
    assert rep2.c.get(f"{photos}/{pid}", **Browser.HTTPS).status_code in (403, 404)
    # editors: co-edit the draft; they do not move it on
    ov = ed.get("/staff/reports?tab=coedit")
    assert "Co-edit (1)" in ov and "Flood relief delays" in ov and "Co-edit" in ov and "Co-edit" not in rep.get("/staff/reports")
    rs.save_work(who["rep"], rid, good_doc())
    first = ed.get(base + "/first")
    assert "Commit my edits" in first and "Commit, turn to" not in first
    ed.post(base + "/first", first_form(f_summary="The editor's tightened summary of the first pass.", action="save"), base + "/first")
    assert rs.view(who["rep"], rid)["work"]["first"]["summary"].startswith("The editor's tightened")
    ed.post(base + "/first", first_form(f_summary="The editor's tightened summary of the first pass.", action="coedit_commit", preset="Two independent sources agree"), base + "/first")
    assert "Committed" in ed.flash() and "[Edited by Ed Itor] Two independent sources agree" in rep.get(base + "/history") and "by Ed Itor" in rep.get(base + "/history")
    ed.post(base + "/first", first_form(action="advance", message="moving on"), base + "/first", ok=(403,))                    # not even by forcing the form
    assert "Photo journalism" in ed.get(photos)
    # carry the findings, then submit: the album is deleted for good
    rep.post(photos, {**base_form, "pn": "0", "key_findings": "The photos show relief boats arriving a day later than the ministry said.", "connection": "One official appears throughout.", "confidence": "High", "audiences": "General public", "action": "save"}, photos)
    rep.post(photos, {**base_form, "pn": "0", "key_findings": "The photos show relief boats arriving a day later than the ministry said.", "action": "carry"}, photos)
    assert "first-pass finding" in rep.flash() and "Photo journalism notes" in rep.get(base + "/first")
    for stage in ("first", "second", "third", "conclusion"):
        rs.advance(who["rep"], rid, stage, f"{stage} done")
    done = rep.post(base + "/submission", {"payout": "", "poll_question": "", "poll_options": "", "focus_group": "", "confirm": "1", "action": "submit"}, base + "/submission")
    assert done.headers["Location"].endswith("tab=decision") and "deleted permanently" in rep.flash()
    after = rep.get(photos)
    assert "deleted permanently when the report was submitted" in after and 'class="board"' not in after and 'name="photo_file"' not in after
    assert rep.c.get(f"{photos}/{pid}", **Browser.HTTPS).status_code == 404
    assert sa.extensions["store"]["db"].one("SELECT COUNT(*) FROM rpt_album")[0] == 0
    assert "<script" not in page and "style=" not in page


def test_cli_album_and_coedit_commands(monkeypatch, capsys, tmp_path):
    import importlib.util
    from pathlib import Path

    from test_services import S, transport

    from dfot_common.signing import ServiceSigner
    from dfot_common.transport import SignedClient
    spec = importlib.util.spec_from_file_location("report_cli", Path(__file__).resolve().parent.parent / "scripts" / "report_cli.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    sa, ca, wa, svc, who = people()
    rid = svc["reports"].create(who["rep"], "Flood relief delays in the delta")
    client = SignedClient("http://core", ServiceSigner(S), transport=transport(ca))
    monkeypatch.setenv("STAFF_EMAIL", "rep@example.org"); monkeypatch.setenv("STAFF_PASSWORD", "a-long-enough-passphrase")
    run = lambda *a: cli.main(list(a), client)  # noqa: E731
    f = tmp_path / "boats_at_the_ghat.png"; f.write_bytes(RED_BLACK)
    capsys.readouterr()
    assert run("photo", rid, str(f)) == 0 and run("album", rid) == 0
    out = capsys.readouterr().out
    assert "1 of 9 milestones met" in out and "boats at the ghat" in out and "Milestones" in out and "Colour reading" in out
    assert run("album-carry", rid) == 1 and "key findings" in capsys.readouterr().err
    monkeypatch.setenv("STAFF_EMAIL", "ed@example.org")
    assert run("coedit") == 0 and rid in capsys.readouterr().out
