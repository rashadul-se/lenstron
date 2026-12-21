"""The article as an XML document: this is the record that is encrypted and stored. Analytics are part of the document, so
reading a story never needs recalculation."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from dfot_common import xmlio


@dataclass
class Article:
    slug: str
    headline: str
    section: str
    body: str
    author: str = ""
    abstract: str = ""
    location: str = ""
    recorded: str = ""
    lang: str = "en"
    status: str = "review"
    published: str = ""
    source: str = ""
    analytics: dict = field(default_factory=dict)

    def paragraphs(self) -> list:
        return [p.strip() for p in re.split(r"\n\s*\n", self.body) if p.strip()]

    # ---- to XML ----
    def to_xml(self) -> str:
        root = ET.Element("article", {"slug": self.slug, "section": self.section, "status": self.status, "lang": self.lang, "version": "1"})
        ET.SubElement(root, "headline").text = self.headline
        ET.SubElement(root, "byline").text = self.author
        ET.SubElement(root, "dateline", {"location": self.location, "recorded": self.recorded})
        ET.SubElement(root, "published").text = self.published
        ET.SubElement(root, "abstract").text = self.abstract
        if self.source:
            ET.SubElement(root, "source").text = self.source
        body = ET.SubElement(root, "body")
        for p in self.paragraphs():
            ET.SubElement(body, "p").text = p
        if self.analytics:
            self._analytics_xml(ET.SubElement(root, "analytics"))
        return xmlio.dump(root)

    def _analytics_xml(self, node: ET.Element) -> None:
        a = self.analytics
        ET.SubElement(node, "words").text = str(a.get("words", 0))
        ET.SubElement(node, "readingMinutes").text = str(a.get("reading_minutes", 1))
        ET.SubElement(node, "summary").text = a.get("summary", "")
        tk = ET.SubElement(node, "takeaways")
        for t in a.get("takeaways", []):
            ET.SubElement(tk, "item").text = t
        kw = ET.SubElement(node, "keywords")
        for word, weight in a.get("keywords", []):
            ET.SubElement(kw, "keyword", {"weight": str(weight)}).text = word
        wc = ET.SubElement(node, "wordcloud")
        for word, count, size in a.get("wordcloud", []):
            ET.SubElement(wc, "word", {"count": str(count), "size": str(size)}).text = word
        m = a.get("morse") or {}
        mo = ET.SubElement(node, "morse", {"total": str(m.get("total", 0)), "unmapped": str(m.get("unmapped", 0)),
                                           "sequence": m.get("sequence", ""), "code": m.get("morse", "")})
        for ch, n in (m.get("counts") or {}).items():
            ET.SubElement(mo, "letter", {"char": ch, "count": str(n)})
        s = a.get("stream")
        if s:
            ld = s.get("loaded") or {}
            st = ET.SubElement(node, "stream", {"political": str(bool(s.get("political"))).lower(), "confidence": str(s.get("confidence", "Low")),
                                                "model": str(s.get("model", "")), "loaded": str(ld.get("score", 0)), "loadedLabel": str(ld.get("label", "Low"))})
            for name, pct in s.get("pct", {}).items():
                ET.SubElement(st, "bin", {"name": name}).text = str(pct)
            for cue in s.get("cues", []):
                ET.SubElement(st, "cue", {"side": cue["side"], "count": str(cue["count"])}).text = cue["term"]
        d = a.get("dewey")
        if d:
            ET.SubElement(node, "classification", {"scheme": "DDC", "code": d["code"]}).text = d["label"]

    # ---- from XML ----
    @classmethod
    def from_xml(cls, xml: str) -> "Article":
        r = xmlio.parse(xml)
        dl = r.find("dateline")
        art = cls(slug=r.get("slug", ""), section=r.get("section", ""), status=r.get("status", "review"), lang=r.get("lang", "en"),
                  headline=xmlio.text(r, "headline"), author=xmlio.text(r, "byline"), published=xmlio.text(r, "published"),
                  abstract=xmlio.text(r, "abstract"), source=xmlio.text(r, "source"),
                  location=(dl.get("location", "") if dl is not None else ""), recorded=(dl.get("recorded", "") if dl is not None else ""),
                  body="\n\n".join((p.text or "").strip() for p in r.findall("body/p")))
        node = r.find("analytics")
        if node is not None:
            art.analytics = cls._analytics_from(node)
        return art

    @staticmethod
    def _analytics_from(n: ET.Element) -> dict:
        def f(x, cast=float, default=0):
            try:
                return cast(x)
            except (TypeError, ValueError):
                return default
        a = {"words": f(xmlio.text(n, "words"), int), "reading_minutes": f(xmlio.text(n, "readingMinutes"), int, 1),
             "summary": xmlio.text(n, "summary"), "takeaways": [(i.text or "").strip() for i in n.findall("takeaways/item")],
             "keywords": [[(k.text or "").strip(), f(k.get("weight"))] for k in n.findall("keywords/keyword")],
             "wordcloud": [[(w.text or "").strip(), f(w.get("count"), int), f(w.get("size"), int, 1)] for w in n.findall("wordcloud/word")]}
        mo = n.find("morse")
        if mo is not None:
            a["morse"] = {"total": f(mo.get("total"), int), "unmapped": f(mo.get("unmapped"), int), "sequence": mo.get("sequence", ""),
                          "morse": mo.get("code", ""), "counts": {l.get("char", ""): f(l.get("count"), int) for l in mo.findall("letter")}}
        st = n.find("stream")
        if st is not None:
            a["stream"] = {"political": st.get("political") == "true", "confidence": st.get("confidence", "Low"), "model": st.get("model", ""),
                           "loaded": {"score": f(st.get("loaded"), int), "label": st.get("loadedLabel", "Low")},
                           "pct": {b.get("name", ""): f(b.text, int) for b in st.findall("bin")},
                           "cues": [{"term": (c.text or "").strip(), "side": c.get("side", ""), "count": f(c.get("count"), int)} for c in st.findall("cue")]}
        cl = n.find("classification")
        if cl is not None:
            a["dewey"] = {"code": cl.get("code", ""), "label": (cl.text or "").strip()}
        return a

    def to_public(self) -> dict:
        return {"slug": self.slug, "headline": self.headline, "section": self.section, "author": self.author, "abstract": self.abstract,
                "location": self.location, "recorded": self.recorded, "lang": self.lang, "published": self.published, "source": self.source,
                "paragraphs": self.paragraphs(), "analytics": self.analytics}


def parse_submission(xml: str) -> dict:
    """Reads the <submission> payload a reporter or an integration sends to the newsroom."""
    r = xmlio.parse(xml)
    if r.tag != "submission":
        raise xmlio.XmlError("the root element must be <submission>")
    paras = [(p.text or "").strip() for p in r.findall("body/p")]
    body = "\n\n".join(p for p in paras if p) if paras else xmlio.text(r, "body")
    return {"headline": xmlio.text(r, "headline"), "section": xmlio.text(r, "section"), "author": xmlio.text(r, "author"),
            "abstract": xmlio.text(r, "abstract"), "location": xmlio.text(r, "location"), "recorded": xmlio.text(r, "recorded"),
            "lang": xmlio.text(r, "lang") or "en", "source": xmlio.text(r, "source"), "body": body}
