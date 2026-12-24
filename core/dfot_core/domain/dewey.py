"""Dewey Decimal Classification suggestions from keyword rules. Codes are suggestions for a cataloguer to confirm."""
from __future__ import annotations

import re

DDC_RULES = (   # (class, label, keywords) - specific classes first; words of 5+ letters also match their endings
    ("796.358", "Cricket", ("cricket", "wicket", "batsman", "bowler", "innings")),
    ("796.334", "Association football", ("football", "footballer", "striker", "fifa", "goalkeeper")),
    ("796", "Sports and recreation", ("tournament", "olympic", "athlete", "medal", "championship", "coach")),
    ("363.34", "Natural disasters", ("flood", "cyclone", "earthquake", "landslide", "tornado", "drought", "tsunami")),
    ("363.738", "Climate change and environment", ("climate", "emissions", "carbon", "warming", "biodiversity", "pollution")),
    ("614.4", "Epidemics and public health", ("outbreak", "epidemic", "pandemic", "vaccine", "dengue")),
    ("610", "Medicine and health", ("hospital", "doctor", "patient", "medical", "disease", "clinic", "health")),
    ("324", "Elections", ("election", "ballot", "voter", "campaign", "candidate")),
    ("327", "International relations", ("diplomat", "treaty", "embassy", "sanctions", "summit")),
    ("320", "Political science", ("parliament", "government", "minister", "opposition", "cabinet", "policy")),
    ("355", "Military affairs", ("army", "military", "troops", "defence", "navy")),
    ("340", "Law", ("court", "verdict", "judge", "lawsuit", "legislation", "tribunal")),
    ("364", "Crime and criminology", ("police", "arrest", "murder", "crime", "robbery")),
    ("332", "Finance and banking", ("bank", "inflation", "stock", "currency", "dollar", "remittance", "loan")),
    ("338", "Industry and production", ("factory", "garment", "export", "manufacturing", "industry")),
    ("330", "Economics", ("economy", "gdp", "budget", "trade", "prices", "market")),
    ("370", "Education", ("school", "university", "student", "teacher", "exam", "curriculum")),
    ("333.79", "Energy", ("electricity", "power plant", "solar", "grid", "energy", "fuel")),
    ("388", "Transportation", ("traffic", "metro", "bridge", "highway", "airport", "train", "ferry")),
    ("630", "Agriculture", ("farmer", "crop", "harvest", "paddy", "irrigation", "fertiliser")),
    ("006.3", "Artificial intelligence", ("artificial intelligence", "machine learning", "chatbot")),
    ("004", "Computer science", ("software", "internet", "cyber", "algorithm", "startup", "digital")),
    ("780", "Music", ("concert", "album", "singer", "song", "band")),
    ("791.43", "Motion pictures", ("film", "movie", "cinema", "actor", "director")),
    ("800", "Literature", ("novel", "poet", "poem", "literary", "author")),
    ("700", "Arts", ("exhibition", "gallery", "painting", "museum", "theatre", "artist", "festival")),
    ("297", "Islam", ("mosque", "ramadan", "hajj", "imam")),
    ("294", "Hinduism and Indic religions", ("temple", "puja", "durga", "diwali")),
    ("362", "Social welfare", ("poverty", "refugee", "welfare", "orphan", "charity", "relief")),
    ("070", "Journalism and news media", ("journalist", "press freedom", "newspaper", "media house")),
    ("954.92", "Bangladesh: history and geography", ("liberation war", "language movement", "independence day", "1971")),
)
DDC_BY_SECTION = {"National": ("320", "Political science"), "Hitchcock and Frankenstein's Globe": ("320", "Political science"), "World": ("327", "International relations"), "Business": ("330", "Economics"),
                  "Sports": ("796", "Sports and recreation"), "Tech": ("004", "Computer science"), "Culture": ("700", "Arts"),
                  "Opinion": ("070.4", "Journalism")}


class Dewey:
    def __init__(self):
        self._rules = [(c, lab, re.compile("|".join(r"\b" + re.escape(k) + (r"\w*" if len(k) >= 5 else r"\b") for k in ks), re.I))
                       for c, lab, ks in DDC_RULES]

    def classify(self, title: str, summary: str, body: str, section: str = "") -> tuple:
        best, top = None, 1                                   # needs at least two weighted keyword hits
        for code, label, rx in self._rules:
            distinct = lambda text: len({w.lower() for w in rx.findall(text)})   # noqa: E731
            n = 3 * distinct(title) + 2 * distinct(summary) + distinct(body)
            if n > top:
                best, top = (code, label), n
        return best or DDC_BY_SECTION.get(section, ("070", "Journalism and news media"))
