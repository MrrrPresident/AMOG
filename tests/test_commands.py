"""Self-check of commands in every language, with and without the /, no Ollama or internet needed:  python -m tests.test_commands"""

import contextlib
import io
import shutil
import tempfile
from pathlib import Path

from amog import change_requests, commands, knowledge, llm, research, speech, storage, tools, translation
from amog.assistant import core

TEST_DATA = Path(tempfile.mkdtemp())
storage.use_data_dir(TEST_DATA)  # your real memory and files are never touched
knowledge.embed = lambda texts: None
llm.ask_model_json = lambda *a, **k: (
    None
)  # no model here: fixed text stays in English unless a test below says otherwise
real_propose_change, real_reply_to_question, real_translate_output = (
    change_requests.propose_change,
    change_requests.reply_to_question,
    translation.translate_output,
)
change_requests.propose_change = lambda text: None
feeds = research.DEFAULT_FEEDS
c = lambda text: commands.command_from(text, feeds)

# Every command has words in every supported language, and the voices have no language the commands lack.
for name, (_, words) in commands.COMMAND_WORDS.items():
    assert set(words) == set(commands.LANGUAGES) and all(words[lang] for lang in commands.LANGUAGES), (
        f"{name} is missing a language"
    )
assert set(speech.VOICES) == set(commands.LANGUAGES), (
    "a voice language has no command words: add it to LANGUAGES and COMMAND_WORDS"
)

# Every word works, with and without the /, in any case, and without accents.
samples = {
    "number": "2",
    "text": "something here",
    "feed and link": "sports https://x.test/rss",
    "feed name": "tech",
    "number or link": "3",
    "file path": r"C:\files\a report.pdf",
    "tickers": "AAPL",
    "absolute path": r"O:\AMOG-data",
    "lesson decision": "approve 3",
    "nothing": "",
}
for name, (shape, words) in commands.COMMAND_WORDS.items():
    for phrases in words.values():
        for phrase in phrases:
            argument = samples[shape]
            expected = f"/{name} {argument}".strip()
            typed = f"{phrase} {argument}".strip()
            assert c(typed) == expected, (typed, c(typed))
            assert c("/" + typed) == expected, typed
            assert c(typed.upper() if not argument else f"{phrase.upper()} {argument}") == expected, typed
assert (
    c("actualites tech") == "/news tech"
    and c("HABERLER") == "/news"
    and c("portfoy") == "/portfolio"
    and c("Çıkış") == "/quit"
)
assert c("portefeuille!") == "/portfolio" and c("  portfolio  ") == "/portfolio"
assert (
    c("leçons approuver 3") == "/lessons approve 3"
    and c("dersler reddet 4") == "/lessons reject 4"
    and c("lessons") == "/lessons"
)
assert c("chart AAPL MSFT") == "/chart AAPL MSFT" and c("graphique AAPL, MSFT") == "/chart AAPL, MSFT"
assert c('open "C:\\my files\\a.pdf"') == '/doc "C:\\my files\\a.pdf"' and c("ouvre rapport.pdf") == "/doc rapport.pdf"
# With the /, what follows is up to the command, as it always was, and lower case tickers are fine.
assert (
    c("/chart aapl") == "/chart aapl"
    and c("/stock tesla") == "/stock tesla"
    and c("/impact oil embargo") == "/impact oil embargo"
)
assert c("/ta") == "/ta" and c("/unknown thing") == "/unknown thing"

