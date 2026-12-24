"""The newsroom's business logic. Callers pass an `actor` (who is asking) and the service decides what is allowed."""
from __future__ import annotations

from datetime import datetime, timezone

from dfot_common.cache import TTLCache
from dfot_common.xmlio import XmlError

from .domain.article import Article, parse_submission
from .domain.dewey import Dewey
from .domain.lean import LeanModel
from .domain.morse import MorseAcrostic
from .domain.policy import Policy, PolicyError
from .domain.text_analysis import TextAnalyzer
from .domain.vectorizer import Vectorizer


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class NewsService:
    def __init__(self, store, policy: Policy | None = None, lean_lexicon: str = ""):
        self._store, self._policy = store, policy or Policy()
        self._text, self._morse, self._vec, self._dewey = TextAnalyzer(), MorseAcrostic(), Vectorizer(), Dewey()
        self._lean = LeanModel(lean_lexicon)
        self._cache = TTLCache(max_items=4096, ttl=30)

    # ---------- rules ----------
    def _require(self, actor: dict, permission: str) -> None:
        if not actor or not self._policy.can(actor.get("role", ""), permission):
            raise PermissionError("you do not have permission to do that")

    def analyse_preview(self, headline: str, abstract: str, body: str, section: str) -> dict:
        """The Dewey class, political stream and Morse summary a text would get when published, for the editors' review."""
        art = Article(slug="preview", headline=headline, section=self._policy.section_name(section), body=body, author="", abstract=abstract, location="", recorded="",
                      lang="en", source="", status="draft")
        return self._analyse(art)

    def _analyse(self, art: Article) -> dict:
        base = self._text.analyze(art.headline, art.body)
        dewey = self._dewey.classify(art.headline, art.abstract or base["summary"], art.body, art.section)
        stream = None
        if art.lang == "en":
            est = self._lean.estimate(f"{art.headline}. {art.abstract}. {art.body}", art.section)
            stream = {k: est[k] for k in ("political", "pct", "confidence", "model", "loaded", "cues")}
        return {**base, "morse": self._morse.analyze(art.body), "stream": stream, "dewey": {"code": dewey[0], "label": dewey[1]}}

    def _vector(self, art: Article) -> bytes:
        return Vectorizer.pack(self._vec.embed_article(art.headline, art.abstract, art.body))

    def _save(self, art: Article, words: int | None = None) -> None:
        self._store.put_article(art.slug, section=art.section, status=art.status, published_at=art.published or None,
                                words=words if words is not None else self._text.count(art.body), xml=art.to_xml(),
                                head={"title": art.headline, "summary": art.abstract or "", "author": art.author}, vector=self._vector(art))

    # ---------- reporters and editors ----------
    def submit(self, actor: dict, fields: dict, draft: bool = False) -> str:
        self._require(actor, "submit")
        clean = self._policy.check_submission(fields)
        art = Article(slug=self._policy.slugify(clean["headline"]), headline=clean["headline"], section=clean["section"], body=clean["body"],
                      author=clean["author"], abstract=clean["abstract"], location=clean["location"], recorded=clean.get("recorded", ""),
                      lang=clean["lang"], source=str(fields.get("source", ""))[:300], status="draft" if draft else "review")
        self._save(art)
        self._store.audit(actor["uid"], "article.submit", art.slug, True)
        self._cache.clear()
        return art.slug

    def submit_xml(self, actor: dict, xml: str, draft: bool = False) -> str:
        try:
            return self.submit(actor, parse_submission(xml), draft)
        except XmlError as e:
            raise PolicyError(str(e)) from e

    def move(self, actor: dict, slug: str, target: str) -> str:
        """Moves a story along draft -> review -> published -> archived. Publishing runs the analysis and stamps the time."""
        self._require(actor, {"published": "publish", "archived": "archive"}.get(target, "submit"))
        rec = self._store.get_article(slug)
        if not rec:
            raise PolicyError("story not found")
        art = Article.from_xml(rec["xml"])
        if not self._policy.can_move(art.status, target):
            raise PolicyError(f"a {art.status} story cannot move to {target}")
        art.status = target
        if target == "published":
            art.published = _now()
            art.analytics = self._analyse(art)
        self._save(art, art.analytics.get("words") if art.analytics else None)
        self._store.audit(actor["uid"], f"article.{target}", slug, True)
        self._cache.clear()
        return art.status

    def queue(self, actor: dict) -> list:
        self._require(actor, "queue")
        return self._store.list_articles(("draft", "review"), None, 100, 0)["items"]

    def staff_article(self, actor: dict, slug: str) -> dict | None:
        self._require(actor, "queue")
        rec = self._store.get_article(slug)
        if not rec:
            return None
        art = Article.from_xml(rec["xml"])
        return {**art.to_public(), "status": art.status, "xml": rec["xml"]}

    # ---------- the public newspaper ----------
    def home(self) -> dict:
        def build():
            latest = self._store.list_articles(("published",), None, 12, 0)["items"]
            sections = {s: self._store.list_articles(("published",), s, 4, 0)["items"] for s in self._policy.sections}
            return {"latest": latest, "sections": {k: v for k, v in sections.items() if v}}
        return self._cache.get_or_set("home", build)

    def section(self, name: str, page: int = 1) -> dict | None:
        name = self._policy.section_name(name)
        if name not in self._policy.sections:
            return None
        page = max(1, min(page, 500))
        return self._cache.get_or_set(f"sec:{name}:{page}", lambda: {
            "name": name, "page": page, **self._store.list_articles(("published",), name, 20, (page - 1) * 20)})

    def article(self, slug: str) -> dict | None:
        def build():
            rec = self._store.get_article(slug)
            if not rec or rec["status"] != "published":
                return None
            art = Article.from_xml(rec["xml"])
            art.section = self._policy.section_name(art.section)
            vec = self._vec.embed_article(art.headline, art.abstract, art.body)
            similar = self._store.similar(Vectorizer.to_wire(vec), 5, slug)
            return {**art.to_public(), "similar": [s for s in similar if s["score"] > 0.05]}
        return self._cache.get_or_set(f"art:{slug}", build, ttl=120)

    def search(self, query: str) -> list:
        q = query.strip()[:200]
        if len(q) < 2:
            return []
        return self._cache.get_or_set(f"q:{q.lower()}", lambda: self._store.similar(Vectorizer.to_wire(self._vec.embed(q)), 10, None), ttl=60)

    # ---------- administration ----------
    def stats(self, actor: dict) -> dict:
        self._require(actor, "stats")
        return self._store.stats()

    def audit_log(self, actor: dict, limit: int = 100) -> list:
        self._require(actor, "audit")
        return self._store.audit_recent(limit)
