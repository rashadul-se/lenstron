"""Investigate from a real input prompt: the reporter types a claim, question or topic (and optionally an https address to read).

What it does, with no outside AI service and nothing sent anywhere except the one page you name:
  1. reads the prompt (and the page, using the same safe fetcher as URL import),
  2. picks out the checkable claims (numbers, quotes, attributions, named people, absolutes, allegations),
  3. writes the questions a fact-checker would ask for each claim and the kind of evidence that would settle it,
  4. measures the wording (loaded language, stress, sentiment) and lists legal flags,
  5. finds related stories already in the archive.
It does NOT decide what is true. It tells you what to check, and the results can be added to the report as evidence cards."""
from __future__ import annotations

import re

from .domain.lean import LeanModel
from .domain.policy import PolicyError
from .domain.reportdoc import blank_card
from .domain.risk import ALLEGATION, RiskScorer
from .domain.text_analysis import TextAnalyzer
from .extras import Page, fetch

ATTRIBUTION = re.compile(r"\b(said|says|told|according to|claimed|claims|alleged|alleges|reported|announced|confirmed|denied|admitted|stated)\b", re.I)
NUMBER = re.compile(r"\b\d[\d,.]*\s?(?:%|percent|million|billion|crore|lakh|thousand|people|killed|dead|taka|tk|usd|\$)?", re.I)
QUOTE = re.compile(r"[\"\u201c][^\"\u201d]{12,}[\"\u201d]")
NAME = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b")
ABSOLUTE = re.compile(r"\b(always|never|everyone|nobody|all|none|every|no one|proven|undeniable|obviously)\b", re.I)
EMAIL_OR_ID = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\b\d{10,17}\b")
MINOR = re.compile(r"\b(child|children|minor|juvenile|schoolgirl|schoolboy|teenager|aged (?:\d|1[0-7])\b|(?:\d|1[0-7])-year-old)", re.I)
COURT = re.compile(r"\b(court|trial|bail|verdict|judge|charged|arrested|remand|sub judice|tribunal)\b", re.I)
COPY = re.compile(r"(copyright|all rights reserved|©)", re.I)

# what kind of evidence settles which kind of claim
NEEDS = {"number": ("Data or statistics", "Which official dataset or document gives this figure, for which date and place?"),
         "quote": ("Interview or witness", "Is there a recording or note, and did the person confirm the exact words?"),
         "attribution": ("Official statement", "Where was this said, and can the speaker or office confirm it in writing?"),
         "allegation": ("Legal filing", "Is there a court record, complaint or official finding, and was the accused offered a right of reply?"),
         "name": ("Official record or document", "Is the person's role and identity confirmed by a record, and is naming them necessary?"),
         "absolute": ("Academic study", "Can one counter-example disprove it? Soften it or show the evidence for 'always' or 'never'.")}


class Investigator:
    def __init__(self, news, lean_lexicon: str = ""):
        self._news, self._text = news, TextAnalyzer()
        self._lean = LeanModel(lean_lexicon)
        self._risk = RiskScorer(self._lean)

    def _claims(self, text: str) -> list:
        out = []
        for s in self._text.sentences(text)[:60]:
            tags = [t for t, hit in (("number", NUMBER.search(s) and re.search(r"\d", s)), ("quote", QUOTE.search(s)), ("attribution", ATTRIBUTION.search(s)),
                                     ("allegation", any(w in ALLEGATION for w in re.findall(r"[a-z]+", s.lower()))), ("name", NAME.search(s)),
                                     ("absolute", ABSOLUTE.search(s))) if hit]
            if tags:
                out.append({"text": s[:400], "tags": tags, "weight": len(tags) + (2 if "allegation" in tags else 0)})
        out.sort(key=lambda c: -c["weight"])
        return out[:12]

    @staticmethod
    def _questions(claim: dict) -> list:
        qs = ["Who says so, and how do they know?", "What is the original source, not a repeat of someone else's report?"]
        qs += [NEEDS[t][1] for t in claim["tags"] if t in NEEDS]
        return list(dict.fromkeys(qs))[:5]

    @staticmethod
    def _legal(text: str) -> list:
        flags = []
        if any(w in ALLEGATION for w in re.findall(r"[a-z]+", text.lower())) and NAME.search(text):
            flags.append(("Defamation", "Allegations near named people: keep to what documents show, label allegations as allegations, offer a right of reply."))
        if MINOR.search(text):
            flags.append(("Minors", "A child may be identifiable: check the rules on naming or showing minors and victims."))
        if COURT.search(text):
            flags.append(("Contempt (sub judice)", "Court or arrest wording: avoid prejudging a case that is before a court."))
        if EMAIL_OR_ID.search(text):
            flags.append(("Privacy", "Emails or long ID-like numbers appear: remove personal data unless it is essential and lawful."))
        if COPY.search(text) or len(QUOTE.findall(text)) >= 4:
            flags.append(("Copyright", "Several quotations or a copyright notice: confirm permission or keep quotes short and credited."))
        return flags

    def run(self, prompt: str, url: str = "") -> dict:
        prompt, url = (prompt or "").strip(), (url or "").strip()
        if len(prompt) < 8:
            raise PolicyError("type what you want to investigate (at least 8 characters)")
        if len(prompt) > 8000:
            raise PolicyError("the prompt is too long (limit 8,000 characters)")
        page, text = None, prompt
        if url:
            p = Page()
            p.feed(fetch(url))
            body, _ = p.result(url)
            page = {"title": (p.meta.get("og:title") or p.meta.get("h1") or p.meta.get("title") or "")[:160], "url": url, "words": self._text.count(body)}
            text = f"{prompt}\n\n{body[:30_000]}"
        claims = self._claims(text)
        for c in claims:
            c["questions"] = self._questions(c)
            c["card"] = {**blank_card(), "title": c["text"][:100], "category": NEEDS[next((t for t in ("allegation", "number", "quote", "attribution", "name", "absolute") if t in c["tags"]))][0],
                         "url": url, "evidence": f"To verify: {c['text'][:300]}"}
        lean = self._lean.estimate(text)
        stress, stress_note = self._risk.stress(text)
        senti, senti_note = self._risk.sentiment(text)
        similar = [h for h in self._news.search(prompt[:200]) if h.get("score", 0) > 0.1][:5]
        return {"prompt": prompt, "page": page, "claims": claims, "language": {"loaded": lean["loaded"], "cues": lean["cues"][:6], "stress": stress,
                "stress_note": stress_note, "sentiment": senti, "sentiment_note": senti_note}, "legal": [{"area": a, "note": n} for a, n in self._legal(text)],
                "similar": similar, "limits": "Rule-based: it points to what must be checked. It cannot tell you what is true."}