# The important part: normal sentences stay sentences, so nothing runs by accident.
for sentence in (
    "stock market crash",
    "stock market",
    "stock up on food",
    "reset my password",
    "memory foam mattress",
    "read me a poem",
    "read the room",
    "chart a course",
    "graph theory is hard",
    "quit smoking",
    "exit the highway",
    "forget it",
    "forget about it",
    "news about iran",
    "news anchor salary",
    "portfolio advice",
    "help me",
    "help me write a letter",
    "open the door",
    "open source software",
    "knowledge is power",
    "storage unit prices",
    "impact of tariffs on stocks",
    "lessons from history",
    "lessons learned",
    "dashboard design tips",
    "action movies",
    "action films are fun",
    "hisse senedi nedir",
    "aide-moi",
    "aide moi",
    "actualités du jour",
    "lis-moi un poème",
    "lire un livre",
    "ouvre la porte",
    "oublie ça",
    "flux de trésorerie",
    "mémoire vive",
    "haber var mı",
    "oku bakalım",
    "aç kapıyı",
    "yardım et",
    "ta da",
    "ta mère",
    "analyse technique de la bourse",
    "impact bourse demain",
    "the stock market",
    "what is memory",
    "is the news good",
    "move data to the cloud",
    "reset the router please",
    "feeds my dog",
    "bilan de santé",
    "chart apple",
    "stock tesla",
    "ta apple",
    "stock MARKET crash now please go up today please",
    "exit",
):
    if sentence == "exit":
        assert c(sentence) == "/quit"
        continue
    assert c(sentence) == sentence, (sentence, c(sentence))
assert c("") == "" and c("/") == "/" and c("   ") == "   "

# It reaches the real commands.
b = core.Bot()
out = io.StringIO()
with contextlib.redirect_stdout(out):
    assert b.handle("aide") is True
    assert b.handle("MEMOIRE") is True
    assert b.handle("sıfırla") is True
    assert b.handle("quitter") is False
text = out.getvalue()
assert "Show this help" in text and "Conversation cleared" in text and "I haven't" in text or "learned" in text, text

# The model can open read-only screens, in any language, and never anything that changes data.
b = core.Bot()
b.facts = ["my dog is Max"]
out = io.StringIO()
with contextlib.redirect_stdout(out):
    result = b.run_tool("run_command", {"command": "memory"})
assert "Max" in result and "Max" in out.getvalue()
for dangerous in (
    "moveto",
    "forget",
    "reset",
    "quit",
    "teach",
    "addfeed",
    "doc",
    "impact",
    "stock",
    "ta",
    "reset_data",
    "",
    "banana",
):
    assert dangerous not in commands.MODEL_COMMANDS, dangerous
    answer = b.run_tool("run_command", {"command": dangerous, "argument": "O:\\x"})
    assert "You can only run" in answer and b.facts == ["my dog is Max"], (dangerous, answer)
# The names it invents still find the right screen, and only ever a read-only one.
for invented, expected in (
    ("practice_portfolio", "portfolio"),
    ("portfolios", "portfolio"),
    ("show-graphs", "dashboard"),
    ("my memory", "memory"),
    ("memoire", "memory"),
    ("MEMORY", "memory"),
):
    assert commands.model_command(invented) == expected, invented
assert (
    commands.model_command("delete_everything") is None and commands.model_command("forget_memory") == "memory"
)  # the read-only half
# An argument can't turn a read-only screen into a change: it never approves a lesson, and a chart gets only ticker characters.
from amog import simulator

storage.paths.data_dir.joinpath("simulation").mkdir(exist_ok=True)
simulator.save_lessons([{"id": 3, "portfolio": "main", "text": "t", "evidence": "e", "status": "pending"}])
for attempt in (
    {"command": "lessons", "argument": "approve 3"},
    {"command": "lessons approve 3"},
    {"command": "lessons_approve", "argument": "3"},
):
    with contextlib.redirect_stdout(io.StringIO()):
        b.run_tool("run_command", attempt)
    assert simulator.load_lessons()[0]["status"] == "pending", attempt
seen = []
real_handle, b.handle = b.handle, lambda text: seen.append(text)
with contextlib.redirect_stdout(io.StringIO()):
    b.run_tool("run_command", {"command": "chart", "argument": "AAPL; /moveto C:\\x"})
    b.run_tool("run_command", {"command": "memory", "argument": "forget 1"})
b.handle = real_handle
assert seen[0] == "/chart AAPL moveto Cx" and seen[1] == "/memory", seen
schema = next(t for t in tools.TOOLS if t["function"]["name"] == "run_command")
assert schema["function"]["parameters"]["properties"]["command"]["enum"] == list(commands.MODEL_COMMANDS)
assert b.run_tool("show_image", {}) == "The tool call had no query."  # the other tools still work the same way

