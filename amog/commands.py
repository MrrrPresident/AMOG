"""Commands in every language, with or without the /.

To add a language: add it to LANGUAGES, then its words to each command. tests/test_commands.py fails if one is missing.
Other languages still work for the read-only commands, through the run_command tool, because the model understands them."""

import re
import unicodedata

from amog import config

# Read-only, so nothing a web page or a file talks the model into can change anything.
MODEL_COMMANDS = (
    "portfolio",
    "dashboard",
    "scorecard",
    "memory",
    "feeds",
    "knowledge",
    "storage",
    "lessons",
    "chart",
    "help",
)
LANGUAGES = ("en", "fr", "tr")
# command: (what must follow it for plain words to count as this command, {language: words})
COMMAND_WORDS = {
    "help": ("nothing", {"en": ["help", "commands"], "fr": ["aide", "commandes"], "tr": ["yardım", "komutlar"]}),
    "memory": (
        "nothing",
        {"en": ["memory", "my memory"], "fr": ["mémoire", "ma mémoire"], "tr": ["hafıza", "hafızam"]},
    ),
    "forget": ("number", {"en": ["forget"], "fr": ["oublie", "oublier"], "tr": ["unut"]}),
    "teach": ("text", {"en": ["teach"], "fr": ["retiens", "retiens que", "mémorise"], "tr": ["hatırla", "öğren"]}),
    "feeds": ("nothing", {"en": ["feeds", "my feeds"], "fr": ["flux", "mes flux"], "tr": ["kaynaklar", "kaynaklarım"]}),
    "addfeed": (
        "feed and link",
        {"en": ["addfeed", "add feed"], "fr": ["ajouter flux", "ajoute flux"], "tr": ["kaynak ekle"]},
    ),
    "news": (
        "feed name",
        {"en": ["news", "headlines"], "fr": ["actualités", "nouvelles"], "tr": ["haberler", "haber"]},
    ),
    "search": ("text", {"en": ["search"], "fr": ["cherche", "chercher", "recherche"], "tr": ["ara", "araştır"]}),
    "read": ("number or link", {"en": ["read"], "fr": ["lis", "lire"], "tr": ["oku"]}),
    "doc": ("file path", {"en": ["doc", "open"], "fr": ["ouvre", "ouvrir"], "tr": ["belge", "aç"]}),
    "closedoc": (
        "nothing",
        {
            "en": ["closedoc", "close document"],
            "fr": ["ferme le document", "fermer le document"],
            "tr": ["belgeyi kapat"],
        },
    ),
    "stock": ("tickers", {"en": ["stock"], "fr": ["action"], "tr": ["hisse"]}),
    "ta": ("tickers", {"en": ["ta", "technical analysis"], "fr": ["analyse technique"], "tr": ["teknik analiz"]}),
    "chart": ("tickers", {"en": ["chart", "graph"], "fr": ["graphique"], "tr": ["grafik"]}),
    "impact": ("nothing", {"en": ["impact"], "fr": ["impact bourse"], "tr": ["etki"]}),
    "portfolio": (
        "nothing",
        {
            "en": ["portfolio", "my portfolio", "portfolios"],
            "fr": ["portefeuille", "mon portefeuille"],
            "tr": ["portföy", "portföyüm", "portföyümü göster"],
        },
    ),
    "dashboard": (
        "nothing",
        {"en": ["dashboard", "graphs"], "fr": ["tableau de bord", "graphiques"], "tr": ["pano", "grafikler"]},
    ),
    "scorecard": ("nothing", {"en": ["scorecard"], "fr": ["bilan"], "tr": ["karne"]}),
    "lessons": ("lesson decision", {"en": ["lessons"], "fr": ["leçons"], "tr": ["dersler"]}),
    "knowledge": (
        "nothing",
        {"en": ["knowledge", "my knowledge"], "fr": ["connaissances", "mes connaissances"], "tr": ["bilgilerim"]},
    ),
    "storage": ("nothing", {"en": ["storage"], "fr": ["stockage"], "tr": ["depolama"]}),
    "moveto": (
        "absolute path",
        {"en": ["moveto", "move data to"], "fr": ["déplacer les données vers"], "tr": ["verileri taşı"]},
    ),
    "reset": ("nothing", {"en": ["reset"], "fr": ["réinitialiser", "réinitialise"], "tr": ["sıfırla"]}),
    "quit": ("nothing", {"en": ["quit", "exit"], "fr": ["quitter"], "tr": ["çıkış"]}),
}
LESSON_WORDS = {
    "approve": ["approve", "approuver", "approuve", "onayla"],
    "reject": ["reject", "rejeter", "rejette", "reddet"],
}


