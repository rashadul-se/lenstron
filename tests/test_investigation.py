"""The investigation pipeline, one concern at a time: word statistics, the story map, reasoning, citations, stage rules, upgrade and section rename."""
from __future__ import annotations

import math
from collections import Counter

import pytest
from test_reports import STORY, finish, good_doc, people

from dfot_common import report_choices as rc
from dfot_core.domain import citations, fuzzy, reasoning, reportdoc, stages
from dfot_core.domain.policy import Policy, PolicyError
from dfot_core.mapping import entities, shannon, storymap

TEXT = ("Minister Abdul Karim said the Ministry of Relief had moved 4,000 families from Barisal to shelters in Khulna. Critics in Dhaka alleged fraud in the relief funds. "
        "Abdul Karim denied the fraud. The Ministry of Relief said boats reached Barisal on Wednesday. Families in Khulna described hunger and delays at the shelters.")


# ---------- Shannon ----------
def test_shannon_diversity_known_values():
    even = shannon.diversity(Counter({"a": 5, "b": 5, "c": 5, "d": 5}))
    assert even["H"] == pytest.approx(math.log(4), abs=1e-3) and even["evenness"] == 1.0 and even["effective"] == pytest.approx(4.0, abs=0.1)
    skew = shannon.diversity(Counter({"a": 97, "b": 1, "c": 1, "d": 1}))
    assert skew["H"] < even["H"] and skew["evenness"] < 0.3
    assert shannon.diversity(Counter())["H"] == 0.0
    c = Counter({"a": 3, "b": 2, "c": 1})
    assert sum(shannon.contributions(c).values()) == pytest.approx(shannon.diversity(c)["H"], abs=1e-3)       # the node weights add up to the score
    assert "the" not in shannon.tokens("The relief of the delta") and shannon.tokens("The relief") == ["relief"]


def test_entities_find_people_places_and_organisations_with_plain_rules():
    found = entities.find(TEXT)
    assert found["Abdul Karim"]["kind"] == "person" and found["Barisal"]["kind"] == "place" and found["Ministry of Relief"]["kind"] == "organisation"
    assert "The Ministry of Relief" not in found and found["Abdul Karim"]["count"] == 2


# ---------- the story map ----------
def test_story_map_weights_come_from_shannon_contribution_and_links():
    m = storymap.build(TEXT, "weight", top=12)
    assert m["mode"] == "weight" and 1 < len(m["nodes"]) <= 12 and m["edges"] and m["diversity"]["H"] > 2
    assert all(0 < n["weight"] <= 1 and 0 <= n["x"] <= m["width"] and 0 <= n["y"] <= m["height"] for n in m["nodes"])
    top = m["nodes"][0]
    assert top["weight"] == max(n["weight"] for n in m["nodes"]) and top["weight"] == pytest.approx(0.6 * top["shannon"] / max(n["shannon"] for n in m["nodes"]) + 0.4 * top["degree"] / max(n["degree"] for n in m["nodes"]), abs=0.01)
    assert storymap.build(TEXT, "weight", top=12)["nodes"] == m["nodes"]                                         # the same text gives the same map
    assert {e["a"] for e in m["edges"]} | {e["b"] for e in m["edges"]} <= {n["id"] for n in m["nodes"]}


def test_story_map_modes_entities_characters_and_own_words():
    ents = storymap.build(TEXT, "entities")
    assert {"Abdul Karim", "Barisal", "Khulna"} <= {n["id"] for n in ents["nodes"]}
    chars = storymap.build(TEXT, "characters")
    assert [n["id"] for n in chars["nodes"]] == ["Abdul Karim"]
    own = storymap.build(TEXT, "words", ["fraud", "hunger", "nothere"])
    assert {n["id"] for n in own["nodes"]} == {"fraud", "hunger"}
    assert storymap.build("", "weight")["nodes"] == [] and "not enough text" in storymap.build("", "weight")["note"]
    assert storymap.build(TEXT, "nonsense")["mode"] == "weight" and len(storymap.build(TEXT * 3, "weight", top=500)["nodes"]) <= 40


# ---------- discrete mathematics: truth table and fuzzy logic ----------
def test_every_template_is_valid_except_the_fallacies_which_the_checker_rejects():
    for form, (premises, conclusion) in reasoning.TEMPLATES.items():
        res = reasoning.evaluate({"formal_premises": premises, "formal_conclusion": conclusion, "reasoning": "Truth table (classical logic)"})
        assert (res["status"] == "invalid") == form.startswith("Fallacy"), form
    assert set(reasoning.TEMPLATES) <= set(rc.ARGUMENT_FORMS)


