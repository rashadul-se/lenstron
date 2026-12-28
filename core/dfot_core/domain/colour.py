"""Reading the colour of a photograph, and what the colours usually suggest.

The photo is shrunk, every pixel is put into a named colour family (red, orange, yellow, green, cyan, blue, purple, pink, brown, black, white, grey),
and the shares are turned into: a palette, a tone (dark or bright, muted or vivid), a warm or cool lean, a harmony pattern (analogous, complementary or
mixed) and a one-line caption that pairs the pattern with the common associations of its leading colours.

Colour meanings are associations, not facts: they differ between cultures and contexts. The caption is a starting point for the reporter to edit."""
from __future__ import annotations

import colorsys
from collections import Counter

MEANING = {"red": ("urgency, danger, energy", "alarm"), "orange": ("warmth, activity, appeal", "activity"), "yellow": ("attention, optimism, caution", "caution"),
           "green": ("nature, calm, safety, growth", "calm"), "cyan": ("clarity, water, coolness", "clarity"), "blue": ("trust, calm, authority, sadness", "composure"),
           "purple": ("power, ritual, mystery", "ceremony"), "pink": ("care, softness, youth", "tenderness"), "brown": ("earth, stability, age", "groundedness"),
           "black": ("gravity, mourning, authority", "gravity"), "white": ("clarity, openness, sterility", "openness"), "grey": ("neutrality, industry, uncertainty", "neutrality")}
WARM, COOL = {"red", "orange", "yellow", "pink", "brown"}, {"green", "cyan", "blue", "purple"}
HUE = {"red": 0, "orange": 28, "yellow": 52, "green": 120, "cyan": 185, "blue": 225, "purple": 275, "pink": 325}


def family(r: int, g: int, b: int) -> str:
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    h *= 360
    if v < 0.18:
        return "black"
    if s < 0.12:
        return "white" if v > 0.85 else "grey"
    if 12 <= h < 48 and v < 0.55 and s > 0.25:
        return "brown"
    for limit, name in ((15, "red"), (40, "orange"), (65, "yellow"), (165, "green"), (200, "cyan"), (255, "blue"), (295, "purple"), (345, "pink")):
        if h < limit:
            return name
    return "red"


def analyse(pixels: list) -> dict:
    """pixels: [(r, g, b), ...] from a small copy of the photo. Returns the palette, tone, lean, harmony and a caption."""
    n = len(pixels)
    if not n:
        return {"palette": [], "tone": "", "lean": "", "harmony": "", "caption": "No colours could be read."}
    bins, sums, sat, val = Counter(), {}, 0.0, 0.0
    for r, g, b in pixels:
        f = family(r, g, b)
        bins[f] += 1
        s = sums.setdefault(f, [0, 0, 0]); s[0] += r; s[1] += g; s[2] += b
        _, ss, vv = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        sat += ss; val += vv
    palette = [{"name": f, "share": round(100 * c / n, 1), "hex": "#%02x%02x%02x" % tuple(round(x / c) for x in sums[f]), "meaning": MEANING[f][0]} for f, c in bins.most_common(4)]
    avg_v, avg_s = val / n, sat / n
    tone = ("dark, low-key" if avg_v < 0.35 else "bright, high-key" if avg_v > 0.65 else "mid-tone") + (", muted" if avg_s < 0.2 else ", vivid" if avg_s > 0.5 else "")
    warm, cool = sum(c for f, c in bins.items() if f in WARM), sum(c for f, c in bins.items() if f in COOL)
    lean = "warm" if warm > 1.4 * cool else "cool" if cool > 1.4 * warm else "balanced"
    hues = [(p["name"]) for p in palette if p["name"] in HUE][:2]
    if len(hues) == 2:
        gap = abs(HUE[hues[0]] - HUE[hues[1]]); gap = min(gap, 360 - gap)
        harmony = "analogous (neighbouring colours: calm, cohesive)" if gap <= 70 else "complementary (opposing colours: tension, emphasis)" if gap >= 140 else "mixed"
    else:
        harmony = "monochrome-led (one colour family dominates)" if len(palette) <= 2 else "neutral-led"
    lead = palette[:2]
    words = " and ".join(p["name"] for p in lead)
    mood = "; ".join(MEANING[p["name"]][0].split(",")[0] for p in lead)
    caption = f"A {tone} scene led by {words}, {lean} overall, {harmony.split(' (')[0]}: it tends to read as {mood}."
    return {"palette": palette, "tone": tone, "lean": lean, "harmony": harmony, "caption": caption, "avg_brightness": round(avg_v, 2), "avg_saturation": round(avg_s, 2)}