def model_command(name):
    """The read-only command the model means, or None. It invents names such as practice_portfolio, whatever the tool's list says."""
    for part in re.split(r"[\s_-]+", fold(name)):
        found = COMMAND_LOOKUP.get(part) or COMMAND_LOOKUP.get(part.rstrip("s"))
        if found in MODEL_COMMANDS:
            return found
    return None


def fold(word):
    """A word without case, accents or end punctuation, so ACTUALITÉS, actualites and actualités! all match."""
    word = word.casefold().replace("ı", "i").strip(".,!?;:'\"")
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))


COMMAND_LOOKUP = {
    " ".join(fold(w) for w in phrase.split()): name
    for name, (_, words) in COMMAND_WORDS.items()
    for phrases in words.values()
    for phrase in phrases
}
COMMAND_LOOKUP.update({name: name for name in COMMAND_WORDS})
LANGUAGE_NAMES = {"en": "English", "fr": "French", "tr": "Turkish"}
COMMAND_LANGUAGE = {
    " ".join(fold(w) for w in phrase.split()): code
    for _, words in COMMAND_WORDS.values()
    for code, phrases in words.items()
    for phrase in phrases
}
LESSON_LOOKUP = {fold(word): canonical for canonical, words in LESSON_WORDS.items() for word in words}


def looks_like_tickers(rest):
    """Typed in capitals, so "stock market" is a sentence and "stock AAPL" is a command."""
    parts = re.split(r"[\s,]+", rest.strip())
    return (
        bool(rest.strip())
        and len(parts) <= 7
        and all(config.TICKER.fullmatch(p) and p == p.upper() and any(c.isalpha() for c in p) for p in parts)
    )


def fits(shape, rest, feeds):
    """Whether what follows a plain word makes it a command rather than a normal sentence."""
    rest = rest.strip()
    if shape == "nothing":
        return not rest
    if shape == "tickers":
        return looks_like_tickers(rest)
    if shape == "number":
        return rest.isdigit()
    if shape == "text":
        return bool(rest)
    if shape == "feed name":
        return not rest or rest.lower() in feeds
    if shape == "number or link":
        return rest.isdigit() or bool(re.match(r"https?://\S+$", rest))
    if shape == "file path":
        return bool(re.match(r"""^["']?(?:[A-Za-z]:[\\/]|[\\/]|~[\\/]|\.{1,2}[\\/])""", rest)) or bool(
            re.search(r"\.[A-Za-z0-9]{1,5}[\"']?$", rest)
        )
    if shape == "absolute path":
        return bool(re.match(r"""^["']?(?:[A-Za-z]:[\\/]|[\\/])""", rest))
    if shape == "feed and link":
        return bool(re.match(r"\S+\s+https?://\S+$", rest))
    if shape == "lesson decision":
        words = rest.split()
        return not words or (len(words) == 2 and fold(words[0]) in LESSON_LOOKUP and words[1].isdigit())
    return False


def command_language(text):
    """The language of a typed command word, or None. A bare /portfolio says nothing, so it keeps the current language."""
    stripped = text.strip()
    tokens = stripped.lstrip("/").split()
    for size in range(min(5, len(tokens)), 0, -1):
        phrase = " ".join(fold(t) for t in tokens[:size])
        if (
            phrase in COMMAND_LANGUAGE
            and command_from(stripped) != stripped
            or (phrase in COMMAND_LANGUAGE and stripped.startswith("/"))
        ):
            if stripped.startswith("/") and COMMAND_LOOKUP.get(phrase) == phrase:
                return None
            return LANGUAGE_NAMES[COMMAND_LANGUAGE[phrase]]
    return None


