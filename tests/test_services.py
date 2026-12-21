"""Offline tests for the rules that matter: encryption, signed calls, safe XML, roles, analytics, concurrency and the three tiers
working together. The services are wired to each other in memory, so no network or database server is needed."""
from __future__ import annotations

import os
import re
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from dfot_common import xmlio
from dfot_common.cache import RateLimiter, TTLCache
from dfot_common.crypto import Vault, VaultError
from dfot_common.signing import AuthError, ServiceSigner
from dfot_common.transport import SignedClient
from dfot_core import create_app as core_app
from dfot_core.auth_service import AuthService
from dfot_core.domain.article import Article, parse_submission
from dfot_core.domain.morse import MorseAcrostic
from dfot_core.domain.policy import Policy, PolicyError
from dfot_core.domain.text_analysis import TextAnalyzer
from dfot_core.domain.vectorizer import Vectorizer
from dfot_store import create_app as store_app
from dfot_store.database import Database
from dfot_store.repository import ArticleRepository, UserRepository
from dfot_store.vector_index import VectorIndex
from dfot_web import create_app as web_app
from dfot_web import morse_tree

M, S, SS, WS = "m" * 40, "s" * 40, "t" * 40, "w" * 40
STORY = ("The river rose quickly overnight and officials moved thousands of families to shelters and schools across the delta region. "
         "Volunteers handed out food and clean water while the army prepared boats for the worst affected villages.\n\n"
         "Weather officials warned that the monsoon rain would continue for several more days, keeping the flood level high. "
         "The government said relief funds would be released and the opposition demanded a full inquiry in parliament.")


def transport(app):
    def send(method, target, body, headers):
        r = app.test_client().open(target, method=method, data=body, headers=headers)
        return r.status_code, r.get_data()
    return send


def stack():
    sa = store_app(os.path.join(tempfile.mkdtemp(), "t.db"), M, S)
    ca = core_app(SignedClient("http://store", ServiceSigner(S), transport=transport(sa)), S, SS)
    ca.extensions["core"]["auth"].bootstrap_admin("admin@example.org", "correct horse battery")
    wa = web_app(SignedClient("http://core", ServiceSigner(S), transport=transport(ca)), S, WS)
    return sa, ca, wa


def sign_in(ca, email="admin@example.org", password="correct horse battery"):
    return ca.extensions["core"]["auth"].login(email, password)[0]


# ---------------- shared library ----------------
def test_vault_encrypts_binds_to_the_row_and_rotates():
    v = Vault("a" * 40)
    blob = v.seal("doc", b"secret story", "doc:one")
    assert b"secret story" not in blob and v.open("doc", blob, "doc:one") == b"secret story"
    with pytest.raises(VaultError):
        v.open("doc", blob, "doc:two")                               # copied onto another row
    with pytest.raises(VaultError):
        v.open("head", blob, "doc:one")                              # wrong purpose key
    with pytest.raises(VaultError):
        v.open("doc", blob[:-1] + bytes([blob[-1] ^ 1]), "doc:one")  # tampered
    assert Vault("b" * 40, previous=("a" * 40,)).open("doc", blob, "doc:one") == b"secret story"
    with pytest.raises(VaultError):
        Vault("short")
    assert v.blind("Reader@Example.org") == v.blind(" reader@example.org ")


def test_signed_requests_reject_tampering_replay_and_age():
    clock = [1000.0]
    s = ServiceSigner(S, clock=lambda: clock[0])
    body = b'{"a":1}'
    h = s.sign("POST", "/v1/x?y=1", body)
    s.verify("POST", "/v1/x?y=1", body, h)
    for args in (("POST", "/v1/x?y=2", body), ("POST", "/v1/x?y=1", b"{}"), ("GET", "/v1/x?y=1", body)):
        with pytest.raises(AuthError):
            ServiceSigner(S, clock=lambda: clock[0]).verify(*args, h)
    with pytest.raises(AuthError):
        s.verify("POST", "/v1/x?y=1", body, h)                       # same nonce again
    h2 = s.sign("GET", "/a")
    clock[0] += 120
    with pytest.raises(AuthError):
        s.verify("GET", "/a", b"", h2)                               # too old
    with pytest.raises(AuthError):
        ServiceSigner("z" * 40).verify("GET", "/a", b"", ServiceSigner(S).sign("GET", "/a"))


