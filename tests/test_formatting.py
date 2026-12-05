"""Self-check of how replies are formatted, no Ollama or internet needed:  python -m tests.test_formatting"""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from amog import formatting, pages
from amog.formatting import parse, plain_text, spans


def styles(text):
    return [(s["text"], s["style"]) for s in spans(text)]


# What the model writes, shown properly.
assert styles("**bold**") == [("bold", "bold")]
assert styles("__bold__") == [("bold", "bold")]
assert styles("*soft*") == [("soft", "italic")]
assert styles("_soft_") == [("soft", "italic")]
assert styles("***both***") == [("both", "bold italic")]
assert styles("**a *b* c**") == [("a ", "bold"), ("b", "bold italic"), (" c", "bold")]
assert styles("use `x = 1` now") == [("use ", ""), ("x = 1", "code"), (" now", "")]
assert styles('the "*quoted*" word') == [('the "', ""), ("quoted", "italic"), ('" word', "")]
assert styles("`**not bold**`") == [("**not bold**", "code")]  # code is shown exactly as written

# Text that only looks like formatting stays as it is.
for same in (
    "2 * 3 * 4 = 24",
    "2*3*4",
    "a * b",
    "file_name_here",
    "snake_case and more_snake_case",
    "C:\\my_files\\a_b.txt",
    "/path/_private_/file",
    "*alone",
    "alone*",
    "**",
    "__init__.py is here",
    "_private_.txt",
    "5 ** 2",
    "$1,000 * 0.5 * 2",
    "no marks at all, 100% plain.",
    "AT&T <b>not html</b>",
):
    assert styles(same) == [(same, "")], same

# Links: never with punctuation stuck on, and a named link keeps its real site visible.
link = spans("see https://a.example/x_y_z.")
assert link == [
    {"text": "see ", "style": ""},
    {"text": "https://a.example/x_y_z", "style": "link", "href": "https://a.example/x_y_z"},
    {"text": ".", "style": ""},
]
named = spans("[your bank](https://www.evil.example/login)")
assert (
    named[0] == {"text": "your bank", "style": "link", "href": "https://www.evil.example/login"}
    and named[1]["text"] == " (evil.example)"
)
assert not any("href" in s for s in spans("[x](javascript:alert(1))")), "only web links are links"
assert not any("href" in s for s in spans("javascript:alert(1) file:///C:/x"))

# Lines.
kinds = lambda text: [b["kind"] for b in parse(text)]
assert (
    parse("* one")[0]["kind"] == "bullet"
    and parse("- one")[0]["kind"] == "bullet"
    and parse("+ one")[0]["kind"] == "bullet"
)
assert spans("one") == parse("* one")[0]["spans"]
assert parse("    * deep")[0]["indent"] == 4
assert parse("1. first")[0]["marker"] == "1." and parse("2) next")[0]["marker"] == "2."
assert parse("## Title ##")[0] == {"kind": "heading", "level": 2, "spans": spans("Title")}
assert kinds("---") == ["rule"] and kinds("* * *") == ["rule"] and kinds("___") == ["rule"]
assert parse("> said")[0] == {"kind": "quote", "spans": spans("said")}
for sentence in ("-5% today", "*note", "2026. A year", "#hashtag", "a > b", "3.14 is pi", "1.5 million"):
    assert parse(sentence)[0]["kind"] == "text", sentence
assert (
    parse("  /memory      Show it")[0]["indent"] == 2
    and "      " in parse("  /memory      Show it")[0]["spans"][0]["text"]
)  # help stays lined up
# Blank lines: one gap, however many, and none at the ends.
assert kinds("a\n\n\n\nb\n") == ["text", "blank", "text"] and kinds("\n\na") == ["text"]

# Code blocks are left alone, and one still arriving works too.
assert parse("```python\nx = *a*\n\n# not a title\n```\nafter") == [
    {"kind": "code", "text": "x = *a*\n\n# not a title"},
    {"kind": "text", "indent": 0, "spans": spans("after")},
]
assert parse("```\nhalf") == [{"kind": "code", "text": "half"}]

