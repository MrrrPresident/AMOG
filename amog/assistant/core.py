"""The assistant: its state, and what it does with each message."""

import contextlib
import re
import sys
import threading

from amog import (
    change_requests,
    commands,
    config,
    dashboard,
    knowledge,
    llm,
    patterns,
    research,
    simulator,
    stock_chart,
    storage,
    technical,
    translation,
)
from amog.assistant.conversation import ConversationMixin
from amog.assistant.documents import DocumentsMixin
from amog.assistant.impact import ImpactMixin
from amog.assistant.memory import MemoryMixin
from amog.assistant.news import NewsMixin
from amog.assistant.profile import OWNER
from amog.assistant.toolbox import ToolboxMixin
from amog.assistant.upkeep import UpkeepMixin

# These only count as commands alone: "memory foam" typed with a / is still a sentence for the model.
NO_ARGUMENT = {
    "help",
    "memory",
    "feeds",
    "dashboard",
    "portfolio",
    "scorecard",
    "storage",
    "knowledge",
    "closedoc",
    "reset",
    "quit",
    "exit",
}
GUEST_REFUSAL = "That isn't available in a guest chat, and nothing here is saved. Type /help to see what is."


class Bot(ConversationMixin, ToolboxMixin, MemoryMixin, NewsMixin, ImpactMixin, UpkeepMixin, DocumentsMixin):
    def __init__(self, profile=OWNER):
        self.profile = profile
        self.facts = storage.load_json(storage.paths.memory_file, []) if profile.personal else []
        self.feeds = (
            storage.load_json(storage.paths.feeds_file, research.DEFAULT_FEEDS)
            if profile.personal
            else dict(research.DEFAULT_FEEDS)
        )
        if profile.personal and not storage.paths.feeds_file.exists():
            storage.save_json(storage.paths.feeds_file, self.feeds)
        self.actions = self.command_table()
        self.history = []
        self.last_headlines = []
        self.language = "English"  # of the user's latest message, so fixed text can be shown in their language
        self.output = None  # while a message is handled: the layer translating fixed text
        self.pending = None  # a change waiting for the user's yes: {line, question}
        self.document = None  # the open file: {"name", "text", "cut"}; lives outside the history, which gets trimmed
        self.excerpts = ""  # knowledge matching the current message
        self.finance_topic = False  # the current message is about finance, so its searches use the listed sites
        self.finance_gap = False  # a finance search found nothing, so the model may be answering from memory
        # Everything this answer may rest on; once there is any, the answer is checked before it's shown
        self.evidence = []
        self.official = []  # the publisher's own latest figures for this question; these outrank any search result
        self.sources = {}  # for the "Sources" line: {site: what was done with it}
        self.hold_reply = False
        self.storage_warned = False
        if profile.personal:
            self.warn_about_storage()
            self.mention_lessons()
        # Called with (image bytes, title, source page) when the model shows a picture; returns True if shown.
        # The terminal can only print the link; the window and the web page replace this to display the picture.
        self.on_image = lambda data, title, source: print(f"  (picture: {title} - {source})") or True

    def technical(self, symbol):
        """/ta: code measures everything and prints it, then the model explains it, checked against the same report."""
        if not symbol:
            print("bot> Usage: /ta <ticker>, for example /ta AAPL")
            return
        print(f"bot> Measuring signals for {symbol.upper()}...")
        text, worked = technical.analysis_text(symbol)
        print(text)
        if worked:
            self.ask(technical.EXPLAIN + text, evidence=text)

    def say(self, text):
        """Fixed text. Like all of it, it's translated on the way out."""
        print(f"bot> {text}")

    def understand_change(self, text):
        """If a sentence asks for a change, ask first or do it. True if that took care of the message."""
        if (
            text.startswith("/")
            or len(text) > change_requests.MAX_CHANGE_MESSAGE
            or change_requests.TEACH_REQUEST.match(text)
        ):
            return False
        proposal = change_requests.propose_change(text)
        if isinstance(proposal, dict) and str(proposal.get("language", "")).strip():
            self.language = str(proposal["language"]).strip().title()
        chosen = change_requests.usable_change(proposal, text, self.feeds)
        if not chosen:
            return False
        name, argument = chosen
        line = f"/{name} {argument}".strip()
        if name not in change_requests.ASK_FIRST:
            self.alive = self.handle(line)
            return True
        question = f"Do you want me to {change_requests.ASK_FIRST[name].format(argument=argument)}?"
        if name == "forget" and argument.isdigit() and 0 < int(argument) <= len(self.facts):
            question = f'Do you want me to forget fact {argument}: "{self.facts[int(argument) - 1]}"?'
        self.pending = {"line": line, "question": question}
        self.say(question)
        return True

    def handle(self, text):
        """Handle one message. Everything it prints goes through one layer, which translates all the fixed text."""
        if self.output:  # a command run from inside another message
            return self.handle_message(text)
        self.output = translation.TranslatedOutput(self, sys.stdout)
        try:
            with contextlib.redirect_stdout(self.output):
                return self.handle_message(text)
        finally:
            self.output.send_pending()
            self.output = None

    def handle_message(self, text):
        typed_in = commands.command_language(text)
        if typed_in:
            self.language = typed_in
        if self.pending:
            settled = self.settle_pending(text)
            if settled is not None:
                return settled
        text = commands.command_from(text, self.feeds)
        self.alive = True
        if self.profile.personal and self.understand_change(text):
            return self.alive
        ran = self.run_typed_command(text)
        if ran is not None:
            return ran
        self.chat(text)
        return True

    def settle_pending(self, text):
        """The reply to a question asked before a change. None if they've moved on: nothing changes, and it's a new
        message."""
        pending, self.pending = self.pending, None
        answer = change_requests.reply_to_question(text, pending["question"])
        if answer == "yes":
            return self.handle(pending["line"])
        if answer == "no":
            self.say("OK, I didn't change anything.")
            return True
        return None

    def run_typed_command(self, text):
        """Run text if it is a command: False if that closes the program, True if not. None if it isn't a command."""
        command = re.match(r"/(\S+)\s*(.*)", text, re.S)
        if not command:
            return None
        name, argument = command[1].lower(), command[2]
        if name not in self.actions or (name in NO_ARGUMENT and argument):
            return None
        if not self.profile.allows_command(name):
            self.say(GUEST_REFUSAL)
            return True
        if name in ("quit", "exit"):
            return False
        self.actions[name](argument)
        return True

    def command_table(self):
        """What each /command does with what follows it."""
        return {
            "help": lambda _: print(commands.HELP if self.profile.personal else commands.GUEST_HELP),
            "memory": lambda _: self.show_memory(),
            "forget": lambda arg: self.forget(arg.strip()),
            "teach": self.teach,
            "feeds": lambda _: self.show_feeds(),
            "addfeed": lambda arg: self.add_feed(arg.strip()),
            "news": lambda arg: self.news(arg.strip() or None),
            "search": lambda arg: self.search(arg.strip()),
            "read": lambda arg: self.read_article(arg.strip()),
            "doc": self.open_document,
            "impact": lambda arg: self.market_impact(arg.strip()),
            "dashboard": lambda _: print(dashboard.open_page()),
            "lessons": lambda arg: print(simulator.lessons_command(arg.strip())),
            "portfolio": lambda _: print(simulator.status_text()),
            "scorecard": lambda _: self.scorecard(),
            "storage": lambda _: self.show_storage(),
            "moveto": self.move_storage,
            "ta": lambda arg: self.technical(arg.strip()),
            "chart": lambda arg: print(stock_chart.open_chart(arg)),
            "stock": lambda arg: self.ask(
                f"Use get_stock for {arg.strip()} and explain what the chart and numbers show.", tools=True
            ),
            "knowledge": lambda _: self.show_knowledge(),
            "closedoc": lambda _: self.close_document(),
            "reset": lambda _: self.reset(),
            "quit": None,
            "exit": None,
        }

    def show_feeds(self):
        for name, url in self.feeds.items():
            print(f"  {name}: {url}")

    def close_document(self):
        self.document = None
        print("bot> Document closed. Web search is back on.")

    def reset(self):
        self.history = []
        self.document = None
        print("bot> Conversation cleared." + (" I still remember what you taught me." if self.profile.personal else ""))

    def chat(self, text):
        """Anything that isn't a command."""
        teach = change_requests.TEACH_REQUEST.match(text)
        search = re.match(r"(?i)^(?:please\s+)?(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|google)\s+(.+)", text)
        if teach:
            if self.profile.personal:
                self.teach(teach.group(1))
            else:
                self.say(GUEST_REFUSAL)
        elif search:
            self.search(search.group(1))
        elif patterns.IMPACT.search(text):
            self.market_impact(text)
        else:
            # No tools with a document open: the model could otherwise put its private text in a web search.
            self.excerpts = knowledge.relevant_knowledge(text) if self.profile.personal else ""
            self.ask(
                text,
                think=bool(patterns.HARD.search(text)) or len(text) > 300,
                tools=not self.document,
                search_first=not self.document and bool(patterns.FINANCE.search(text)),
            )
            self.excerpts = ""
            if self.profile.personal and patterns.SELF_TALK.search(text):
                self.autolearn(text)


def main():
    threading.Thread(target=llm.warm_up, daemon=True).start()
    bot = Bot()
    print(f"Local bot ready (model: {config.MODEL}). Type /help for commands, /quit to exit.")
    if bot.facts:
        print(f"I remember {len(bot.facts)} things you taught me.")
    while True:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break
        if not text:
            continue
        if not bot.handle(text):
            print("Bye!")
            break
