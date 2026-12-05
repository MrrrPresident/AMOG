"""Quick self-check, no Ollama needed:  python -m tests.test_bot"""

import filecmp
import re
import sqlite3

import requests

from amog import change_requests, config, knowledge, market, patterns, research, speech, storage, verification
from amog.assistant.core import Bot
from amog.desktop import wave
from amog.patterns import HARD, SELF_TALK

# No Ollama here: the step that spots changes in a sentence gets its own tests in test_commands.py.
real_propose_change = change_requests.propose_change
change_requests.propose_change = lambda text: None
# No Ollama in this file: the second-pass check and meaning search get their own tests further down.
real_check_claims, real_embed = verification.check_claims, knowledge.embed
verification.check_claims = lambda answer, sources, suspects: []
knowledge.embed = lambda texts: None
# Everything here runs on a temporary folder, so your real memory and files are never touched.
import tempfile
from pathlib import Path

TEST_DATA = Path(tempfile.mkdtemp())
storage.use_data_dir(TEST_DATA)

# Tool use: a tool call is carried out, its result goes back to the model, then the answer is kept.
b = Bot()
replies = iter([("", [{"function": {"name": "web_search", "arguments": {"query": "weather"}}}]), ("Sunny.", [])])
b.stream_reply = lambda think, tools: next(replies)
b.run_tool = lambda name, args: f"results for {args['query']}"
b.ask("what's the weather?", tools=True)
assert [m["role"] for m in b.history] == ["user", "assistant", "tool", "assistant"], b.history
assert b.history[2]["content"] == "results for weather" and b.history[-1]["content"] == "Sunny."
b.stream_reply = lambda think, tools: None  # Ollama failing mid-exchange leaves no half conversation
b.ask("again?", tools=True)
assert len(b.history) == 4, b.history
assert Bot().run_tool("show_image", {}) == "The tool call had no query."

# "I don't know" without searching: the bot searches the question itself, then the model answers again.
from amog.patterns import DONT_KNOW

for msg in (
    "I don't know who that is.",
    "I'm not sure about that.",
    "I don't have real-time information.",
    "Je ne sais pas.",
    "Bunu bilmiyorum.",
):
    assert DONT_KNOW.search(msg), msg
for msg in ("Paris is the capital of France.", "I know a great joke!", "Do you know what I mean?"):
    assert not DONT_KNOW.search(msg), msg
b = Bot()
replies = iter([("I don't know who Zorblax is.", []), ("Still no idea, I don't know.", []), ("Zorblax is a band.", [])])
b.stream_reply = lambda think, tools: next(replies)
b.run_tool = lambda name, args: f"{name}: {args['query']}"
b.ask("who is Zorblax?", tools=True)
assert b.history[2]["content"] == "search_knowledge: who is Zorblax?"  # the user's own files first
assert b.history[4]["content"] == "web_search: who is Zorblax?" and b.history[-1]["content"] == "Zorblax is a band."

for msg in (
    "why is the sky blue?",
    "explain black holes",
    "what is 17*23?",
    "how do magnets work",
    "pourquoi ?",
    "neden böyle?",
):
    assert HARD.search(msg), msg
for msg in ("hi", "what's your name?", "tell me a joke", "bonjour", "merhaba nasılsın"):
    assert not HARD.search(msg), msg
from amog.desktop import widgets
from amog.speech import language_runs

# These two must stay cached: without it Tk drops the message box's image, and the wave works out colors over and over.
assert hasattr(widgets.pill_image, "cache_info") and hasattr(wave._back_color, "cache_info")
assert wave.wave_height(None, 1000) == 360 and wave.wave_height(None, 480) == 172  # not dragged: follows the window
assert wave.wave_height(300, 1000) == 300 and wave.wave_height(900, 1000) == 500  # dragged: never over half
assert wave.wave_height(27, 1000) == 0 and wave.wave_height(28, 1000) == 28  # very small closes it

# Playback buttons: positions move by sentence; Back restarts a sentence that is 2 s or more in.
speech.player.update(clips=[(b"", 1)] * 3, index=1, offset=0.5, started=None)
speech.control("back")
assert speech.player["index"] == 0 and speech.player["offset"] == 0, speech.player
speech.player.update(index=1, offset=3.0)
speech.control("back")
assert speech.player["index"] == 1 and speech.player["offset"] == 0, speech.player
speech.control("skip")
assert speech.player["index"] == 2, speech.player
speech.control("pause")
assert speech.player["paused"]
speech.control("pause")
assert not speech.player["paused"]
speech.stop_speech()
assert speech.player["clips"] == [] and speech.player["index"] == 0

runs = language_runs("Hello, how are you? Bonjour, comment allez-vous? Merci. Merhaba, nasılsın? I am AMOG.")
assert [lang for lang, _ in runs] == ["en", "fr", "tr", "en"], runs
assert "Ah-m-ohg" in runs[-1][1] and "Merci." in runs[1][1], runs

