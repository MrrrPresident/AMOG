"""Showing a formatted reply in the desktop window's text box."""

import webbrowser

from amog import formatting
from amog.desktop.theme import ACCENT, DIM, EDGE, FONT, PANEL, TEXT

MONO = "Consolas"
BODY_SIZE = 11
LIST_STEP = 20  # pixels each list level moves in
MAX_LIST_LEVEL = 4
HEADING_SIZES = {1: 16, 2: 14, 3: 12}
STYLE_TAGS = {"bold": "bold", "italic": "italic", formatting.BOTH: "bold_italic", "code": "code", "link": "link"}


def setup(log):
    """The looks a reply can use. Links open in your browser."""
    log.tag_config("bold", font=(FONT, BODY_SIZE, "bold"), foreground="#fff4e8")
    log.tag_config("italic", font=(FONT, BODY_SIZE, "italic"))
    log.tag_config("bold_italic", font=(FONT, BODY_SIZE, "bold italic"), foreground="#fff4e8")
    log.tag_config("code", font=(MONO, BODY_SIZE - 1), background=PANEL, foreground="#ffd9a0")
    log.tag_config("link", foreground=ACCENT, underline=True)
    log.tag_config(
        "code_block", font=(MONO, BODY_SIZE - 1), background=PANEL, lmargin1=12, lmargin2=12, spacing1=1, spacing3=1
    )
    log.tag_config("table", font=(MONO, BODY_SIZE - 1), lmargin1=8, lmargin2=8)
    log.tag_config("table_header", font=(MONO, BODY_SIZE - 1, "bold"), foreground=ACCENT, lmargin1=8, lmargin2=8)
    log.tag_config("quote", foreground=DIM, lmargin1=16, lmargin2=16)
    log.tag_config("marker", foreground=ACCENT)
    log.tag_config("rule", foreground=EDGE)
    log.tag_config("gap", font=(FONT, 5))
    for level, size in HEADING_SIZES.items():
        log.tag_config(f"heading{level}", font=(FONT, size, "bold"), foreground=TEXT, spacing1=10, spacing3=3)
    log.tag_config("heading_small", font=(FONT, BODY_SIZE, "bold"), foreground=DIM, spacing1=8, spacing3=2)
    for level in range(MAX_LIST_LEVEL + 1):
        margin = 6 + level * LIST_STEP
        log.tag_config(f"list{level}", lmargin1=margin, lmargin2=margin + LIST_STEP, spacing1=2)

    def open_link(_event):
        for name in log.tag_names("current"):
            if name.startswith("href:http"):
                webbrowser.open(name[5:])

    log.tag_bind("link", "<Button-1>", open_link)
    log.tag_bind("link", "<Enter>", lambda _e: log.config(cursor="hand2"))
    log.tag_bind("link", "<Leave>", lambda _e: log.config(cursor=""))


def insert_spans(log, items, base):
    for item in items:
        tags = list(base)
        style = STYLE_TAGS.get(item["style"])
        if style:
            tags.append(style)
        if "href" in item:
            tags.append("href:" + item["href"])
        log.insert("end", item["text"], tuple(tags))


def insert_table(log, block):
    """Lined up in a fixed-width font, because Tk's text box has no tables."""
    rows = [[formatting.spans_text(cell) for cell in row] for row in block["rows"]]
    columns = max(len(row) for row in rows)
    widths = [max((len(row[c]) for row in rows if c < len(row)), default=0) for c in range(columns)]
    for r, row in enumerate(rows):
        cells = [cell.ljust(widths[c]) for c, cell in enumerate(row)]
        tag = "table_header" if block["header"] and r == 0 else "table"
        log.insert("end", "  ".join(cells).rstrip() + "\n", ("bot", tag))


def insert_block(log, block):
    kind = block["kind"]
    if kind == "blank":
        log.insert("end", "\n", ("bot", "gap"))
    elif kind == "rule":
        log.insert("end", "─" * 24 + "\n", ("bot", "rule"))
    elif kind == "code":
        log.insert("end", block["text"] + "\n", ("bot", "code_block"))
    elif kind == "table":
        insert_table(log, block)
    elif kind == "heading":
        level = block["level"]
        tag = f"heading{level}" if level in HEADING_SIZES else "heading_small"
        # The heading's own look wins over bold or italic inside it, which it would hide anyway.
        log.insert("end", formatting.spans_text(block["spans"]) + "\n", ("bot", tag))
    elif kind in ("bullet", "number"):
        list_tag = f"list{min(block['indent'] // 2, MAX_LIST_LEVEL)}"
        marker = "•" if kind == "bullet" else block["marker"]
        log.insert("end", marker + " ", ("bot", list_tag, "marker"))
        insert_spans(log, block["spans"], ("bot", list_tag))
        log.insert("end", "\n", ("bot", list_tag))
    elif kind == "quote":
        insert_spans(log, block["spans"], ("bot", "quote"))
        log.insert("end", "\n", ("bot", "quote"))
    else:
        log.insert("end", " " * block["indent"], ("bot",))
        insert_spans(log, block["spans"], ("bot",))
        log.insert("end", "\n", ("bot",))


def show(log, text):
    """Add the reply to the end of the text box."""
    blocks = formatting.parse(text.lstrip("\n"))
    for block in blocks:
        insert_block(log, block)
    if blocks and not text.endswith("\n"):  # still arriving: the next piece may carry on this line
        log.delete("end-2c")
