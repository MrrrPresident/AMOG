"""Reading the outside world: trusted finance sites, official figures, news feeds and web pages."""

import ipaddress
import re
import socket
from datetime import date, datetime
from html import unescape
from itertools import zip_longest
from urllib.parse import urljoin, urlsplit

import feedparser
import requests

from amog import config, patterns

MAX_REDIRECTS = 5

# The only sites a finance search may use; add or remove domains here. Subdomains count (www.sec.gov).
OFFICIAL_FINANCE_SITES = [
    "investor.gov",
    "sec.gov",
    "finra.org",
    "cftc.gov",
    "federalreserve.gov",
    "treasury.gov",
    "bls.gov",
    "bea.gov",
    "fdic.gov",
    "consumerfinance.gov",
    "getsmarteraboutmoney.ca",
    "lautorite.qc.ca",
    "revenuquebec.ca",
    "bankofcanada.ca",
    "canada.ca",
    "statcan.gc.ca",
    "ecb.europa.eu",
    "esma.europa.eu",
    "fca.org.uk",
    "bankofengland.co.uk",
    "imf.org",
    "worldbank.org",
    "bis.org",
    "oecd.org",
]
ESTABLISHED_FINANCE_SITES = [
    "investopedia.com",
    "khanacademy.org",
    "cfainstitute.org",
    "morningstar.com",
    "nasdaq.com",
    "nyse.com",
    "tmx.com",
    "reuters.com",
    "apnews.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "cnbc.com",
    "marketwatch.com",
]
# Searched by name, because plain searches rarely reach these sites; too many names at once makes searches fail.
FINANCE_SEARCH_GROUPS = (
    ("investor.gov", "sec.gov", "finra.org", "federalreserve.gov", "bankofcanada.ca"),
    ("investopedia.com", "morningstar.com", "nasdaq.com", "reuters.com", "cnbc.com"),
)
CANADIAN_FINANCE_SEARCH = (
    "canada.ca",
    "revenuquebec.ca",
    "getsmarteraboutmoney.ca",
    "lautorite.qc.ca",
    "bankofcanada.ca",
)
DEFAULT_FEEDS = {
    "world": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "tech": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "canada": "https://www.cbc.ca/webfeed/rss/rss-topstories",
}