# Speech text: lists and tables become sentences, symbols and code vanish, run-ons are split.
said = speech.speech_text("Picks 🚀:\n| A | B |\n|---|---|\n- one → two\n```\nx = 1\n```\nnaïve ≥ 23°C")
assert said == "Picks: A, B. One two. Naïve 23 C.", said
said = speech.speech_text(
    "Loop:\n    for i in range(3):\n        print(i)\nx = 5\nCall `f(x)` on `gemma4:12b` (about 5%); done."
)
assert said == "Loop: Call on gemma4:12b (about 5%); done.", said
long = speech.speech_text(", ".join(["a clause that keeps going on"] * 30))
assert all(len(s) <= speech.MAX_SENTENCE + 1 for s in re.split(r"(?<=\.) ", long)), long
assert all(s[0].isupper() for s in re.split(r"(?<=\.) ", long)), long

for msg in ("I have a dog", "my name is Oz", "I'm a nurse", "j'habite à Paris", "benim adım Ali"):
    assert SELF_TALK.search(msg), msg
for msg in ("what's the weather?", "tell me a joke", "bugün hava nasıl"):
    assert not SELF_TALK.search(msg), msg

# Documents: text, Word and PDF are read; bad files are refused; web tools stay off while one is open.
import tempfile
from pathlib import Path

import docx