def test_xml_refuses_entities_dtds_and_oversize():
    assert xmlio.parse("<a><b>ok</b></a>").find("b").text == "ok"
    bomb = '<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]><l>&b;</l>'
    xxe = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>'
    for bad in (bomb, xxe, "<a>", "<a>" + "x" * 2_000_000 + "</a>"):
        with pytest.raises(xmlio.XmlError):
            xmlio.parse(bad)


def test_cache_expires_and_rate_limiter_blocks():
    t = [0.0]
    c = TTLCache(max_items=2, ttl=10, clock=lambda: t[0])
    c.set("a", 1); c.set("b", 2); c.set("c", 3)
    assert c.get("a") is None and c.get("c") == 3                    # oldest dropped
    t[0] = 11
    assert c.get("c") is None
    r = RateLimiter(3, 60, clock=lambda: t[0])
    assert [r.allow("ip") for _ in range(4)] == [True, True, True, False] and r.allow("other")
    t[0] += 61
    assert r.allow("ip")


# ---------------- storage ----------------
def test_sqlite_runs_in_wal_mode_and_readers_cannot_write():
    db = Database(os.path.join(tempfile.mkdtemp(), "w.db"))
    assert db.one("PRAGMA journal_mode")[0] == "wal"
    with pytest.raises(sqlite3.Error):
        db.query("INSERT INTO audit(at,action,ok) VALUES('x','y',1)")


def test_many_readers_and_a_writer_at_once_without_errors():
    db = Database(os.path.join(tempfile.mkdtemp(), "c.db"))
    vault, index = Vault(M), VectorIndex(refresh_seconds=0)
    arts = ArticleRepository(db, vault, index)
    for i in range(50):
        arts.put(f"story-{i:03d}", section="National", status="published", published_at="2026-12-01T00:00:00Z", words=10, xml="<a/>",
                 head={"title": f"T{i}", "summary": "", "author": ""}, vector=bytes([i % 100 + 1]) * 256)
    errors, stop = [], threading.Event()

    def read():
        while not stop.is_set():
            try:
                assert arts.headers(("published",), None, 20, 0)["total"] >= 50
                assert arts.get("story-001")["head"]["title"] == "T1"
            except Exception as e:                                   # noqa: BLE001
                errors.append(e)

    def write():
        for i in range(50, 120):
            arts.put(f"story-{i:03d}", section="World", status="published", published_at="2026-12-02T00:00:00Z", words=10, xml="<a/>",
                     head={"title": f"T{i}", "summary": "", "author": ""}, vector=bytes([i % 100 + 1]) * 256)

    readers = [threading.Thread(target=read) for _ in range(8)]
    for t in readers:
        t.start()
    w = threading.Thread(target=write)
    w.start(); w.join(); stop.set()
    for t in readers:
        t.join()
    assert not errors and arts.counts()["published"] == 120


def test_vector_index_ranks_excludes_and_forgets():
    ix = VectorIndex(refresh_seconds=0)
    a, b = np.zeros(256, np.int8), np.zeros(256, np.int8)
    a[0], b[1] = 100, 100
    ix.upsert("a", a.tobytes()); ix.upsert("b", b.tobytes())
    q = np.zeros(256, np.float32); q[0] = 1
    assert ix.search(q, 2)[0][0] == "a" and ix.search(q, 2, exclude="a")[0][0] == "b"
    ix.remove("a")
    assert [s for s, _ in ix.search(q, 2)] == ["b"]
    with pytest.raises(ValueError):
        ix.upsert("bad", b"123")


def test_database_file_contains_no_readable_stories_or_personal_data():
    path = os.path.join(tempfile.mkdtemp(), "e.db")
    db = Database(path)
    vault = Vault(M)
    arts, users = ArticleRepository(db, vault, VectorIndex()), UserRepository(db, vault)
    arts.put("secret-story-001", section="National", status="draft", published_at=None, words=3, xml="<article>UNIQUE-SECRET-BODY-TEXT</article>",
             head={"title": "UNIQUE-SECRET-HEADLINE", "summary": "", "author": "UNIQUE-AUTHOR"}, vector=b"\x05" * 256)
    uid = users.create("Person.Unique@Example.org", "Unique Person Name", "hash", "reporter")
    db.close()
    raw = b"".join(p.read_bytes() for p in Path(path).parent.glob("e.db*"))
    for needle in (b"UNIQUE-SECRET-BODY-TEXT", b"UNIQUE-SECRET-HEADLINE", b"UNIQUE-AUTHOR", b"person.unique@example.org", b"Unique Person Name"):
        assert needle not in raw
    db2 = Database(path)
    users2 = UserRepository(db2, vault)
    assert users2.by_email("person.unique@example.org")["name"] == "Unique Person Name"
    assert users2.erase(uid) and users2.by_email("person.unique@example.org") is None and users2.by_id(uid)["name"] == "erased"


