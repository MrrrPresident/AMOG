"""Carrying out what the model asks for: web search, pictures, stocks and its other tools."""

import contextlib
import io
import re

import requests

from amog import commands, config, knowledge, market, patterns, research, technical, verification


class ToolboxMixin:
    def page_text(self, url, **options):
        fetch = research.fetch_article_text if self.profile.personal else research.fetch_public_text
        return fetch(url, **options)

    def download(self, url):
        if self.profile.personal:
            return requests.get(url, timeout=10, headers={"User-Agent": config.USER_AGENT})
        return research.public_get(url, timeout=10)

    def run_tool(self, name, args):
        """Carry out a tool call from the model and return what it should be told."""
        if not self.profile.allows_tool(name):
            return f"There is no tool called {name}."
        if name == "run_command":
            command = commands.model_command(str(args.get("command", "")))
            if not command:  # the model doesn't get to change or delete anything
                return f"You can only run: {', '.join(commands.MODEL_COMMANDS)}."
            # Only a chart takes an argument: "lessons approve 3" must never come from the model.
            argument = (
                re.sub(r"[^A-Za-z0-9.,=^ -]", "", str(args.get("argument", "") or "")) if command == "chart" else ""
            )
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                self.handle(f"/{command} {argument}".strip())
            print(shown.getvalue().rstrip())
            return shown.getvalue()[:6000]
        if name == "save_note":
            title, content = str(args.get("title", "")).strip(), str(args.get("content", "")).strip()
            if not title or not content:
                return "The note needs a title and content."
            sources = "\n\n".join(self.evidence)
            # A note outlives this chat, so what the check can't confirm is marked in the note itself.
            doubtful = (
                verification.unsupported_numbers(content, sources) + verification.unsupported_links(content, sources)
                if sources
                else []
            )
            if doubtful:
                content += "\n\nNot found in the sources when saved, so check these: " + ", ".join(doubtful)
            saved = knowledge.save_note(title, content)
            print(f"bot> Saved a note: {saved}")
            self.warn_about_storage()
            return f"Saved as {saved}."
        query = str(args.get("query", "")).strip()
        if not query:
            return "The tool call had no query."
        if name == "web_search":
            return (
                self.web_results(query) or "The web search found nothing. Try once more with a shorter, simpler query."
            )
        if name == "show_image":
            return self.find_image(query)
        if name == "search_knowledge":
            print(f"bot> Looking in my knowledge for: {query}")
            hits = knowledge.search_knowledge(query)
            if not hits:
                return "Nothing in the knowledge folder matches. Try other keywords or web_search."
            self.sources.update({file: "your file" for file, _ in hits})
            return "Excerpts from the knowledge folder:\n\n" + "\n\n".join(f"[{file}]\n{text}" for file, text in hits)
        if name == "get_news":
            if query.lower() not in self.feeds:
                return f"There is no '{query}' feed, only: {', '.join(self.feeds)}. Use web_search for other topics."
            items = self.headlines(query.lower())
            return research.format_headlines(items) if items else "The news feed could not be read."
        if name == "get_stock":
            return self.stock(query)
        if name == "technical_analysis":
            print(f"bot> Measuring signals for: {query}")
            text = technical.analysis_text(query)[0]
            print(text)
            return text
        return f"There is no tool called {name}."

    def web_results(self, query):
        """Search the web, list the results, and return them (with the top pages' text) for the model, or None."""
        try:
            from ddgs import DDGS
        except ImportError:
            print("bot> Web search needs one more package. Run:  python -m pip install ddgs")
            return None
        finance = self.finance_topic or bool(patterns.FINANCE.search(query))
        if finance:
            print(f"bot> Searching reputable finance sources for: {query}")
            hits = research.finance_hits(query)
            if not hits:
                print("bot> None of my reputable finance sources had results.")
                self.finance_gap = True
                return (
                    f"No reputable finance source had results for '{query}'. Tell the user; don't answer from memory."
                )
        else:
            print(f"bot> Searching the web for: {query}")
            for _attempt in range(2):  # ddgs picks search engines at random, and one is sometimes down: try twice
                try:
                    hits = DDGS(timeout=10).text(query, max_results=6)
                    break
                except Exception as e:  # the library raises its own error types (rate limits, no results)
                    error = e
            else:
                print(f"bot> Search failed: {error}")
                return None
        items = [
            {
                "title": research.clean_html(h.get("title", "")),
                "summary": research.clean_html(h.get("body", ""))[:300],
                "link": h.get("href", ""),
            }
            for h in hits
        ]
        if not items:
            print("bot> No results.")
            return None
        self.last_headlines = items  # so /read <number> works on search results too
        print()
        for i, item in enumerate(items, 1):
            print(f"  {i}. {item['title']}\n     {item['link']}")
        print("\n(Use /read <number> to read a result in full.)\n")
        for item in items:
            site = research.site_name(item["link"])
            kind = (
                "official"
                if research.on_site(item["link"], research.OFFICIAL_FINANCE_SITES)
                else "established"
                if research.on_site(item["link"], research.ESTABLISHED_FINANCE_SITES)
                else "web"
            )
            self.sources.setdefault(site, f"{kind}, summary only")
        pages = []
        for item in items[:4]:  # read two pages so answers don't rest on snippets alone; some sites refuse bots
            try:
                text = self.page_text(item["link"], max_chars=3000)
            except requests.RequestException:
                continue
            if len(text) > 200:
                pages.append(f"Page text for '{item['title']}' ({item['link']}):\n{text}")
                site = research.site_name(item["link"])
                self.sources[site] = self.sources[site].replace("summary only", "page read")
            if len(pages) == 2:
                break
        return f"Web search results for '{query}':\n{research.format_headlines(items)}\n\n" + "\n\n".join(pages)

    def find_image(self, query):
        """Find a picture on the web and pass it to on_image. Returns what the model should be told."""
        try:
            from ddgs import DDGS
        except ImportError:
            return "Image search needs the ddgs package, which is not installed."
        print(f"bot> Looking for a picture of: {query}")
        try:
            hits = DDGS(timeout=10).images(query, max_results=6)
        except Exception as e:  # the library raises its own error types (rate limits, no results)
            return f"The image search failed: {e}"
        for hit in hits:  # the first one that downloads and opens wins
            try:
                r = self.download(hit.get("image", ""))
                r.raise_for_status()
            except requests.RequestException:
                continue
            if not r.headers.get("content-type", "").startswith("image/") or len(r.content) > config.MAX_IMAGE_BYTES:
                continue
            title, source = research.clean_html(hit.get("title", "")) or query, hit.get("url", "")
            if self.on_image(r.content, title, source):
                return f"A picture was shown to the user: '{title}' from {source}. Don't describe it in detail."
        return "No picture could be found or opened."

    def stock(self, symbol):
        """Look up a ticker, show its chart and return the numbers for the model."""
        print(f"bot> Getting market data for: {symbol}")
        try:
            details, dates, closes, volumes = market.stock_history(symbol)
        except market.DATA_ERRORS as e:
            return f"Couldn't get market data: {e}. Check the ticker with web_search."
        self.on_image(market.price_chart_png(details, dates, closes), f"{details.get('symbol')} chart", "Yahoo Finance")
        print(f"bot> For a chart you can zoom and explore, type /chart {details.get('symbol')}")
        return "The user can see a price chart. " + market.stock_report(details, dates, closes, volumes)