def test_fuzzy_logic_degrees_and_degree_preserving_validity():
    ok = fuzzy.check(["P -> Q", "P"], "Q", {"P": 0.9, "Q": 0.8})
    assert ok["valid"] and ok["premise_degree"] == 0.8 and ok["conclusion_degree"] == 0.8 and ok["verdict"] == "holds"
    bad = fuzzy.check(["P -> Q", "Q"], "P", {"P": 0.2, "Q": 0.9})                                      # affirming the consequent
    assert not bad["valid"] and bad["counter"] and bad["verdict"] in ("partly", "fails")
    assert fuzzy.check(["P"], "Q", {"P": 0.5})["missing"] == ["Q"]
    assert fuzzy.check(["P -> Q", "P"], "Q", {"P": 1, "Q": 0}, "godel")["premise_degree"] == 0
    with pytest.raises(Exception, match="degree"):
        fuzzy.parse_degrees(["Late=high"])
    res = reasoning.evaluate({"formal_premises": ["A -> B", "A"], "formal_conclusion": "B", "reasoning": "Fuzzy logic (degrees of truth)", "degrees": ["A=0.9", "B=0.9"]})
    assert res["mode"] == "fuzzy" and res["verdict"] == "holds" and "Degree-preserving" in reasoning.verdict(res)
    assert reasoning.evaluate({"formal_premises": ["A"], "formal_conclusion": "B", "reasoning": "Informal reasoning"})["status"] == "informal"


# ---------- APA citations ----------
def test_apa_references_privacy_modes_and_matching():
    book = {**reportdoc.blank_source(), "id": "b1b1b1b1", "kind": "book", "title": "Disaster Management", "author": "Ministry of Relief", "year": "2020", "container": "Dhaka Press"}
    journal = {**reportdoc.blank_source(), "id": "j1j1j1j1", "kind": "journal", "title": "Flood response in deltas", "author": "Alice B. Rahman and Karim Uddin", "year": "2024",
               "container": "Journal of Disaster Studies", "detail": "12(3), 45-67", "url": "https://doi.org/10.1/x"}
    assert citations.reference(book) == "Ministry of Relief. (2020). *Disaster Management.* Dhaka Press."
    assert citations.reference(journal) == "Rahman, A. B. & Uddin, K. (2024). Flood response in deltas. *Journal of Disaster Studies*, 12(3), 45-67. https://doi.org/10.1/x"
    assert citations.in_text(journal) == "(Rahman, 2024)" and citations.in_text(book) == "(Ministry of Relief, 2020)"
    assert citations.reference({**journal, "privacy": "private"}) is None and citations.in_text({**journal, "privacy": "private"}) == "(confidential source)"
    friendly = citations.reference({**journal, "privacy": "friendly"})
    assert "Rahman" not in friendly and "doi.org" not in friendly and "withheld" in friendly
    doc = reportdoc.blank("t")
    doc["sources"] = [book, journal, {**journal, "id": "p1p1p1p1", "privacy": "private", "title": "Secret memo"}]
    doc["cards"] = [{**reportdoc.blank_card(), "evidence": "e", "refs": ["j1j1j1j1", "zzzzzzzz"]}]
    m = citations.match(doc)
    assert m["cards"][0]["cites"] == ["(Rahman, 2024)"] and m["uncited"] == ["Disaster Management", "Secret memo"] and m["missing"] == [(1, "zzzzzzzz")]
    assert len(m["references"]) == 2 and m["confidential"] == 1 and not any("Secret memo" in r for r in m["references"])
    assert len(citations.match(doc, public=False)["references"]) == 3