def command_from(text, feeds=()):
    """The standard /command form of a message, or the message unchanged if it's just a sentence."""
    stripped = text.strip()
    slash = stripped.startswith("/")
    body = stripped[1:] if slash else stripped
    tokens = list(re.finditer(r"\S+", body))
    for size in range(min(5, len(tokens)), 0, -1):  # longest first, so "fermer le document" beats a shorter match
        name = COMMAND_LOOKUP.get(" ".join(fold(t[0]) for t in tokens[:size]))
        if not name:
            continue
        rest = body[tokens[size - 1].end() :].strip()
        if slash or fits(COMMAND_WORDS[name][0], rest, feeds):
            if name == "lessons" and rest:
                first, _, after = rest.partition(" ")
                rest = f"{LESSON_LOOKUP.get(fold(first), first)} {after}".strip()
            return f"/{name} {rest}".strip()
    return text


GUEST_HELP = """
This is a guest chat: talk to me normally, or use these commands. Nothing here is saved.

  /search <question>     Search the web and answer from the results
  /read <number or URL>  Read a headline or search result in full, or any public web address
  /news [topic]          Fetch headlines and summarize them (world, tech, science, business, canada)
  /stock <ticker>        Show a stock's chart and explain its numbers (e.g. /stock AAPL)
  /ta <ticker>           Technical analysis: indicators, signals, and how each signal has really done on that stock
  /chart <tickers>       Open an interactive chart (e.g. /chart AAPL, or /chart AAPL MSFT to compare)
  /impact [event]        Link today's events, or one you name, to their possible effects on stocks
  /reset                 Clear this conversation
  /help                  Show this help
"""

HELP = """
Talk to me normally, or use these commands:

  remember <fact>        Teach me something   (also: /teach <fact>)
  /memory                Show everything I have learned
  /forget <number>       Forget one fact (number from /memory)
  /news [topic]          Fetch headlines and summarize them (e.g. /news tech)
  /search <question>     Search the web and answer from the results (also: "search for ...", "look up ...")
  /read <number or URL>  Read a headline or search result in full, or any web address
  /doc <file path>       Open a PDF, Word (.docx) or text file, summarize it and answer questions about it
  /closedoc              Close the open document
  /stock <ticker>        Show a stock's chart and explain its numbers (e.g. /stock AAPL)
  /ta <ticker>           Technical analysis: indicators, signals, and how each signal has really done on that stock
  /chart <tickers>       Open an interactive chart in your browser (e.g. /chart AAPL, or /chart AAPL MSFT to compare)
  /knowledge             Show where my knowledge folder is and how many files it holds
  /impact [event]        Link today's events, or one you name, to their possible effects on stocks
  /scorecard             Compare my past /impact predictions with what markets actually did
  /portfolio             Show how my practice portfolios are doing against the market
  /dashboard             See the practice portfolios as graphs in your browser
  /lessons               Review what my portfolios learned each month, and approve or reject it
  /storage               Show where my data is and how big it has grown
  /moveto <folder>       Move all my data to a new place, such as another drive
  /feeds                 List my news sources
  /addfeed <name> <url>  Add an RSS feed (e.g. /addfeed sports https://...)
  /reset                 Clear the current conversation (memory is kept)
  /help                  Show this help
You don't need the /: "portfolio", "chart AAPL" and "news tech" work too, as do the French and Turkish words
("portefeuille", "graphique AAPL", "haberler tech"). Type tickers in capitals. Or just say what you want, in any language:
I'll work out the command, and I'll check with you before changing anything.
  /quit                  Exit

You can also just say things like "what's the tech news today?" or "research solid-state batteries".
Drop files in the knowledge folder and I'll look in them when they're relevant.
Use /doc on a picture of a graph to have me read it.
"""