with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    (folder / "note.txt").write_text("the code is 4217", encoding="utf-8")
    assert knowledge.read_document(folder / "note.txt") == "the code is 4217"
    (folder / "old.txt").write_bytes("café".encode("cp1252"))
    assert knowledge.read_document(folder / "old.txt") == "café"
    word = docx.Document()
    word.add_paragraph("Intro")
    word.add_table(1, 2).rows[0].cells[0].text = "cell"
    word.add_paragraph("Outro")
    word.save(folder / "w.docx")
    assert knowledge.read_document(folder / "w.docx") == "Intro\ncell | \nOutro"
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length 36>>stream\nBT /F1 12 Tf 9 9 Td (hello pdf) Tj ET\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (i, body)
    table = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    pdf += b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % table
    (folder / "p.pdf").write_bytes(pdf)
    assert "hello pdf" in knowledge.read_document(folder / "p.pdf")

    b = Bot()
    calls = []
    b.ask = lambda text, think=False, tools=False, **others: calls.append(tools)
    (folder / "binary.xlsx").write_bytes(b"PK\0\0")
    (folder / "empty.txt").write_text("  ", encoding="utf-8")
    for name in ("missing.pdf", "binary.xlsx", "empty.txt"):
        b.handle(f"/doc {folder / name}")
        assert b.document is None and not calls, name
    b.handle("hello")
    assert calls == [True]
    b.handle(f'/doc "{folder / "note.txt"}"')
    assert b.document["name"] == "note.txt" and not b.document["cut"]
    assert "the code is 4217" in b.system_prompt() and calls == [True, False]
    b.handle("what is the code?")
    assert calls[-1] is False
    (folder / "big.txt").write_text("x" * (config.MAX_DOCUMENT_CHARS + 1), encoding="utf-8")
    b.handle(f"/doc {folder / 'big.txt'}")
    assert b.document["cut"] and len(b.document["text"]) == config.MAX_DOCUMENT_CHARS
    b.handle("/closedoc")
    assert b.document is None and "<document>" not in b.system_prompt()
    b.handle("hello")
    assert calls[-1] is True

    # Knowledge folder: new, changed and deleted files are tracked; odd queries and bad files don't break it.
    storage.paths.knowledge_dir, storage.paths.knowledge_index = folder / "knowledge", folder / "index.sqlite"
    storage.paths.knowledge_dir.mkdir()
    assert knowledge.search_knowledge("anything") == [] and knowledge.search_knowledge('"-*') == []
    doc = storage.paths.knowledge_dir / "cabin.txt"
    doc.write_text("The cabin key is under the blue rock.", encoding="utf-8")
    (storage.paths.knowledge_dir / "page.html").write_text(
        "<script>hidden()</script><p>Ferries &amp; boats</p>", encoding="utf-8"
    )
    (storage.paths.knowledge_dir / "picture.png").write_bytes(b"\x89PNG\0\0")
    assert knowledge.search_knowledge('cabin AND "key"-')[0][0] == "cabin.txt"
    assert knowledge.search_knowledge("ferries")[0][1] == "Ferries & boats" and not knowledge.search_knowledge("hidden")
    doc.write_text("The cabin key moved to the shed, a longer sentence.", encoding="utf-8")
    assert "shed" in knowledge.search_knowledge("cabin")[0][1] and not knowledge.search_knowledge("blue")
    doc.unlink()
    assert not knowledge.search_knowledge("cabin")
    pieces = knowledge.knowledge_chunks("short\n\n" + "word " * 1000 + "\n\nend")
    assert all(len(p) <= 1200 for p in pieces) and pieces[0].startswith("short") and pieces[-1].endswith("end"), pieces

    # Notes add to what's there, can't leave the notes folder, and are found again.
    b = Bot()
    assert b.run_tool("save_note", {"title": "x"}) == "The note needs a title and content."
    assert (
        b.run_tool("save_note", {"title": "../../Evil: Topic", "content": "first zebra"})
        == "Saved as note-evil-topic.md."
    )
    b.run_tool("save_note", {"title": "evil topic", "content": "second zebra"})
    note = storage.paths.knowledge_dir / "notes" / "note-evil-topic.md"
    assert "first zebra" in note.read_text(encoding="utf-8") and "second zebra" in note.read_text(encoding="utf-8")
    assert "zebra" in b.run_tool("search_knowledge", {"query": "zebra"})

    # Stocks: the sums are right, a bad ticker never reaches the network, and a chart is drawn.
    assert market.moving_average([1, 2, 3, 4], 2) == 3.5 and market.moving_average([1], 2) is None
    assert market.rsi(list(range(30))) == 100 and market.rsi(list(range(30, 0, -1))) == 0 and market.rsi([1, 2]) is None
    assert abs(market.rsi([10, 11] * 30) - 50) < 5
    assert "not a ticker" in b.run_tool("get_stock", {"query": "../secret?x=1"})
    from datetime import datetime

    days = [datetime(2026, 1 + i // 28, 1 + i % 28) for i in range(250)]
    closes = [100.0 + i for i in range(250)]
    report = market.stock_report({"symbol": "TEST"}, days, closes, [1000] * 250)
    assert (
        "Latest price: 349.00" in report and "Change over 1 day: +0.3%" in report and "RSI (14 days): 100" in report
    ), report
    assert "200-day moving average: 249.50 (the price is above it)" in report, report
    assert market.price_chart_png({"symbol": "TEST"}, days, closes).startswith(b"\x89PNG")

    # The newest price is added when the daily list lags behind the summary, and not counted twice otherwise.
    class Reply:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": "TEST",
                                "regularMarketPrice": 12.0,
                                "regularMarketTime": market_time,
                                "regularMarketVolume": 7,
                            },
                            "timestamp": [86400 * 10, 86400 * 11],
                            "indicators": {"quote": [{"close": [10.0, None], "volume": [5, None]}]},
                        }
                    ]
                }
            }

    real_get, requests.get = requests.get, lambda *a, **k: Reply()
    try:
        market_time = 86400 * 12
        assert market.stock_history("test")[2:] == ([10.0, 12.0], [5, 7])
        market_time = 86400 * 10 + 60
        assert market.stock_history("test")[2:] == ([10.0], [5])
    finally:
        requests.get = real_get
    assert market.price_chart_png({"symbol": "TEST"}, days[:1], closes[:1]).startswith(b"\x89PNG")

    # A picture goes to the model with the message; a bad path doesn't crash.
    seen = {}
    b.on_image = lambda data, title, source: seen.update(title=title) or True
    b.ask = lambda text, images=None: seen.update(images=images)
    (folder / "graph.png").write_bytes(b"\x89PNG")
    b.handle(f"/doc {folder / 'graph.png'}")
    assert seen["title"] == "graph.png" and seen["images"] == ["iVBORw=="], seen
    b.handle(f"/doc {folder / 'none.png'}")
    (folder / "huge.png").write_bytes(b"0" * (config.MAX_IMAGE_BYTES + 1))
    seen.clear()
    b.handle(f"/doc {folder / 'huge.png'}")
    assert not seen

    # Reasoning the model leaks into its reply is held back and dropped, even split across pieces.
    import json

    class Stream:
        status_code = 200

        def __init__(self, pieces):
            self.pieces = pieces

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def raise_for_status(self):
            pass

        def iter_lines(self):
            return [json.dumps({"message": {"content": p}}).encode() for p in self.pieces]

    real_post = requests.post
    try:
        for pieces, expected in (
            (["though", "t\nhmm let me see", "<chan", "nel|>", " Paris", " it is."], "Paris it is."),
            (["<|channel>thought\nhmm<channel|>Yes."], "Yes."),
            (["Hello", " there."], "Hello there."),
            (["though", "tful of you."], "thoughtful of you."),
            (["tho"], "tho"),
            (["thought\nnever closed"], "never closed"),
        ):
            requests.post = lambda *a, s=pieces, **k: Stream(s)
            assert Bot().stream_reply(False, False)[0] == expected, pieces
    finally:
        requests.post = real_post

    # Matching files reach the model on their own, only when two uncommon words match, and only for that message.
    (storage.paths.knowledge_dir / "boat.txt").write_text(
        "The sailboat engines need servicing in spring.", encoding="utf-8"
    )
    assert "spring" in knowledge.relevant_knowledge("when do sailboat engine repairs happen?")
    for message in (
        "hello",
        "tell me about engines",
        "which things would you think about today?",
        "the capital of France",
    ):
        assert knowledge.relevant_knowledge(message) == "", message
    b = Bot()
    prompts = []
    b.stream_reply = lambda think, tools: prompts.append(b.system_prompt()) or ("Fine.", [])
    b.handle("do sailboat engines rust?")
    assert "servicing in spring" in prompts[0] and "servicing in spring" not in b.system_prompt()
    (storage.paths.knowledge_dir / "boat.txt").unlink()

    # The model is told which files exist, and the list stays short.
    assert "cabin" not in knowledge.knowledge_files() and "page.html" in knowledge.knowledge_files()
    assert "page.html" in Bot().system_prompt()
    assert knowledge.knowledge_files(limit=1).endswith("more")

    # An AMOG tool-round limit: a model that keeps calling tools is made to answer in the end.
    b = Bot()
    rounds = []

    def endless(think, tools):
        rounds.append(tools)
        return ("Done.", []) if not tools else ("", [{"function": {"name": "web_search", "arguments": {"query": "x"}}}])

    b.stream_reply, b.run_tool = endless, lambda name, args: "result"
    b.ask("research this", tools=True)
    assert rounds == [True] * (config.MAX_TOOL_ROUNDS - 1) + [False] and b.history[-1]["content"] == "Done.", rounds