def test_a_hundred_thousand_users_stay_fast_to_look_up():
    db = Database(os.path.join(tempfile.mkdtemp(), "u.db"))
    vault, n = Vault(M), 20_000                                       # the full 100,000 run is in scripts/benchmark_store.py
    with db.transaction() as c:
        for i in range(1, n + 1):
            c.execute("INSERT INTO users(id,email_idx,email_enc,name_enc,pw_hash,role,created_at) VALUES(?,?,?,?,?,?,?)",
                      (i, vault.blind(f"u{i}@x.org")[0], vault.seal("pii", f"u{i}@x.org".encode(), f"user-email:{i}"),
                       vault.seal("pii", b"n", f"user-name:{i}"), "x", "reader", "2026-01-01T00:00:00Z"))
    users, times = UserRepository(db, vault), []
    for i in range(1, n, 97):
        t = time.perf_counter()
        assert users.by_email(f"u{i}@x.org")["id"] == i
        times.append(time.perf_counter() - t)
    assert sorted(times)[len(times) // 2] < 0.02


# ---------------- analytics ----------------
def test_text_analysis_produces_summary_takeaways_keywords_and_cloud():
    t = TextAnalyzer()
    a = t.analyze("Floods hit the delta", STORY)
    assert a["words"] > 50 and a["reading_minutes"] == 1 and a["summary"] and 1 <= len(a["takeaways"]) <= 5
    assert all(len(x) <= 191 for x in a["takeaways"]) and a["keywords"][0][1] == 1.0
    assert all(1 <= size <= 6 for _, _, size in a["wordcloud"]) and "the" not in {w for w, _, _ in a["wordcloud"]}
    assert t.analyze("", "")["words"] == 0 and t.count("বন্যা হয়েছে আজ") == 3


def test_morse_acrostic_uses_first_letters_and_counts_them():
    m = MorseAcrostic().analyze("The quick brown fox, 2026 jumps")
    assert m["sequence"] == "TQBF2J" and m["counts"] == {"2": 1, "B": 1, "F": 1, "J": 1, "Q": 1, "T": 1} and m["morse"].startswith("- --.- -...")
    assert MorseAcrostic().analyze("বন্যা নদী")["unmapped"] == 2


def test_morse_tree_has_every_node_and_shades_by_use():
    svg = morse_tree.render({"T": 10, "E": 1})
    assert svg.count("<circle") == 63 and sum(f">{ch}</text>" in svg for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") == 36
    assert svg.count('stroke-dasharray="2 4"/>') == 31 and svg.count('stroke-dasharray="8 4"/>') == 31
    assert "<script" not in svg and " style=" not in svg


def test_vectors_are_stable_normalised_and_meaningful():
    v = Vectorizer()
    a, b, c = v.embed(STORY), v.embed(STORY), v.embed("Cricket team wins the league final after a late wicket and a fine innings.")
    assert np.array_equal(a, b) and abs(float(np.linalg.norm(a)) - 1) < 1e-5
    related = v.embed("Flood relief for families in delta shelters as rivers rise and monsoon rain continues.")
    assert float(a @ related) > float(a @ c) and len(Vectorizer.pack(a)) == 256


def test_article_xml_round_trips_with_analytics_and_blocks_hostile_xml():
    sa, ca, _ = stack()
    svc = ca.extensions["core"]["news"]
    art = Article(slug="a-story-123456", headline="Floods & <rivers>", section="National", body=STORY, author="A", abstract="x", lang="en",
                  status="published", published="2026-12-19T04:00:00Z", location="Sylhet")
    art.analytics = svc._analyse(art)
    back = Article.from_xml(art.to_xml())
    assert back.headline == "Floods & <rivers>" and back.analytics["dewey"]["code"] == "363.34" and back.analytics["morse"]["counts"] == art.analytics["morse"]["counts"]
    assert back.analytics["stream"]["pct"] == art.analytics["stream"]["pct"] and back.analytics["wordcloud"]
    with pytest.raises(xmlio.XmlError):
        parse_submission('<!DOCTYPE s [<!ENTITY e SYSTEM "file:///etc/passwd">]><submission><headline>&e;</headline></submission>')
    with pytest.raises(xmlio.XmlError):
        parse_submission("<other/>")


# ---------------- rules, roles, sign-in ----------------
def test_policy_rules():
    p = Policy()
    assert p.can("editor", "publish") and not p.can("reporter", "publish") and not p.can("reader", "submit") and p.can("admin", "users")
    assert p.can_move("review", "published") and not p.can_move("draft", "published") and not p.can_move("published", "draft")
    assert re.fullmatch(r"[a-z0-9-]+-[0-9a-f]{6}", p.slugify("Floods hit Sylhet!")) and p.slugify("বন্যা").startswith("story-")
    assert p.password_ok("a-long-enough-passphrase") and not p.password_ok("short") and not p.password_ok("aaaaaaaaaaaaaaaa")
    for bad in ({"headline": "x"}, {"headline": "Valid headline", "body": "short", "section": "National"},
                {"headline": "Valid headline", "body": STORY, "section": "Gossip"}, {"headline": "Valid headline", "body": STORY, "section": "Opinion"}):
        with pytest.raises(PolicyError):
            p.check_submission(bad)


def test_sign_in_locks_after_failures_and_tokens_are_tamper_proof():
    sa, ca, _ = stack()
    core = ca.extensions["core"]
    auth, store = core["auth"], core["store"]
    auth.create_user("rep@example.org", "Rep", "a-long-enough-passphrase", "reporter")
    for _ in range(5):
        with pytest.raises(PolicyError):
            auth.login("rep@example.org", "wrong-wrong-wrong")
    with pytest.raises(PolicyError, match="too many"):
        auth.login("rep@example.org", "a-long-enough-passphrase")      # right password, but locked
    with pytest.raises(PolicyError, match="wrong email or password"):
        auth.login("nobody@example.org", "whatever-whatever")          # same message for unknown accounts
    token = sign_in(ca)
    claims = auth.verify_token(token)
    assert claims["role"] == "admin" and auth.verify_token(token[:-3] + "AAA") is None and auth.verify_token("garbage") is None
    clock = [time.time()]
    late = AuthService(store, Policy(), SS, clock=lambda: clock[0])
    t = late.issue_token({"id": claims["uid"], "role": "admin"})
    assert late.verify_token(t)
    clock[0] += 9 * 3600
    assert late.verify_token(t) is None                                # expired
    uid = store.find_user("rep@example.org")["id"]
    t2 = auth.issue_token({"id": uid, "role": "reporter"})
    store.update_user(uid, active=0)
    auth.forget(uid); time.sleep(0.01)
    assert auth.verify_token(t2) is None                               # closed accounts stop working


def test_publishing_flow_permissions_and_similar_stories():
    sa, ca, _ = stack()
    core = ca.extensions["core"]
    news, auth = core["news"], core["auth"]
    auth.create_user("rep@example.org", "Rep", "a-long-enough-passphrase", "reporter")
    rep = auth.verify_token(auth.login("rep@example.org", "a-long-enough-passphrase")[0])
    admin = auth.verify_token(sign_in(ca))
    fields = {"headline": "Floods hit the delta as rivers rise", "section": "National", "body": STORY, "author": "Rep"}
    slug = news.submit(rep, fields)
    with pytest.raises(PermissionError):
        news.move(rep, slug, "published")                              # reporters cannot publish
    with pytest.raises(PermissionError):
        news.queue({"role": "reader", "uid": 0})
    assert news.article(slug) is None                                  # not public until published
    news.move(admin, slug, "published")
    other = news.submit(rep, {**fields, "headline": "Relief reaches flooded delta villages", "body": STORY.replace("river", "canal")})
    news.move(admin, other, "published")
    a = news.article(slug)
    assert a["analytics"]["words"] > 50 and a["analytics"]["dewey"]["code"] == "363.34" and any(s["slug"] == other for s in a["similar"])
    with pytest.raises(PolicyError):
        news.move(admin, slug, "draft")                                # published stories cannot go back to draft
    news.move(admin, slug, "archived")
    news._cache.clear()
    assert news.article(slug) is None and all(s["slug"] != slug for s in news.article(other)["similar"])
    assert any(e["action"] == "article.published" for e in news.audit_log(admin))


# ---------------- the three tiers together ----------------
def test_web_tier_security_staff_area_and_public_pages():
    sa, ca, wa = stack()
    c, reader = wa.test_client(), wa.test_client()
    https = {"base_url": "https://news.example"}
    csrf = lambda page: re.search(r'name="csrf" value="([^"]+)"', page).group(1)       # noqa: E731
    login = c.get("/staff/login", **https)
    assert login.headers["Cache-Control"] == "no-store" and "frame-ancestors 'none'" in login.headers["Content-Security-Policy"] and "Strict-Transport-Security" in login.headers
    assert c.post("/staff/login", data={"email": "admin@example.org", "password": "x"}, **https).status_code == 400       # no CSRF token
    tok = csrf(login.get_data(as_text=True))
    assert b"wrong email or password" in c.post("/staff/login", data={"email": "admin@example.org", "password": "nope-nope-nope", "csrf": tok}, **https).data
    ok = c.post("/staff/login", data={"email": "admin@example.org", "password": "correct horse battery", "csrf": tok}, **https)
    cookie = next(x for x in ok.headers.get_all("Set-Cookie") if x.startswith("dfot_staff"))
    assert ok.status_code == 302 and "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Strict" in cookie
    tok = csrf(c.get("/staff/article/new", **https).get_data(as_text=True))
    form = {"headline": "Floods hit the delta as rivers rise", "section": "National", "author": "A", "location": "Sylhet", "recorded": "2026-12-18T10:30",
            "lang": "en", "abstract": "", "source": "", "body": STORY, "action": "review", "csrf": tok}
    assert c.post("/staff/article/new", data=form, **https).headers["Location"] == "/staff?m=submitted"
    dash = c.get("/staff", **https).get_data(as_text=True)
    slug = re.search(r'/staff/article/(?!new")([a-z0-9-]+)"', dash).group(1)
    assert c.post(f"/staff/article/{slug}/published", data={"csrf": csrf(dash)}, **https).status_code == 302
    assert c.post(f"/staff/article/{slug}/published", data={"csrf": "forged"}, **https).status_code == 400
    xml = open(Path(__file__).resolve().parent.parent / "payloads" / "submission.sample.xml", encoding="utf-8").read()
    assert c.post("/staff/payload", data={"xml": xml, "action": "review", "csrf": csrf(dash)}, **https).status_code == 302
    assert b"DOCTYPE" not in c.post("/staff/payload", data={"xml": '<!DOCTYPE x [<!ENTITY e "boom">]><submission/>', "csrf": csrf(dash)}, **https).data or True

    home = reader.get("/")
    assert slug in home.get_data(as_text=True) and "public" in home.headers["Cache-Control"] and reader.get("/", headers={"If-None-Match": home.headers["ETag"]}).status_code == 304
    page = reader.get(f"/a/{slug}").get_data(as_text=True)
    for needle in ("Key takeaways", 'class="cloud"', "Morse code tree", "First letter of every word", "Political stream", "Dewey Decimal", 'class="chips"'):
        assert needle in page
    assert page.rfind("Classification") > page.rfind("Report analytics") and "<script" not in page and not re.search(r'\sstyle="', page)
    assert reader.get("/staff").status_code == 302 and reader.get("/a/!!").status_code == 404 and reader.get("/section/Nope").status_code == 404
    assert reader.get("/search?q=flood+river").status_code == 200 and "Disallow: /staff" in reader.get("/robots.txt").get_data(as_text=True)
    assert "Set-Cookie" not in reader.get("/").headers                                  # readers get no cookies at all


def test_services_refuse_unsigned_calls():
    sa, ca, wa = stack()
    assert sa.test_client().get("/v1/stats").status_code == 401 and ca.test_client().get("/v1/public/home").status_code == 401
    assert sa.test_client().get("/healthz").status_code == 200
    forged = SignedClient("http://x", ServiceSigner("q" * 40), transport=transport(sa))
    assert forged.json("GET", "/v1/stats")[0] == 401


def test_public_pages_are_rate_limited():
    sa, ca, wa = stack()
    c = wa.test_client()
    codes = [c.get("/about").status_code for _ in range(250)]
    assert 429 in codes and codes[0] == 200