# Tables lose their dashes, and only whole rows count: a sentence with a | in it stays a sentence.
table = parse("| A | **B** |\n|---|:--:|\n| 1 | 2 |\nafter")
assert (
    table[0]["kind"] == "table"
    and table[0]["header"]
    and len(table[0]["rows"]) == 2
    and table[0]["rows"][0][1] == spans("**B**")
)
assert table[1]["kind"] == "text"
assert not parse("| x | y |\n| 1 | 2 |")[0]["header"]
assert kinds("a | b | c") == ["text"]

# Copying gives tidy text.
assert (
    plain_text("## Title\n\n* **one**\n* `two`\n1. three\n| A | B |\n|---|---|\n| 1 | 2 |\n---\nend")
    == "Title\n\n• one\n• two\n1. three\nA\tB\n1\t2\n\nend"
)
assert plain_text("[site](https://www.a.example/x)") == "site (a.example)"

# It takes almost no time, even on a long reply drawn again as each piece arrives.
import time

long_reply = "## Title\n\n* **bold** and `code` and https://a.example\n1. *italic* item\n| a | b |\n" * 300
start = time.perf_counter()
parse(long_reply)
assert time.perf_counter() - start < 0.5, "too slow"
# Nothing it's given can make it stall.
start = time.perf_counter()
for nasty in (
    "*" * 5000,
    "*a " * 3000,
    "_a " * 3000,
    "**a " * 2000,
    "`" * 5000,
    "[" * 5000,
    "| " * 3000 + "|",
    "a*" * 3000,
):
    parse(nasty)
assert time.perf_counter() - start < 3, "too slow on odd text"

# ---- the web page's copy of the rules must agree ----
node = shutil.which("node")
if node:
    script = pages.load("chat.html")
    code = re.search(r"(?s)// formatting starts.*// formatting ends", script)[0]
    samples = [
        "**bold** *soft* ***both*** `code` __b__ _s_",
        "**a *b* c**",
        "2 * 3 * 4",
        "2*3*4",
        "file_name_here",
        "C:\\my_files\\a_b.txt",
        "/path/_x_/y",
        "see https://a.example/x_y_z. Then (https://b.example/q), and more!",
        "[your bank](https://www.evil.example/login) [x](javascript:alert(1))",
        "* one\n- two\n+ three\n    * deep\n1. first\n2) next\n## Title ##\n###### Small\n---\n* * *\n> said\n-5% today\n*note\n2026. year\n#tag",
        "  /memory      Show it\n\n\n\nnext\n",
        "\n\nlead",
        "```python\nx = *a*\n\n# no\n```\nafter",
        "```\nhalf",
        "| A | **B** |\n|---|:--:|\n| 1 | 2 |\nafter",
        "| x | y |\n| 1 | 2 |",
        "a | b | c",
        "__init__.py and _x_.txt, then __real__ and _soft_.",
        "Été *très* bien, ça *coûte* 5*3 l'été_là_bas",
        "Türkçe **önemli** _şey_ ığüşöç",
        "**unclosed and *also",
        "\t* tab\r\n* crlf\r\n",
        "日本語 *強調* です",
        "*a* *b* _c_ __d__",
        "`a` `b`",
        "****",
        "***",
        "* ",
        "- ",
        "1. ",
        "> ",
        "#",
        "# ",
    ]
    with tempfile.TemporaryDirectory() as folder:
        program = Path(folder) / "check.js"
        program.write_text(
            code
            + "\nconst samples = "
            + json.dumps(samples)
            + ";\nconsole.log(JSON.stringify(samples.map(s => [parseReply(s), plainText(s)])));\n",
            encoding="utf-8",
        )
        run = subprocess.run([node, str(program)], capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
    for sample, (blocks, plain) in zip(samples, json.loads(run.stdout), strict=True):
        assert blocks == parse(sample), f"the page and the window differ on {sample!r}:\n{blocks}\n{parse(sample)}"
        assert plain == plain_text(sample), f"copying differs on {sample!r}: {plain!r} {plain_text(sample)!r}"
assert formatting.BOTH == "bold italic"
print("ok")