storage.use_data_dir(TEST_DATA)  # the folder above is gone

# Finance searches: only listed sites get through, official ones first; other searches aren't filtered.
import ddgs

for url in ("https://www.sec.gov/x", "https://investor.gov", "https://WWW.Reuters.com/a?b=1"):
    assert research.is_trusted_finance_site(url), url
for url in (
    "https://sec.gov.evil.com/",
    "https://notsec.gov/",
    "https://evil.com/sec.gov",
    "https://x.com/?u=https://sec.gov",
    "",
    "nonsense",
):
    assert not research.is_trusted_finance_site(url), url
for msg in (
    "how do stocks work?",
    "Nvidia earnings",
    "what is RSI",
    "qu'est-ce que la bourse",
    "hisse senedi nedir",
    "is inflation falling",
):
    assert patterns.FINANCE.search(msg), msg
for msg in ("is this shoe in stock?", "who won the game", "show me a red panda", "fix my python code", "bonjour"):
    assert not patterns.FINANCE.search(msg), msg


class FakeSearch:
    results = []
    queries = []

    def __init__(self, timeout=None):
        pass

    def text(self, query, max_results=None):
        FakeSearch.queries.append(query)
        if isinstance(FakeSearch.results, Exception):
            raise FakeSearch.results
        return FakeSearch.results


real_search, real_fetch = ddgs.DDGS, research.fetch_article_text
ddgs.DDGS, research.fetch_article_text = FakeSearch, lambda url, max_chars=0: "page text " * 40
try:
    FakeSearch.results = [
        {"title": "Blog", "body": "tips", "href": "https://randomblog.com/stocks"},
        {"title": "Wiki", "body": "w", "href": "https://www.investopedia.com/a"},
        {"title": "SEC", "body": "s", "href": "https://www.sec.gov/b"},
    ]
    b = Bot()
    found = b.web_results("how do stocks work")
    assert "randomblog" not in found and found.index("sec.gov") < found.index("investopedia"), found
    assert [i["title"] for i in b.last_headlines] == ["SEC", "Wiki"]
    assert "randomblog" in b.web_results("best hiking boots")  # not finance
    b.finance_topic = True  # the user's message was about finance, even if the model's query doesn't say so
    assert "randomblog" not in b.web_results("Nvidia outlook")
    FakeSearch.results = RuntimeError("engine down")
    assert "No reputable finance source" in b.web_results("Nvidia outlook")
    assert research.finance_hits("x") == []
    FakeSearch.queries.clear()
    research.finance_hits("tfsa rules")
    assert "site:revenuquebec.ca" in FakeSearch.queries[0]
    FakeSearch.queries.clear()
    research.finance_hits("nvidia outlook")
    assert not any("revenuquebec" in q for q in FakeSearch.queries)
    # The code itself warns when an answer had no reputable source behind it, and only then.
    import contextlib
    import io

    def printed(message):
        out = io.StringIO()
        b = Bot()
        b.stream_reply = lambda think, tools: ("Answer.", [])
        b.autolearn = lambda text: None
        with contextlib.redirect_stdout(out):
            b.handle(message)
        return out.getvalue()

    assert "Caution" in printed("what is a dividend?")  # the search engine is still failing here
    assert "Caution" not in printed("what is a panda?")

    # Official sites can't crowd out the teaching sites.
    FakeSearch.results = [{"title": f"O{i}", "body": "", "href": f"https://www.sec.gov/{i}"} for i in range(8)]
    FakeSearch.results += [{"title": "I", "body": "", "href": "https://www.investopedia.com/a"}]
    assert [h["title"] for h in research.finance_hits("x")] == ["O0", "I", "O1", "O2", "O3", "O4"]

    # A finance question is always looked up before the model answers; other chat, and open documents, are not.
    FakeSearch.results = [{"title": "SEC", "body": "", "href": "https://www.sec.gov/b"}]
    b = Bot()
    b.stream_reply = lambda think, tools: ("Answer.", [])
    b.autolearn = lambda text: None
    b.handle("what is a dividend?")
    assert [m["role"] for m in b.history] == ["user", "assistant", "tool", "assistant"], b.history
    assert "Caution" not in printed("what is a dividend?")
    assert "sec.gov" in b.history[2]["content"]
    b.history = []
    b.handle("what is a panda?")
    assert [m["role"] for m in b.history] == ["user", "assistant"], b.history
    b.history, b.document = [], {"name": "n", "text": "t", "cut": False}
    b.handle("what is a dividend?")
    assert [m["role"] for m in b.history] == ["user", "assistant"], b.history  # nothing about a private file goes out

    b = Bot()
    b.stream_reply = lambda think, tools: ("ok", [])
    b.ask("what is a dividend?")
    assert b.finance_topic
    b.ask("what is a panda?")
    assert not b.finance_topic
finally:
    ddgs.DDGS, research.fetch_article_text = real_search, real_fetch
storage.use_data_dir(TEST_DATA)  # the folder above is gone

