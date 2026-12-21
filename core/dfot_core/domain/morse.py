"""The Morse view of an article: the first letter of every word, as an acrostic, with how often each letter starts a word."""
from __future__ import annotations

from collections import Counter

from dfot_common.morse_table import MORSE

from .text_analysis import WORD


class MorseAcrostic:
    SAMPLE = 48

    def analyze(self, text: str) -> dict:
        letters = [w[0].upper() for w in WORD.findall(text)]
        known = [c for c in letters if c in MORSE]
        counts = Counter(known)
        return {"sequence": "".join(letters)[:200], "total": len(letters), "unmapped": len(letters) - len(known),
                "counts": dict(sorted(counts.items())), "morse": " ".join(MORSE[c] for c in known[: self.SAMPLE])}
