"""What a message looks like it's about: the word patterns that steer how it gets handled."""

import re

# shortcut: word list, so an unusual finance question can miss it and a stray match gets only these sources.
FINANCE = re.compile(
    r"(?i)(?<!in )(?<!out of )\bstocks?\b|\bshare "
    r"prices?\b|\bshareholders?\b|\binvest|\bdividend|\bearnings\b|\betfs?\b"
    r"|\b(?:mutual|index) funds?\b|\bbond (?:market|yield)|\btreasur(?:y|ies)\b|\binflation\b|\binterest "
    r"rates?\b|\bnasdaq\b"
    r"|\bs&p\b|\bdow jones\b|\brsi\b|\bmacd\b|\bcandlestick|\bmoving average|\bfinanc|\btrading\b|\bmarket cap"
    r"|\b(?:bull|bear) market|\brecession\b|\bcentral bank|\bcrypto|\bbitcoin\b|\bticker\b|\bsecurities\b|\bipo\b"
    r"|\bbours|\binvesti|\btaux d'intérêt|\btaux directeur|\bbanque du canada|\bbanque centrale|\bfonds "
    r"indiciel|\bborsa\b|\bhisse|\byatırım|\btemettü|\benflasyon|\bfaiz\b|\bfinans"
)
# A message asking how something affects markets, either way round (en / fr / tr).
_EFFECT = (
    r"(?:effects?|impacts?|affect\w*|influenc\w*|consequences?|conséquences?|react\w*|réag\w*|mean "
    r"for|effets?|etki\w*|link\w*|liens?)"
)
_MARKET = r"(?:stocks?|markets?|shares|sectors?|investors?|nasdaq|s&p|bourse|marchés?|actions|borsa\w*|hisse\w*)"
IMPACT = re.compile(rf"(?i)\b{_EFFECT}\b.*\b{_MARKET}\b|\b{_MARKET}\b.*\b{_EFFECT}\b")
FINANCE_CAUTION = (
    "bot> Caution: a search for this found no reputable source, so part of this answer may be from the model's "
    "memory. Check it."
)
# Questions answered from the official publisher's own latest figures rather than from whatever a search finds.
RATE_WORDS = (
    r"(?:rates?|taux|decision|décision|meeting|vote[ds]?|dissent|statement|cut|hike|raise|hold|held|policy|fomc"
    r"|directeur)"
)
# Only when it's about what the Fed did or does now: how often it meets isn't in its latest statement.
ASKS_FED = re.compile(
    rf"(?i)(?=.*\b(?:federal reserve|the fed|fed's|fomc)\b)(?=.*\b{RATE_WORDS}\b)"
    r"(?=.*\b(?:latest|recent|recently|current|currently|now|today|last|did|do|voted?|dissent\w*|cut|hike|raise|20\d\d)\b)"
)
ASKS_BOC = re.compile(rf"(?i)(?=.*\b(?:bank of canada|banque du canada)\b)(?=.*\b{RATE_WORDS}\b)")
ASKS_US_CPI = re.compile(
    r"(?i)(?=.*\b(?:cpi|consumer price|inflation)\b)(?=.*\b(?:us|u\.s\.|america|american|united states|bls)\b)"
)
# Long words too common to show that a message and a file are about the same thing (en / fr / tr).
COMMON_WORDS = set(
    [
        "which",
        "about",
        "there",
        "their",
        "could",
        "would",
        "should",
        "where",
        "these",
        "those",
        "think",
        "please",
        "today",
        "really",
        "while",
        "after",
        "before",
        "being",
        "because",
        "still",
        "every",
        "other",
        "right",
        "thing",
        "things",
        "tell",
        "know",
        "want",
        "need",
        "often",
        "quelle",
        "quels",
        "quelles",
        "pourquoi",
        "quand",
        "votre",
        "notre",
        "avoir",
        "faire",
        "peux",
        "aujourd",
        "bonjour",
        "hangi",
        "nerede",
        "neden",
        "bugün",
        "lütfen",
        "merhaba",
    ]
)
# Only messages that talk about the user get the extra fact-finding model call.
# shortcut: misses Turkish suffix forms like "köpeğim" (my dog); switch to always calling if facts get missed.
SELF_TALK = re.compile(r"(?i)\b(?:i|im|my|mine|we|our|je|mon|ma|mes|ben|benim|adım|ismim)\b|\b[jm]['’]")
# Messages that look hard get the model's silent reasoning ("thinking"); the rest answer at once.
HARD = re.compile(
    r"(?i)\b(?:why|explain|compare|calculat|solve|prove|debug|analy[sz]|step by step|code|script|function"
    r"|pourquoi|expliqu|calcul|compar|neden|açıkla|hesapla|karşılaştır)"
    r"|\bhow (?:do|does|can|would|should)\b|\d\s*[-+*/^x×]\s*\d|```"
)
# Replies where the model admits it lacks the facts; the bot then searches the web for it (en / fr / tr).
DONT_KNOW = re.compile(
    r"(?i)\bi (?:don'?t|do not) (?:know|have (?:any |enough |specific |real-time |current |up-to-date )?"
    r"(?:information|info|data|access|details|context))|\bi'?m not (?:sure|aware)|\bi am not (?:sure|aware)"
    r"|\b(?:can'?t|cannot|unable to) (?:browse|access|look up|search)|\bno (?:information|data) (?:about|on)"
    r"|knowledge cutoff|je ne sais pas|je n'ai pas (?:d'information|accès|de données)|je ne suis pas sûr"
    r"|bilmiyorum|bilgim yok|emin değilim"
)