# Events and markets: the moves are worked out in code and reach the model; a failed market doesn't lose the rest.
from datetime import datetime as moment

real_history = market.stock_history


def fake_history(symbol):
    if symbol == "XLF":
        raise ValueError("no data")
    start = 110.0 if symbol == "^GSPC" else 100.0
    return {}, [moment(2026, 10, 1)] * 22, [start] + [start] * 16 + [start * 1.1] * 4 + [start * 1.21], [0] * 22


market.stock_history = fake_history
try:
    snapshot = market.market_snapshot()
    assert "XLF" not in snapshot and "XLE" in snapshot and "CL=F" in snapshot, snapshot
    assert "1 day +10.0%, 1 week +21.0%, 1 month +21.0%" in snapshot, snapshot
    assert "+0.0 points against the S&P 500" in snapshot, snapshot
    b = Bot()
    prompts = []
    b.ask = lambda text, think=False, tools=False, **others: prompts.append((text, tools))
    b.web_results = lambda query: "Results about it."
    b.autolearn = lambda text: None
    b.handle("how will tariffs affect stocks?")
    assert (
        "Results about it." in prompts[0][0]
        and "1 day +10.0%" in prompts[0][0]
        and "What would prove this wrong" in prompts[0][0]
    )
    prompts.clear()
    b.headlines = lambda topic: [{"title": f"{topic} story", "summary": "", "link": ""}]
    b.handle("/impact")
    assert "world story" in prompts[0][0] and "business story" in prompts[0][0], prompts
    b.web_results = lambda query: "No reputable finance source had results for it."
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        b.handle("/impact a strange event")
    assert "Caution" in out.getvalue()
    for message in (
        "how will tariffs affect stocks?",
        "what effect does an oil shock have on markets",
        "how do markets react to war",
        "quel impact sur la bourse",
        "savaşın borsa üzerindeki etkisi",
        "link between events and stocks",
    ):
        assert patterns.IMPACT.search(message), message
    for message in ("what is a dividend?", "how do stocks work", "what affects my sleep", "hello"):
        assert not patterns.IMPACT.search(message), message
finally:
    market.stock_history = real_history

storage.use_data_dir(TEST_DATA)  # the folder above is gone

# Moving the data: everything arrives intact, nothing is overwritten, and a failed copy leaves the old data alone.
real_location, real_dir = storage.LOCATION_FILE, storage.paths.data_dir
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    old, new = folder / "old", folder / "drive" / "new"
    old.mkdir()
    storage.LOCATION_FILE = folder / "where.txt"
    try:
        assert storage.find_data_dir() == config.BASE
        storage.use_data_dir(old)
        assert (
            storage.paths.memory_file == old / "memory.json"
            and storage.paths.knowledge_index == old / "knowledge_index.sqlite"
        )
        (old / "memory.json").write_text('["a fact"]', encoding="utf-8")
        (old / "feeds.json").write_text("{}", encoding="utf-8")
        knowledge.save_note("Kept", "important words")
        assert knowledge.search_knowledge("important")
        b = Bot()
        b.handle(f'/moveto "{new}"')
        assert storage.paths.data_dir == new.resolve() and storage.find_data_dir() == new.resolve()
        assert (
            not (old / "memory.json").exists()
            and not (old / "knowledge").exists()
            and not (old / "knowledge_index.sqlite").exists()
        )
        assert Bot().facts == ["a fact"] and knowledge.search_knowledge("important")
        assert "important words" in (new / "knowledge" / "notes" / "note-kept.md").read_text(encoding="utf-8")

        # Refused moves change nothing.
        taken = folder / "taken"
        taken.mkdir()
        (taken / "memory.json").write_text("theirs", encoding="utf-8")
        for bad in (taken, new, new / "knowledge" / "sub"):
            try:
                storage.move_data(bad)
                raise AssertionError(bad)
            except ValueError:
                pass
        assert (taken / "memory.json").read_text(
            encoding="utf-8"
        ) == "theirs" and storage.paths.data_dir == new.resolve()

        # A copy that fails its check is cleaned up, and the data stays put.
        real_cmp, filecmp.cmp = filecmp.cmp, lambda *a, **k: False
        before = storage.LOCATION_FILE.read_text(encoding="utf-8")
        try:
            storage.move_data(folder / "bad")
            raise AssertionError("a bad copy was accepted")
        except ValueError:
            pass
        finally:
            filecmp.cmp = real_cmp
        assert not list((folder / "bad").iterdir()) and (new / "memory.json").exists()
        assert storage.LOCATION_FILE.read_text(encoding="utf-8") == before and storage.paths.data_dir == new.resolve()

        # A missing drive stops the bot instead of starting it with empty memory.
        storage.LOCATION_FILE.write_text(str(folder / "unplugged"), encoding="utf-8")
        try:
            storage.find_data_dir()
            raise AssertionError("started without its data")
        except SystemExit as e:
            assert "unplugged" in str(e)

        # Warned once when large, and not before.
        storage.STORAGE_WARN_BYTES, real_limit = 10**12, storage.STORAGE_WARN_BYTES
        storage.LOW_DISK_BYTES, real_disk = 0, storage.LOW_DISK_BYTES
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            b = Bot()
            assert "moveto" not in out.getvalue()
            storage.STORAGE_WARN_BYTES = 1
            b.warn_about_storage()
            b.warn_about_storage()
        assert out.getvalue().count("My data has reached") == 1
        storage.STORAGE_WARN_BYTES, storage.LOW_DISK_BYTES = real_limit, real_disk
    finally:
        storage.LOCATION_FILE = real_location
        storage.use_data_dir(real_dir)
