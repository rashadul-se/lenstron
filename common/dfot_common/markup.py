"""A small, safe formatting language for the report text box (no scripts, no raw HTML).

    # Heading   ## Subheading   - bullet   1. numbered   > quote   ---  rule   **bold**   *italic*   `code`   [text](https://link)

Everything is escaped first, so the output can be shown as-is. `to_plain` strips the marks for the published article."""
from __future__ import annotations

import html
import re

_LINK = re.compile(r"\[([^\]\n]{1,200})\]\((https?://[^\s)]{1,500})\)")
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_ITAL = re.compile(r"(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![*\w])")
_CODE = re.compile(r"`([^`\n]{1,200})`")
_HEAD = re.compile(r"^(#{1,3})\s+(.*)$")
_ULI = re.compile(r"^[-*•]\s+(.*)$")
_OLI = re.compile(r"^\d{1,3}[.)]\s+(.*)$")


def _inline(raw: str) -> str:
    s, stash = html.escape(raw.replace("\x00", ""), quote=True), []

    def keep(markup: str) -> str:
        stash.append(markup)
        return f"\x00{len(stash) - 1}\x00"
    s = _CODE.sub(lambda m: keep(f"<code>{m.group(1)}</code>"), s)
    s = _LINK.sub(lambda m: keep(f'<a href="{m.group(2)}" rel="noopener noreferrer nofollow" target="_blank">{m.group(1)}</a>'), s)
    s = _BOLD.sub(r"<strong>\1</strong>", s)
    s = _ITAL.sub(r"<em>\1</em>", s)
    return re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], s)


def render_html(text: str) -> str:
    out, para, items, kind, quote = [], [], [], "", []

    def flush():
        nonlocal para, items, kind, quote
        if para:
            out.append("<p>" + "<br>".join(_inline(p) for p in para) + "</p>")
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{kind}>")
        if quote:
            out.append("<blockquote><p>" + "<br>".join(_inline(q) for q in quote) + "</p></blockquote>")
        para, items, kind, quote = [], [], "", []

    for line in (text or "").replace("\r\n", "\n").split("\n"):
        line = line.rstrip()
        if not line.strip():
            flush(); continue
        if m := _HEAD.match(line):
            flush(); level = len(m.group(1)) + 2
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>"); continue
        if line.strip() == "---":
            flush(); out.append("<hr>"); continue
        if line.startswith(">"):
            if para or items:
                flush()
            quote.append(line[1:].strip()); continue
        u, o = _ULI.match(line), _OLI.match(line)
        if u or o:
            want = "ul" if u else "ol"
            if para or quote or (items and kind != want):
                flush()
            kind = want; items.append((u or o).group(1)); continue
        if items or quote:
            flush()
        para.append(line)
    flush()
    return "\n".join(out)


def to_plain(text: str) -> str:
    """Paragraphs separated by blank lines, with the marks removed (the article body is plain paragraphs)."""
    paras = []
    for block in re.split(r"\n\s*\n", (text or "").replace("\r\n", "\n")):
        for line in block.split("\n"):
            line = line.strip()
            if not line or line == "---":
                continue
            line = _HEAD.sub(r"\2", line)
            line = re.sub(r"^>\s?", "", line)
            line = _ULI.sub(lambda m: "\u2013 " + m.group(1), line)
            line = _LINK.sub(r"\1 (\2)", line)
            line = _CODE.sub(r"\1", line)
            line = _BOLD.sub(r"\1", line)
            line = _ITAL.sub(r"\1", line)
            paras.append(line)
    return "\n\n".join(paras)