def on_site(url, sites):
    """True only if the address really is on one of the sites: not evil.com/sec.gov or sec.gov.evil.com."""
    host = (urlsplit(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in sites)


def is_trusted_finance_site(url):
    return on_site(url, OFFICIAL_FINANCE_SITES + ESTABLISHED_FINANCE_SITES)


def finance_hits(query, limit=6):
    """Search results from the listed finance sites only: official and established sites in turn, official first."""
    from ddgs import DDGS

    groups = FINANCE_SEARCH_GROUPS
    if re.search(r"(?i)canad|qu[eé]bec|\btfsa\b|\brrsp\b|\bceli\b|\breer\b", query):
        groups = (CANADIAN_FINANCE_SEARCH,) + groups
    scoped = [f"{query} ({' OR '.join(f'site:{d}' for d in group)})" for group in groups]
    for _attempt in range(2):  # search engines fail at random, so one query failing is normal
        hits = {}
        for text in scoped + [query]:
            try:
                results = DDGS(timeout=10).text(text, max_results=10)
            except Exception:  # the library raises its own error types (rate limits, no results)
                continue
            for hit in results:
                if is_trusted_finance_site(hit.get("href", "")):
                    hits.setdefault(hit["href"], hit)
        if hits:
            break
    official = [h for h in hits.values() if on_site(h["href"], OFFICIAL_FINANCE_SITES)]
    established = [h for h in hits.values() if not on_site(h["href"], OFFICIAL_FINANCE_SITES)]
    # In turn, because regulators give the rules and definitions, but teaching sites explain things in depth.
    mixed = [h for pair in zip_longest(official, established) for h in pair if h]
    return mixed[:limit]


def fed_statement():
    """The Federal Reserve's latest rate statement: {date, url, text}. Raises if it can't be read."""
    base = "https://www.federalreserve.gov/newsevents/pressreleases"
    for year in (date.today().year, date.today().year - 1):  # early in January this year's list is still empty
        listing = requests.get(
            f"{base}/{year}-press-fomc.htm", timeout=15, headers={"User-Agent": config.USER_AGENT}
        ).text
        stamps = re.findall(r"monetary(\d{8})a\.htm", listing)
        if stamps:
            break
    stamp = max(stamps)
    url = f"{base}/monetary{stamp}a.htm"
    page = requests.get(url, timeout=15, headers={"User-Agent": config.USER_AGENT})
    page.raise_for_status()
    page.encoding = "utf-8"  # the site does not declare it, and the guess garbles the dash in "10-2"
    text = clean_html(strip_scripts(page.text))
    # Not the first mention of the committee: that one is in the site's menu, before the statement.
    start = re.search(r"approved the following statement|Recent indicators|The Committee decided", text)
    if not start:
        raise ValueError("the statement's wording has changed")
    return {
        "date": datetime.strptime(stamp, "%Y%m%d").date(),
        "url": url,
        "text": text[start.start() : start.start() + 4500],
    }


def official_figures(question):
    """The publisher's own latest figures, if the question asks for ones we can fetch: [(site, text), ...]."""
    found = []
    try:
        if patterns.ASKS_FED.search(question):
            latest = fed_statement()
            found.append(
                (
                    "federalreserve.gov",
                    f"The Federal Reserve's most recent rate statement, dated {latest['date']:%B %d, %Y}. Source: "
                    f"{latest['url']}\n{latest['text']}",
                )
            )
    except (requests.RequestException, ValueError):
        pass
    try:
        if patterns.ASKS_BOC.search(question):
            data = requests.get(
                "https://www.bankofcanada.ca/valet/observations/V39079/json?recent=1", timeout=15
            ).json()["observations"][-1]
            found.append(
                (
                    "bankofcanada.ca",
                    f"The Bank of Canada's target for the overnight rate, its policy rate, is {data['V39079']['v']}% "
                    f"as of {data['d']}. Source: https://www.bankofcanada.ca/rates/",
                )
            )
    except (requests.RequestException, ValueError, KeyError, IndexError):
        pass
    try:
        if patterns.ASKS_US_CPI.search(question):
            data = requests.get("https://api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SA0", timeout=15).json()[
                "Results"
            ]["series"][0]["data"]
            months = [d for d in data if d["period"] != "M13"]
            newest = months[0]
            year_ago = next(
                d for d in months if d["period"] == newest["period"] and int(d["year"]) == int(newest["year"]) - 1
            )
            change = (float(newest["value"]) / float(year_ago["value"]) - 1) * 100
            found.append(
                (
                    "bls.gov",
                    f"US consumer prices (CPI-U, not seasonally adjusted) rose {change:.1f}% in the 12 months to "
                    f"{newest['periodName']} {newest['year']}, the latest month published by the Bureau of Labor "
                    f"Statistics. Source: https://www.bls.gov/cpi/",
                )
            )
    except (requests.RequestException, ValueError, KeyError, IndexError, StopIteration):
        pass
    return found


def strip_scripts(html):
    return re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", html)


def site_name(url):
    return (urlsplit(url).hostname or "").removeprefix("www.")


def clean_html(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", unescape(text)).strip()


def fetch_headlines(url, limit=8):
    """Return a list of {title, summary, link} from an RSS feed."""
    resp = requests.get(url, timeout=15, headers={"User-Agent": config.USER_AGENT})
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    items = []
    for entry in feed.entries[:limit]:
        items.append(
            {
                "title": clean_html(entry.get("title", "")),
                "summary": clean_html(entry.get("summary", ""))[:300],
                "link": entry.get("link", ""),
            }
        )
    return items


def require_public(url):
    """Raise unless a web address is on the public internet, so a guest can't reach this PC or its private network.

    shortcut: the name is looked up again when fetching, so a site changing its address in between gets through; pin the
    address if guests ever become strangers.
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise requests.exceptions.InvalidURL("only web addresses can be opened")
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError) as e:
        raise requests.exceptions.InvalidURL(f"that address can't be found: {e}") from e
    for *_, address in found:
        ip = ipaddress.ip_address(address[0].partition("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip  # ::ffff:127.0.0.1 is still this PC
        if not ip.is_global or ip.is_multicast:
            raise requests.exceptions.InvalidURL("that address isn't on the public internet")


def public_get(url, timeout=20):
    """requests.get for a guest: the address, and every address it redirects to, must be public."""
    for _ in range(MAX_REDIRECTS + 1):
        require_public(url)
        response = requests.get(url, timeout=timeout, headers={"User-Agent": config.USER_AGENT}, allow_redirects=False)
        if not response.is_redirect:
            return response
        url = urljoin(url, response.headers["location"])
    raise requests.exceptions.TooManyRedirects("too many redirects")


def article_text(response, max_chars):
    response.raise_for_status()
    html = strip_scripts(response.text)
    paragraphs = [clean_html(p) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", html)]
    text = "\n".join(p for p in paragraphs if len(p) > 40)
    return text[:max_chars]


def fetch_article_text(url, max_chars=6000):
    """Download a web page and pull out the paragraph text."""
    return article_text(requests.get(url, timeout=20, headers={"User-Agent": config.USER_AGENT}), max_chars)


def fetch_public_text(url, max_chars=6000):
    """fetch_article_text for a guest: public addresses only."""
    return article_text(public_get(url), max_chars)


def format_headlines(items):
    lines = []
    for i, item in enumerate(items, 1):
        line = f"{i}. {item['title']}"
        if item["summary"]:
            line += f" - {item['summary']}"
        if item.get("link"):  # the model needs it to cite sources in its notes
            line += f" ({item['link']})"
        lines.append(line)
    return "\n".join(lines)