assert not real_location.exists()
# The source check: numbers and links are compared in code, and anything failing is corrected before it's shown.
assert verification.numbers_in_text("3-3/4 to 4 percent, 1,000 and 1/4") == [
    "3.75",
    "4",
    "1000",
    "1/4".split("/")[0],
    "4",
    "0.25",
]
assert verification.unsupported_numbers("It rose 12.3% to 1,500, then 7 more", "up 12.34 percent to 1500") == []
assert verification.unsupported_numbers("about 99 and 12.9", "12.3 and 45") == ["99", "12.9"]
assert verification.unsupported_numbers("range 3.75 to 4", "3-3/4 to 4 percent") == []
assert verification.unsupported_links("see https://sec.gov/a. and https://fake.com/b", "at https://sec.gov/a page") == [
    "https://fake.com/b"
]

b = Bot()
b.evidence = ["The rate is 2.50 percent. https://bankofcanada.ca/rates/"]
checks = iter([["The date is wrong"], []])
verification.check_claims = lambda answer, sources, suspects: next(checks)
b.rewrite_reply = lambda draft, problems: "The rate is 2.50 percent. https://made-up.com/page"
final = b.checked_reply("The rate is 9.99 percent, set in May.")
assert "2.50" in final and "made-up.com" not in final and "[link removed" in final, final

# A reply resting on sources is held back, checked, then shown; plain chat streams with no check.
verification.check_claims = lambda answer, sources, suspects: []
held = []
b = Bot()
b.stream_reply = lambda think, tools: held.append(b.hold_reply) or ("Answer.", [])
b.evidence = []
b.ask("hello")
assert held == [False]
b.ask("what does it say?", evidence="the source")
assert held == [False, True]
out = io.StringIO()
with contextlib.redirect_stdout(out):
    b.ask("what does it say?", evidence="the source")
assert "Checking this against my sources" in out.getvalue() and "bot> Answer." in out.getvalue()

# The check fails safely: if it can't run the answer still arrives, with a warning.
verification.check_claims = lambda answer, sources, suspects: None
b = Bot()
b.evidence = ["source"]
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert b.checked_reply("Answer.") == "Answer."
assert "couldn't run my source check" in out.getvalue()
verification.check_claims = lambda answer, sources, suspects: []


# The check itself reads the model's verdict, and treats a broken verdict as "couldn't check".
class Verdict:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        return {"message": {"content": self.text}}


real_post = requests.post
try:
    requests.post = lambda *a, **k: Verdict('{"unsupported": ["the date"]}')
    assert real_check_claims("a", "b", ["9"]) == ["the date"]
    requests.post = lambda *a, **k: Verdict("not json")
    assert real_check_claims("a", "b", []) is None
finally:
    requests.post = real_post

# Code outranks the model's check on numbers: objections to confirmed figures are dropped, others stay.
sources = "Change over 1 month: +3.2% on 2026-11-02"
assert (
    verification.real_problems(["The +3.2% isn't in the sources", "The date November 02, 2026 is missing"], sources)
    == []
)
assert verification.real_problems(["The 88.8% isn't in the sources"], sources) == ["The 88.8% isn't in the sources"]
assert verification.real_problems(["The CEO's name isn't in the sources"], sources) == [
    "The CEO's name isn't in the sources"
]
verification.check_claims = lambda answer, sources, suspects: ["The +3.2% isn't in the sources"]
b = Bot()
b.evidence = [sources]
b.rewrite_reply = lambda draft, problems: "I cannot confirm that."
assert b.checked_reply("It changed by +3.2%.") == "It changed by +3.2%."
verification.check_claims = lambda answer, sources, suspects: []

# A long page can't push the exact figures out of what the check reads.
fitted = verification.fit_sources(["x" * 50_000, "Latest price: 507.12", "y" * 50_000], limit=1000)
assert "Latest price: 507.12" in fitted and len(fitted) <= 1010 and fitted.count("x") > 400, len(fitted)
assert verification.fit_sources(["a", "b"]) == "a\n\nb" and verification.fit_sources([]) == ""

