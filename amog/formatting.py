"""Turning the markdown the model writes into something to show: bullets instead of *, bold instead of **, and so on.

This is the desktop window's copy of the rules. The web page has the same ones in JavaScript, in amog/pages/chat.html,
and tests/test_pages.py fails if the two ever give different results.
"""

import re
from urllib.parse import urlsplit

WORD = r"\w"
WORD_CHAR = r"\w"  # after a dot: __init__.py is a file name, not bold
INLINE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\[(?P<label>[^\]]+)\]\((?P<target>https?://[^\s)]+)\)"
    r"|(?P<url>https?://[^\s)\]>\"'*]+)"
    rf"|(?<![{WORD}*])\*\*\*(?=\S)(?P<both>.+?)(?<=\S)\*\*\*(?!\*)"
    r"|\*\*(?=\S)(?P<bold>.+?)(?<=\S)\*\*(?!\*)"
    rf"|(?<![{WORD}])__(?=\S)(?P<bold2>.+?)(?<=\S)__(?![{WORD}]|\.{WORD_CHAR})"
    rf"|(?<![{WORD}*])\*(?=[^\s*])(?P<em>.+?)(?<=[^\s*])\*(?![{WORD}*])"
    rf"|(?<![{WORD}\\/])_(?=[^\s_])(?P<em2>.+?)(?<=[^\s_])_(?![{WORD}]|\.{WORD_CHAR})"
)
FENCE = re.compile(r"^\s*```")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
RULE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
BULLET = re.compile(r"^(\s*)[-*+•]\s+(.+)$")
NUMBER = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.+)$")
QUOTE = re.compile(r"^\s*>\s?(.*)$")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
TABLE_DIVIDER = re.compile(r"^\s*\|\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|\s*$")
BOTH = "bold italic"


def combine(style, added):
    """Styles nest: italic inside bold is both. Code and links keep their own look."""
    if not style or style == added:
        return added
    return BOTH


def host_of(url):
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def spans(text, style=""):
    """A line's text as [{text, style}, ...], with `href` on links. It's only ever shown as text, never as markup."""
    found, at = [], 0

    def plain(piece):
        if piece:
            found.append({"text": piece, "style": style})

    for m in INLINE.finditer(text):
        plain(text[at : m.start()])
        at = m.end()
        if m["code"] is not None:
            found.append({"text": m["code"], "style": "code"})
        elif m["target"] is not None:  # the site's name stays visible, so a link can't pretend to go somewhere else
            found.append({"text": m["label"], "style": "link", "href": m["target"]})
            plain(f" ({host_of(m['target'])})")
        elif m["url"] is not None:
            url = m["url"].rstrip(".,;:!?")
            found.append({"text": url, "style": "link", "href": url})
            plain(m["url"][len(url) :])
        elif m["both"] is not None:
            found += spans(m["both"], BOTH)
        elif m["bold"] is not None or m["bold2"] is not None:
            found += spans(m["bold"] if m["bold"] is not None else m["bold2"], combine(style, "bold"))
        else:
            found += spans(m["em"] if m["em"] is not None else m["em2"], combine(style, "italic"))
    plain(text[at:])
    return found


def table_block(rows):
    """A table's lines, without the dashes. The first row is a header if dashes follow it."""
    header = len(rows) > 1 and bool(TABLE_DIVIDER.match(rows[1]))
    kept = [row for row in rows if not TABLE_DIVIDER.match(row)]
    cells = [[spans(cell.strip()) for cell in row.strip()[1:-1].split("|")] for row in kept]
    return {"kind": "table", "header": header, "rows": cells}


def line_block(line):
    """One ordinary line as a block."""
    stripped = line.lstrip()
    indent = len(line) - len(stripped)
    heading = HEADING.match(line)
    if heading:
        return {"kind": "heading", "level": len(heading[1]), "spans": spans(heading[2])}
    if RULE.match(line):
        return {"kind": "rule"}
    bullet = BULLET.match(line)
    if bullet:
        return {"kind": "bullet", "indent": len(bullet[1]), "spans": spans(bullet[2])}
    number = NUMBER.match(line)
    if number:
        return {"kind": "number", "indent": len(number[1]), "marker": number[2] + ".", "spans": spans(number[3])}
    quote = QUOTE.match(line)
    if quote:
        return {"kind": "quote", "spans": spans(quote[1])}
    return {"kind": "text", "indent": indent, "spans": spans(stripped)}


def parse(text):
    """Text as a list of blocks to show, one per line, with code blocks and tables kept whole."""
    lines = text.replace("\r", "").split("\n")
    blocks, i = [], 0
    while i < len(lines):
        line = lines[i]
        if FENCE.match(line):
            end = i + 1
            while end < len(lines) and not FENCE.match(lines[end]):
                end += 1
            blocks.append({"kind": "code", "text": "\n".join(lines[i + 1 : end])})  # no closing yet: still arriving
            i = end + 1
        elif TABLE_ROW.match(line):
            end = i
            while end < len(lines) and TABLE_ROW.match(lines[end]):
                end += 1
            blocks.append(table_block(lines[i:end]))
            i = end
        elif not line.strip():
            if blocks and blocks[-1]["kind"] != "blank" and i < len(lines) - 1:
                blocks.append({"kind": "blank"})
            i += 1
        else:
            blocks.append(line_block(line))
            i += 1
    return blocks


def spans_text(items):
    return "".join(item["text"] for item in items)


def plain_text(text):
    """What the Copy link copies: tidy text, without the symbols."""
    out = []
    for block in parse(text):
        kind = block["kind"]
        if kind == "code":
            out.append(block["text"])
        elif kind == "table":
            out += ["\t".join(spans_text(cell) for cell in row) for row in block["rows"]]
        elif kind == "bullet":
            out.append(" " * block["indent"] + "• " + spans_text(block["spans"]))
        elif kind == "number":
            out.append(" " * block["indent"] + block["marker"] + " " + spans_text(block["spans"]))
        elif kind == "text":
            out.append(" " * block["indent"] + spans_text(block["spans"]))
        elif kind in ("heading", "quote"):
            out.append(spans_text(block["spans"]))
        else:
            out.append("")
    return "\n".join(out).strip()