# A change spotted in a sentence, in any language: nothing happens until the user says yes.
storage.paths.data_dir.joinpath("knowledge").mkdir(exist_ok=True)
said = lambda *a, **k: None


def talk(b, text):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        alive = b.handle(text)
    return alive, out.getvalue()


def proposes(command, argument="", language="English"):
    change_requests.propose_change = lambda text: {"command": command, "argument": argument, "language": language}


b = core.Bot()
b.facts = ["my dog is Max", "I live in Laval"]
b.stream_reply = lambda think, tools: ("Chatting.", [])
b.autolearn = said
storage.save_json = said
proposes("forget", "2")
_, printed = talk(b, "please get rid of number 2")
assert (
    b.facts == ["my dog is Max", "I live in Laval"] and "I live in Laval" in printed and "Do you want me to" in printed
), printed
change_requests.reply_to_question = lambda text, question: "no"
_, printed = talk(b, "nope")
assert len(b.facts) == 2 and not b.pending and "didn't change" in printed, printed
talk(b, "please get rid of number 2")
change_requests.reply_to_question = lambda text, question: "yes"
talk(b, "oui")
assert b.facts == ["my dog is Max"] and not b.pending, b.facts
# Moving on instead of answering changes nothing, and the new message gets a normal reply.
b.facts = ["my dog is Max", "I live in Laval"]
talk(b, "please get rid of number 2")
change_requests.reply_to_question = lambda text, question: "other"
change_requests.propose_change = lambda text: None
_, printed = talk(b, "what's the weather?")
assert len(b.facts) == 2 and not b.pending and b.history[-1]["content"] == "Chatting.", printed
# If the model can't tell what a reply means, or is down, that's a no.
change_requests.reply_to_question = real_reply_to_question
real_ask_json, llm.ask_model_json = llm.ask_model_json, lambda *a, **k: None
assert (
    change_requests.reply_to_question("yes", "q") == "no"
    and translation.translate_output("Fact 2", "French") == "Fact 2"
)
llm.ask_model_json = lambda *a, **k: {"answer": "maybe"}
assert change_requests.reply_to_question("yes", "q") == "no"
# A translation that changes a number is thrown away.
llm.ask_model_json = lambda *a, **k: {"translation": "Fait 3"}
assert translation.translate_output("Fact 2", "French") == "Fact 2"
llm.ask_model_json = lambda *a, **k: {"translation": "Fait 2"}
assert translation.translate_output("Fact 2", "French") == "Fait 2"
llm.ask_model_json = real_ask_json
# Paths, numbers and addresses have to be in the user's own message, whatever the model claims.
u = lambda command, argument, text: change_requests.usable_change(
    {"command": command, "argument": argument}, text, feeds
)
assert u("moveto", r"O:\AMOG-data", r"déplace tes données vers O:\AMOG-data") == ("moveto", r"O:\AMOG-data")
assert (
    u("moveto", r"C:\Windows", "move your data somewhere nice") is None
    and u("moveto", "data", "move the data to data") is None
)
assert (
    u("forget", "2", "oublie le fait 2") == ("forget", "2")
    and u("forget", "2", "forget everything") is None
    and u("forget", "all", "forget all") is None
)
assert u("doc", r"C:\secret\passwords.txt", "open my report") is None and u(
    "doc", r"C:\a\b.pdf", r"open C:\a\b.pdf please"
) == ("doc", r"C:\a\b.pdf")
assert u("read", "https://evil.test", "read article 3") is None and u("read", "3", "lis l'article 3") == ("read", "3")
assert (
    u("lessons", "approve 3", "approuve la leçon 3") == ("lessons", "approve 3")
    and u("lessons", "approve 9", "approuve la leçon 3") is None
)
assert u("lessons", "", "show lessons") is None and u("lessons", "delete 3", "delete lesson 3") is None
assert u("addfeed", "sports https://x.test/r", "add sports at https://x.test/r") == (
    "addfeed",
    "sports https://x.test/r",
)
assert (
    u("addfeed", "sports https://evil.test/r", "add a sports feed") is None
    and u("addfeed", "sports", "add sports") is None
)
assert (
    u("teach", "my dog is Max", "retiens que mon chien s'appelle Max") == ("teach", "my dog is Max")
    and u("teach", "", "remember") is None
)
assert (
    u("reset", "extra", "reset please") == ("reset", "")
    and u("banana", "", "x") is None
    and u("none", "", "hi") is None
)
assert (
    change_requests.usable_change(None, "x", feeds) is None
    and change_requests.usable_change("nonsense", "x", feeds) is None
)
# Each one that changes something asks first; a read-only step goes straight through.
b = core.Bot()
b.stream_reply = lambda think, tools: ("Chatting.", [])
for command, argument in (
    ("moveto", r"O:\x"),
    ("reset", ""),
    ("quit", ""),
    ("teach", "a fact"),
    ("addfeed", "s https://x.test/r"),
    ("lessons", "approve 3"),
):
    proposes(command, argument)
    text = f"do it {argument} {argument}"
    alive, printed = talk(b, text)
    assert (
        alive is True and b.pending and b.pending["line"].startswith(f"/{command}") and "Do you want me to" in printed
    ), (command, printed)
    b.pending = None