# Notes record what couldn't be confirmed when they were saved.
with tempfile.TemporaryDirectory() as folder:
    real_dir = storage.paths.data_dir
    storage.use_data_dir(Path(folder))
    try:
        b = Bot()
        b.evidence = ["The rate is 2.50."]
        b.run_tool("save_note", {"title": "Rates", "content": "It is 2.50 and also 77.7, see https://fake.com/x"})
        written = (storage.paths.knowledge_dir / "notes" / "note-rates.md").read_text(encoding="utf-8")
        assert "check these: 77.7, https://fake.com/x" in written, written

        # Official figures reach the model as sources, and a failed fetch never breaks the question.
        real_figures, real_get = research.official_figures, requests.get
        research.official_figures = lambda question: [("bankofcanada.ca", "The policy rate is 2.50%.")]
        b = Bot()
        b.web_results = lambda query: "Web results."
        b.stream_reply = lambda think, tools: ("It is 2.50%.", [])
        b.autolearn = lambda text: None
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            b.handle("what is the Bank of Canada interest rate?")
        assert "policy rate is 2.50%" in b.system_prompt() and "override" in b.system_prompt()
        assert not any(m["role"] == "tool" for m in b.history), (
            b.history
        )  # older articles aren't fetched to compete with it
        assert "bankofcanada.ca (official, read directly)" in out.getvalue(), out.getvalue()
        assert verification.unsupported_numbers("le taux est de 2,50 %", "rate is 2.50%") == []
        research.official_figures = real_figures

        def offline(*a, **k):
            raise requests.ConnectionError("offline")

        requests.get = offline
        assert (
            research.official_figures(
                "what rate did the Federal Reserve set, and the Bank of Canada rate, and US CPI inflation?"
            )
            == []
        )
        requests.get = real_get
        for question, pattern in (
            ("what did the Fed do with rates?", patterns.ASKS_FED),
            ("who dissented at the fomc meeting?", patterns.ASKS_FED),
            ("quel est le taux directeur de la Banque du Canada ?", patterns.ASKS_BOC),
            ("latest US CPI inflation", patterns.ASKS_US_CPI),
        ):
            assert pattern.search(question), question
        assert not patterns.ASKS_FED.search("how many scheduled FOMC meetings on interest rates are there a year?")
        assert not patterns.ASKS_FED.search(
            "he fed the dog at the rate of one a day"
        ) and not patterns.ASKS_US_CPI.search("inflation in Canada")

        # File names are searchable, and an index from before that change is rebuilt from the folder.
        (storage.paths.knowledge_dir / "budget.csv").write_text("roof,4200", encoding="utf-8")
        assert knowledge.search_knowledge("budget")[0][0] == "budget.csv"
        db = sqlite3.connect(storage.paths.knowledge_index)
        db.executescript(
            "DROP TABLE chunks; DROP TABLE files; CREATE TABLE files (path TEXT PRIMARY KEY, stamp TEXT);"
            "CREATE VIRTUAL TABLE chunks USING fts5(path UNINDEXED, text);"
        )
        db.close()
        assert knowledge.search_knowledge("budget")[0][0] == "budget.csv"

        # Meaning search: closest chunks come back above the threshold, and vectors follow their files.
        vectors = {"solar": [1.0, 0.0], "photovoltaic": [0.99, 0.1], "pizza": [0.0, 1.0]}
        knowledge.embed = lambda texts: [
            next((v for word, v in vectors.items() if word in t), [0.0, 1.0]) for t in texts
        ]
        (storage.paths.knowledge_dir / "panels.txt").write_text("solar panels cost 12900", encoding="utf-8")
        assert any(f == "panels.txt" for f, _ in knowledge.search_knowledge("photovoltaic"))
        assert not knowledge.search_knowledge("photovoltaic", meaning_only=True) == []
        assert not any(f == "panels.txt" for f, _ in knowledge.search_knowledge("pizza", meaning_only=True))
        (storage.paths.knowledge_dir / "panels.txt").unlink()
        assert knowledge.search_knowledge("photovoltaic") == [] or all(
            f != "panels.txt" for f, _ in knowledge.search_knowledge("photovoltaic")
        )
        db = sqlite3.connect(storage.paths.knowledge_index)
        assert (
            db.execute("SELECT COUNT(*) FROM vectors WHERE chunk NOT IN (SELECT rowid FROM chunks)").fetchone()[0] == 0
        )
        db.close()
        knowledge.embed = lambda texts: None

        # Predictions: logged with a starting price; scored only when due; sectors judged against the whole market.
        from datetime import date as day
        from datetime import datetime as moment
        from datetime import timedelta

        path = storage.paths.data_dir / "predictions.jsonl"
        b = Bot()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            b.scorecard()
        assert "No predictions logged" in out.getvalue()
        real_history = market.stock_history
        market.stock_history = lambda symbol: ({}, [moment(2026, 1, 1)], [50.0], [0])
        made = [
            {
                "predictions": [
                    {"event": "War", "symbol": "CL=F", "direction": "up", "confidence": "high"},
                    {"event": "Junk", "symbol": "NOT-A-SYMBOL", "direction": "up", "confidence": "high"},
                    {"event": "Junk", "symbol": "XLE", "direction": "sideways", "confidence": "high"},
                ]
            }
        ]
        requests.post = lambda *a, **k: Verdict(json.dumps(made[0]))
        b.history = [{"role": "assistant", "content": "Oil will rise."}]
        b.log_predictions("if oil would rise")  # a thought experiment
        assert not path.exists()
        b.log_predictions("")
        requests.post = real_post
        logged = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        assert len(logged) == 1 and logged[0]["symbol"] == "CL=F" and logged[0]["price"] == 50.0, logged
        old = (day.today() - timedelta(days=1)).isoformat()
        future = (day.today() + timedelta(days=9)).isoformat()
        records = [
            {
                "made": old,
                "due": old,
                "event": "a",
                "symbol": "XLE",
                "direction": "up",
                "confidence": "high",
                "price": 100.0,
                "sp500": 100.0,
            },
            {
                "made": old,
                "due": old,
                "event": "b",
                "symbol": "XLE",
                "direction": "down",
                "confidence": "low",
                "price": 100.0,
                "sp500": 100.0,
            },
            {
                "made": old,
                "due": old,
                "event": "c",
                "symbol": "CL=F",
                "direction": "up",
                "confidence": "high",
                "price": 100.0,
                "sp500": 100.0,
            },
            {
                "made": old,
                "due": future,
                "event": "d",
                "symbol": "XLE",
                "direction": "up",
                "confidence": "high",
                "price": 100.0,
                "sp500": 100.0,
            },
        ]
        path.write_text("\n".join(json.dumps(r) for r in records) + "\nnot json\n", encoding="utf-8")
        # XLE rose 5% while the market rose 10%, so it fell behind: "up" is wrong and "down" is right.
        prices = {"XLE": 105.0, "^GSPC": 110.0, "CL=F": 90.0}
        when = moment.combine(day.today(), moment.min.time())
        market.stock_history = lambda symbol: ({}, [when], [prices[symbol]], [0])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            Bot().scorecard()
        report = out.getvalue()
        assert "High confidence: 0 of 2 right" in report and "Low confidence: 1 of 1 right" in report, report
        assert "Overall: 1 of 3 right" in report and "1 not due yet" in report and "too few" in report, report
        market.stock_history = real_history
        assert "predictions.jsonl" in storage.DATA_ITEMS
    finally:
        storage.use_data_dir(real_dir)
