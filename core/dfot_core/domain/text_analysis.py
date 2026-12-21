"""Plain-Python text analytics: word count, keywords, word cloud, extractive summary and key takeaways."""
from __future__ import annotations

import math
import re
from collections import Counter

# A letter is anything Python calls a letter, plus the whole Devanagari, Bengali and Arabic blocks: their vowel signs and
# joining marks are not "letters" to Python, so without this a Bangla word would be split into pieces.
_LETTER = r"(?:[^\W\d_]|[\u0900-\u097f\u0980-\u09ff\u0600-\u06ff\u200c\u200d])"
WORD = re.compile(rf"{_LETTER}+(?:['\u2019]{_LETTER}+)?|\d+", re.UNICODE)
SENTENCE = re.compile(r"(?<=[.!?\u0964])\s+")
STOP = frozenset("""a about above after again against all also am an and any are as at be because been before being below between both
but by can could did do does doing down during each few for from further had has have having he her here hers him his how i if in into
is it its just me more most my no nor not now of off on once only or other our out over own said same say says she should so some such
than that the their them then there these they this those through to too under until up us very was we were what when where which
while who whom why will with would you your yours""".split())


class TextAnalyzer:
    WORDS_PER_MINUTE = 230

    def words(self, text: str) -> list:
        return WORD.findall(text)

    def count(self, text: str) -> int:
        return len(self.words(text))

    def reading_minutes(self, text: str) -> int:
        return max(1, math.ceil(self.count(text) / self.WORDS_PER_MINUTE))

    def _content(self, text: str) -> list:
        return [w.lower() for w in self.words(text) if len(w) > 2 and w.lower() not in STOP and not w.isdigit()]

    def keywords(self, text: str, k: int = 10) -> list:
        """Single words and two-word phrases ranked by how often they occur; weight is relative to the top one (0 to 1)."""
        toks = self._content(text)
        score = Counter(toks)
        pairs = Counter(f"{a} {b}" for a, b in zip(toks, toks[1:]))
        for phrase, n in pairs.items():
            if n >= 2:
                score[phrase] = n * 1.6
                for w in phrase.split():
                    score[w] = max(0.0, score[w] - n * 0.6)       # a phrase replaces some of its parts
        ranked = [(w, s) for w, s in score.most_common(k * 2) if s > 0][:k]
        top = ranked[0][1] if ranked else 1
        return [(w, round(s / top, 3)) for w, s in ranked]

    def wordcloud(self, text: str, k: int = 40) -> list:
        """(word, count, size 1-6), alphabetical so the cloud is stable between visits."""
        counts = Counter(self._content(text)).most_common(k)
        if not counts:
            return []
        top, low = counts[0][1], counts[-1][1]
        span = max(1, top - low)
        return sorted(((w, n, 1 + round(5 * (n - low) / span)) for w, n in counts), key=lambda t: t[0])

    def sentences(self, text: str) -> list:
        parts = [re.sub(r"\s+", " ", s).strip() for s in SENTENCE.split(text.replace("\n", " "))]
        return [s for s in parts if len(s) >= 25]

    def _ranked(self, text: str, title: str) -> list:
        sents = self.sentences(text)
        freq = Counter(self._content(text))
        head = set(self._content(title))
        scored = []
        for i, s in enumerate(sents):
            toks = self._content(s)
            if not toks:
                continue
            body = sum(freq[w] for w in set(toks)) / (len(toks) + 5) ** 0.6
            scored.append((body + 2.0 * len(head & set(toks)) + (1.5 if i == 0 else 0.0), i, s))
        return sorted(scored, reverse=True)

    @staticmethod
    def _trim(s: str, limit: int = 190) -> str:
        return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"

    def summary(self, text: str, title: str = "", n: int = 2) -> str:
        chosen = sorted(self._ranked(text, title)[:n], key=lambda t: t[1])
        return " ".join(s for _, _, s in chosen)

    def takeaways(self, text: str, title: str = "", n: int = 5) -> list:
        ranked = self._ranked(text, title)
        lead = {i for _, i, _ in ranked[:2]}                      # the summary already covers these
        pool = [t for t in ranked if t[1] not in lead] or ranked
        return [self._trim(s) for _, _, s in sorted(pool[:n], key=lambda t: t[1])]

    def analyze(self, title: str, body: str) -> dict:
        text = f"{title}. {body}"
        return {"words": self.count(body), "reading_minutes": self.reading_minutes(body), "summary": self.summary(body, title),
                "takeaways": self.takeaways(body, title), "keywords": self.keywords(text), "wordcloud": self.wordcloud(body)}