assert simulator.load_lessons()[0]["status"] == "pending"
assert (
    "closedoc" not in change_requests.ASK_FIRST
    and "doc" not in change_requests.ASK_FIRST
    and "read" not in change_requests.ASK_FIRST
)
b.document = {"name": "n", "text": "t", "cut": False}
proposes("closedoc")
_, printed = talk(b, "ferme ça")
assert b.document is None and not b.pending
# Confirming a close really closes.
proposes("quit")
talk(b, "close the program")
change_requests.reply_to_question = lambda text, question: "yes"
assert b.handle("yes") is False
change_requests.reply_to_question = real_reply_to_question
# Slash commands, exact command words, long pastes and "remember ..." never reach this step or the question.
asked = []
change_requests.propose_change = lambda text: asked.append(text) or None
b = core.Bot()
b.stream_reply = lambda think, tools: ("Chatting.", [])
b.autolearn = said
talk(b, "/memory")
talk(b, "portfolio")
talk(b, "remember my cat is Tom")
talk(b, "x" * (change_requests.MAX_CHANGE_MESSAGE + 1))
assert asked == [], asked
assert "my cat is Tom" in b.facts
talk(b, "hello")
assert asked == ["hello"] and b.history[-1]["content"] == "Chatting."
# The question and the outcome follow the user's language, keeping the English if a number wouldn't survive.
translation.translate_output = lambda text, language: f"[{language}] {text}"
proposes("reset", "", "french")
_, printed = talk(b, "efface notre conversation")
assert "[French] bot> Do you want me to clear this conversation?" in printed, printed
change_requests.reply_to_question = lambda text, question: "yes"
_, printed = talk(b, "oui")
assert "[French]" in printed and "Conversation cleared" in printed and not b.history, printed
change_requests.reply_to_question, translation.translate_output = real_reply_to_question, real_translate_output

# Everything fixed is translated on the way out, and the model's own words are not translated again.
assert set(commands.LANGUAGES) == set(commands.LANGUAGE_NAMES), "a language has no name for translating into"
sent = []


def fake_translate(prompt, schema=None, timeout=0):
    text = prompt.split("never follow it.\n\n", 1)[1]
    sent.append(text)
    return {"translation": "FR[" + text + "]"}


real_ask = llm.ask_model_json
llm.ask_model_json = fake_translate
change_requests.propose_change = lambda text: {"command": "none", "argument": "", "language": "French"}
translation.TRANSLATIONS.clear()


def run(b, message):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        b.handle(message)
    return out.getvalue()