# Interactive charts: true daily data, safe text, and a bad ticker never reaches the network or the page.
from amog import stock_chart

asked = []


class ChartReply:
    status_code = 200

    def raise_for_status(self):
        pass

    def json(self):
        return {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "symbol": "TEST",
                            "longName": "</script><script>alert(1)</script>",
                            "gmtoffset": -18000,
                            "currency": "USD",
                            "chartPreviousClose": 9.5,
                        },
                        "timestamp": [1767628800, 1767715200, 1767801600],
                        "indicators": {
                            "quote": [
                                {
                                    "open": [10, None, 12],
                                    "high": [11, 11, 13],
                                    "low": [9, 9, 11],
                                    "close": [10.5, None, 12.5],
                                    "volume": [100, 5, None],
                                }
                            ]
                        },
                    }
                ]
            }
        }


def chart_get(url, params=None, **k):
    asked.append((url, params))
    return ChartReply()


real_get, real_open = requests.get, stock_chart.webbrowser.open
opened = []
requests.get, stock_chart.webbrowser.open = chart_get, opened.append
try:
    data = stock_chart.fetch_symbol("test")
    assert "range" not in asked[0][1] and asked[0][1]["period1"] == 0 and asked[0][1]["interval"] == "1d", asked[
        0
    ]  # range=max would give monthly data
    assert data["daily"] == [["2026-01-05", 10, 11, 9, 10.5, 100], ["2026-01-07", 12, 13, 11, 12.5, 0]], data[
        "daily"
    ]  # exchange days, gaps dropped
    assert data["day"][0][0] == "2026-01-05 11:00" and data["previous"] == 9.5, data["day"]
    page = stock_chart.build_page([data])
    assert "</script><script>alert" not in page and page.count("<script") == 2 and "__DATA__" not in page
    assert 'toggle("boll"' in page and 'toggle("macd"' in page

    # The daily list can lag behind the summary: the newest price is added once, and never to intraday rows.
    class LaggingReply(ChartReply):
        def json(self):
            reply = super().json()
            reply["chart"]["result"][0]["meta"].update(
                regularMarketPrice=15.5,
                regularMarketTime=1767888000,
                regularMarketDayHigh=16,
                regularMarketDayLow=14,
                regularMarketVolume=900,
            )
            return reply

    requests.get = lambda url, params=None, **k: LaggingReply()
    rows = stock_chart.fetch_rows("TEST")[1]
    assert rows[-1] == ["2026-01-08", 15.5, 16, 14, 15.5, 900] and len(rows) == 3, rows
    assert len(stock_chart.fetch_rows("TEST", ("1d", "5m"))[1]) == 2

    class CurrentReply(LaggingReply):
        def json(self):
            reply = super().json()
            reply["chart"]["result"][0]["meta"]["regularMarketTime"] = 1767801600
            return reply

    requests.get = lambda url, params=None, **k: CurrentReply()
    assert len(stock_chart.fetch_rows("TEST")[1]) == 2  # already there: not added twice
    requests.get = chart_get
    assert (
        "Opened the interactive chart of TEST" in stock_chart.open_chart("test")
        and opened
        and Path(opened[0].replace("file:///", "")).exists()
    )
    asked.clear()
    assert (
        "isn't" not in stock_chart.open_chart("../evil?x=1")
        and "not a ticker" in stock_chart.open_chart("../evil?x=1")
        and not asked
    )
    assert "Usage" in stock_chart.open_chart("   ")
    message = stock_chart.open_chart("A B C D E F G")
    assert "left out: F, G" in message and "Opened" in message, message
finally:
    requests.get, stock_chart.webbrowser.open = real_get, real_open

import shutil

shutil.rmtree(TEST_DATA, ignore_errors=True)
print("ok")
