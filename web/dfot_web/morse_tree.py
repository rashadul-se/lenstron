"""Draws the Morse binary tree: 'start', then dot (left, dotted lines) and dash (right, dashed lines), five levels deep. Each
circle is shaded by how many words of the story start with that letter or digit."""
from __future__ import annotations

from dfot_common.morse_table import BY_CODE, MAX_DEPTH

W, H, TOP, LEVEL = 1040, 330, 62, 50
BLUE = (37, 99, 235)


def _x(code: str, step: float) -> float:
    if len(code) == MAX_DEPTH:
        return 20 + (int(code.replace(".", "0").replace("-", "1"), 2) + 0.5) * step
    return (_x(code + ".", step) + _x(code + "-", step)) / 2


def _fill(n: int, peak: int) -> tuple:
    t = (n / peak) if peak else 0
    colour = tuple(round(255 + (c - 255) * t) for c in BLUE)
    return "#%02x%02x%02x" % colour, ("#ffffff" if t > 0.55 else "#111111")


def render(counts: dict) -> str:
    peak = max(counts.values(), default=0)
    step = (W - 40) / 2 ** MAX_DEPTH
    codes = [""]
    for d in range(1, MAX_DEPTH + 1):
        codes += [format(i, f"0{d}b").replace("0", ".").replace("1", "-") for i in range(2 ** d)]
    pos = {c: (_x(c, step), TOP + len(c) * LEVEL) for c in codes}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="Morse code tree shaded by the first letters of the words in this story">',
           '<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L10 5L0 10z" fill="#555"/></marker></defs>',
           f'<text x="{W * 0.2:.0f}" y="22" text-anchor="middle" font-size="15" font-style="italic" fill="currentColor">Dot</text>',
           f'<line x1="{W * 0.2 + 30:.0f}" y1="18" x2="{W * 0.2 - 85:.0f}" y2="18" stroke="#555" stroke-width="1.6" stroke-dasharray="2 4" marker-end="url(#ah)"/>',
           f'<text x="{W * 0.8:.0f}" y="22" text-anchor="middle" font-size="15" font-style="italic" fill="currentColor">Dash</text>',
           f'<line x1="{W * 0.8 - 30:.0f}" y1="18" x2="{W * 0.8 + 85:.0f}" y2="18" stroke="#555" stroke-width="1.6" stroke-dasharray="8 4" marker-end="url(#ah)"/>']
    for c in codes:                                           # lines first, so circles sit on top of them
        if len(c) < MAX_DEPTH:
            (x1, y1) = pos[c]
            for sign, dash in ((".", "2 4"), ("-", "8 4")):
                (x2, y2) = pos[c + sign]
                out.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#777" stroke-width="1.3" stroke-dasharray="{dash}"/>')
    for c in codes:
        x, y = pos[c]
        if c == "":
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="24" fill="#fff" stroke="#111" stroke-width="2"/>'
                       f'<text x="{x:.1f}" y="{y + 5:.1f}" text-anchor="middle" font-size="15" fill="#111">start</text>')
            continue
        ch = BY_CODE.get(c, "")
        n = counts.get(ch, 0) if ch else 0
        r, size = (9, 10) if len(c) == MAX_DEPTH else (12, 13)
        fill, ink = _fill(n, peak) if ch else ("#eeeeee", "#111111")
        title = f"<title>{ch} ({c}): {n} word{'s' if n != 1 else ''} start with it</title>" if ch else ""
        out.append(f'<g>{title}<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{"#444" if ch else "#bbb"}" stroke-width="1.1"/>'
                   f'<text x="{x:.1f}" y="{y + size / 3:.1f}" text-anchor="middle" font-size="{size}" fill="{ink}">{ch}</text></g>')
    out.append("</svg>")
    return "".join(out)