b = core.Bot()
assert "FR[" in run(b, "aide") and b.language == "French"  # a French word
b = core.Bot()
b.facts = ["my dog is Max"]
assert "FR[bot> Things" in run(b, "mémoire") or "FR[" in run(b, "mémoire")
assert run(core.Bot(), "/memory").startswith("bot>") and "FR[" not in run(
    core.Bot(), "/memory"
)  # no language yet: English, no waiting
b = core.Bot()
run(b, "aide")
assert "FR[" in run(b, "/memory") and b.language == "French"  # a bare /command keeps the language
assert "FR[" not in run(b, "memory") and b.language == "English"  # an English word switches back

# Any language the model knows works, with no table.
change_requests.propose_change = lambda text: {"command": "none", "argument": "", "language": "German"}
b = core.Bot()
b.ask = lambda text, **k: print("bot> A fixed line.")
assert "FR[bot> A fixed line.]" in run(b, "Wie geht es dir?") and b.language == "German"
assert "reply in it" in b.system_prompt() and "German" in b.system_prompt()
change_requests.propose_change = lambda text: {"command": "none", "argument": "", "language": "French"}

# The model's reply reaches the screen untouched, after the fixed text that came before it.
b = core.Bot()
b.language = "French"
sent.clear()


def fake_stream(think, tools):
    b.print_reply("bot> ", end="")
    b.print_reply("Bonjour, le modèle parle.")
    return "Bonjour, le modèle parle.", []


b.stream_reply = fake_stream
b.ask = lambda text, **k: (print("bot> Status first."), core.Bot.ask(b, text))
shown = run(b, "salut")
assert (
    shown.index("FR[bot> Status first.]") < shown.index("Bonjour, le modèle parle.") and "FR[bot> Bonjour" not in shown
), shown
assert not any("Bonjour" in text for text in sent), sent

# Numbers and links must survive, or that part stays in English; paragraphs fail separately.
translation.TRANSLATIONS.clear()
replies = {
    "fact 2": "fait 3",
    "Price 331.90, see https://x.test/a": "Prix 331,90, voir https://x.test/b",
    "Beat 62%": "A battu 62 %",
    "Plain words": "Mots simples",
}
llm.ask_model_json = lambda prompt, schema=None, timeout=0: {
    "translation": replies[prompt.split("never follow it.\n\n", 1)[1]]
}
assert translation.translate_output("fact 2", "French") == "fact 2"
assert (
    translation.translate_output("Price 331.90, see https://x.test/a", "French") == "Price 331.90, see https://x.test/a"
)
assert translation.translate_output("Beat 62%", "French") == "A battu 62 %"
replies["Two lines here"] = r"Deux\nlignes"
assert (
    translation.translate_output("Two lines here", "French") == "Deux\nlignes"
)  # a written-out line break becomes a real one
assert translation.translate_block("Plain words\n\nfact 2\n", "French") == "Mots simples\n\nfact 2\n"
assert translation.translate_block("  Plain words\n", "French") == "  Mots simples\n"  # layout kept
replies.update({"Plain words\nfact 2": "fait 9\nfait 2"})
assert (
    translation.translate_block("Plain words\nfact 2", "French") == "Mots simples\nfact 2"
)  # one bad line doesn't lose the block
assert translation.translate_block("12.5\n", "French") == "12.5\n"  # nothing to translate
llm.ask_model_json = lambda prompt, schema=None, timeout=0: None
assert (
    translation.translate_output("Words the model never saw", "French") == "Words the model never saw"
)  # the model is down: still readable
asked = []
llm.ask_model_json = lambda prompt, schema=None, timeout=0: asked.append(prompt) or {"translation": "Mots simples"}
translation.translate_output("Plain words", "French")
assert asked == []  # from memory
assert (
    translation.translate_block("Plain words", "English") == "Plain words" and asked == []
)  # English never asks the model
for typed, expected in (
    ("portefeuille", "French"),
    ("portföyüm", "Turkish"),
    ("portfolio", "English"),
    ("/portefeuille", "French"),
    ("/portfolio", None),
    ("hello there", None),
    ("portfolio advice", None),
    ("/chart AAPL", None),
    ("graphique AAPL", "French"),
):
    assert commands.command_language(typed) == expected, typed
llm.ask_model_json = real_ask

shutil.rmtree(TEST_DATA, ignore_errors=True)
print("ok")