# ---------- stages ----------
def test_each_pass_has_gates_and_opens_the_next_only_when_committed():
    sa, ca, wa, svc, who = people()
    rs, rep = svc["reports"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta")
    assert rs.view(rep, rid)["stages"] == {"basics": "open", "first": "current", "second": "locked", "third": "locked", "conclusion": "locked", "submission": "locked"}
    with pytest.raises(PolicyError, match="earlier passes"):
        rs.advance(rep, rid, "second", "skipping ahead")
    rs.save_work(rep, rid, good_doc(first={"summary": "short", "finding": "", "validity": "", "strength": 0}))
    with pytest.raises(PolicyError, match="Not ready to move on"):
        rs.advance(rep, rid, "first", "too early")
    with pytest.raises(PolicyError, match="commit line"):
        rs.advance(rep, rid, "first", "")
    rs.save_work(rep, rid, good_doc())
    rs.advance(rep, rid, "first", "Two sources agree")
    v = rs.view(rep, rid)
    assert v["stages"]["first"] == "done" and v["stages"]["second"] == "current" and "[First pass] Two sources agree" in [c["message"] for c in rs.log(rep, rid)]
    assert v["work"]["body"] == STORY and not v["dirty"]                                                          # one commit per pass
    for stage in ("second", "third", "conclusion"):
        rs.advance(rep, rid, stage, f"{stage} done")
    assert rs.view(rep, rid)["stages"]["submission"] == "current" and rs.view(rep, rid)["commits"] == 4
    assert rs.story_map(rep, rid)["nodes"] and rs.story_map(rep, rid, "words", ["relief"])["nodes"][0]["id"] == "relief"


def test_gate_messages_name_what_is_missing():
    d = reportdoc.blank("A flood report")
    assert any("source" in p for p in stages.gate(d, "first")) and any("competitor" in p for p in stages.gate(d, "second")) and any("summary" in p for p in stages.gate(d, "third"))
    d["conclusion"].update(propositions=["x"], reasoning="Truth table (classical logic)", validity="Weak", formal_premises=["A &"], formal_conclusion="B")
    assert any("mistake" in p for p in stages.gate(d, "conclusion"))


# ---------- upgrade and rename ----------
def test_old_reports_open_in_the_new_shape_and_the_old_section_name_still_works():
    old = {"title": "Old report", "section": "National", "body": STORY, "cards": [{"title": "c", "evidence": "e", "category": "Official statement", "textbooks": ["Book A"], "field": ["Mr X"], "findings": ["f"]}],
           "defence": {"summary": "s", "competitors": "c", "media_theory": ["Framing"]}, "conclusion": {"propositions": ["p"], "form": "Statements"}}
    a, b = reportdoc.upgrade(old), reportdoc.upgrade(old)
    assert a == b and a["v"] == 2 and [s["kind"] for s in a["sources"]] == ["book", "field"] and all(a["progress"].values()) and a["third"]["media_theory"] == ["Framing"]
    p = Policy()
    assert p.section_name("National") == rc.GLOBE == "Hitchcock and Frankenstein's Globe" and rc.GLOBE in p.sections and "National" not in p.sections
    assert p.check_submission({"headline": "A headline here", "body": "x" * 100, "section": "National", "author": "A"})["section"] == rc.GLOBE


def test_a_story_filed_under_the_old_name_lands_in_the_renamed_section():
    sa, ca, wa, svc, who = people()
    news = ca.extensions["core"]["news"]
    slug = news.submit(who["ed"], {"headline": "Old section name story", "section": "National", "author": "Ed Itor", "abstract": "", "location": "", "lang": "en", "source": "", "body": STORY}, draft=False)
    news.move(who["ed"], slug, "published")
    assert news.article(slug)["section"] == rc.GLOBE
    assert [a["slug"] for a in news.section("National")["items"]] == [slug] and [a["slug"] for a in news.section(rc.GLOBE)["items"]] == [slug]


def test_decision_edits_are_validated_and_the_reporter_list_is_checked():
    sa, ca, wa, svc, who = people()
    rs, ds, ed, rep = svc["reports"], svc["decision"], who["ed"], who["rep"]
    rid = rs.create(rep, "Flood relief delays in the delta"); finish(rs, rep, rid); rs.submit(rep, rid)
    for bad in ({"dewey": "36x"}, {"stream": "sideways"}, {"risk": "150", "risk_reason": "a long enough reason"}, {"risk": "10", "risk_reason": "short"}, {"risk": "ten", "risk_reason": "a long enough reason"}):
        with pytest.raises(PolicyError):
            ds.review_save(ed, rid, bad)
    desk = ds.review_save(ed, rid, {"dewey": "363.34", "stream": "left", "risk": "12", "risk_reason": "Documented and neutral wording.",
                                    "byline": {"reporters": ["Rep Orter", "Nobody Real"], "extra": "Guest One, Guest Two", "desk": "Data Desk"},
                                    "sources": {"s1a2b3c4": {"privacy": "private"}, "unknownid": {"privacy": "public"}}})
    assert desk["byline"]["reporters"] == ["Rep Orter"] and desk["byline"]["extra"] == "Guest One, Guest Two" and "unknownid" not in desk["sources"]
    assert ds._references(rs.gw.commit(rid, rs.view(ed, rid)["submissions"][-1]["hash"])["doc"], ds._desk(rs.load(ed, rid)))[1] == 2      # two sources now private
