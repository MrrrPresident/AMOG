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
            return self.tool_run_command(args)
        if name == "save_note":
            return self.tool_save_note(args)
        query = str(args.get("query", "")).strip()
        if not query:
            return "The tool call had no query."
        tool = {
            "web_search": self.tool_web_search,
            "show_image": self.find_image,
            "search_knowledge": self.tool_search_knowledge,
            "get_news": self.tool_get_news,
            "get_stock": self.stock,
            "technical_analysis": self.tool_technical_analysis,
        }.get(name)
        return tool(query) if tool else f"There is no tool called {name}."

    def tool_run_command(self, args):
        command = commands.model_command(str(args.get("command", "")))
        if not command:  # the model doesn't get to change or delete anything
            return f"You can only run: {', '.join(commands.MODEL_COMMANDS)}."
        # Only a chart takes an argument: "lessons approve 3" must never come from the model.
        argument = re.sub(r"[^A-Za-z0-9.,=^ -]", "", str(args.get("argument", "") or "")) if command == "chart" else ""
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            self.handle(f"/{command} {argument}".strip())
        print(shown.getvalue().rstrip())
        return shown.getvalue()[:6000]

    def tool_save_note(self, args):
        title, content = str(args.get("title", "")).strip(), str(args.get("content", "")).strip()
        if not title or not content:
            return "The note needs a title and content."
        sources = "\n\n".join(self.evidence)
        # A note outlives this chat, so what the check can't confirm is marked in the note itself.
        doubtful = []
        if sources:
            doubtful = verification.unsupported_numbers(content, sources) + verification.unsupported_links(
                content, sources
            )
        if doubtful:
            content += "\n\nNot found in the sources when saved, so check these: " + ", ".join(doubtful)
        saved = knowledge.save_note(title, content)
        print(f"bot> Saved a note: {saved}")
        self.warn_about_storage()
        return f"Saved as {saved}."

    def tool_web_search(self, query):
        return self.web_results(query) or "The web search found nothing. Try once more with a shorter, simpler query."

    def tool_search_knowledge(self, query):
        print(f"bot> Looking in my knowledge for: {query}")
        hits = knowledge.search_knowledge(query)
        if not hits:
            return "Nothing in the knowledge folder matches. Try other keywords or web_search."
        self.sources.update({file: "your file" for file, _ in hits})
        return "Excerpts from the knowledge folder:\n\n" + "\n\n".join(f"[{file}]\n{text}" for file, text in hits)

    def tool_get_news(self, query):
        if query.lower() not in self.feeds:
            return f"There is no '{query}' feed, only: {', '.join(self.feeds)}. Use web_search for other topics."
        items = self.headlines(query.lower())
        return research.format_headlines(items) if items else "The news feed could not be read."

    def tool_technical_analysis(self, query):
        print(f"bot> Measuring signals for: {query}")
        text = technical.analysis_text(query)[0]
        print(text)
        return text

    def web_results(self, query):
        """Search the web, list the results, and return them (with the top pages' text) for the model, or None."""
        try:
            from ddgs import DDGS
        except ImportError:
            print("bot> Web search needs one more package. Run:  python -m pip install ddgs")
            return None
        if self.finance_topic or patterns.FINANCE.search(query):
            print(f"bot> Searching reputable finance sources for: {query}")
            hits = research.finance_hits(query)
            if not hits:
                print("bot> None of my reputable finance sources had results.")
                self.finance_gap = True
                return (
                    f"No reputable finance source had results for '{query}'. Tell the user; don't answer from memory."
                )
        else:
            hits = self.plain_search(query, DDGS)
            if hits is None:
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
        self.list_results(items)
        pages = self.read_top_pages(items)
        return f"Web search results for '{query}':\n{research.format_headlines(items)}\n\n" + "\n\n".join(pages)

    @staticmethod
    def plain_search(query, search_engine):
        """The search engine's results, or None after saying it failed."""
        print(f"bot> Searching the web for: {query}")
        for _attempt in range(2):  # ddgs picks search engines at random, and one is sometimes down: try twice
            try:
                return search_engine(timeout=10).text(query, max_results=6)
            except Exception as e:  # the library raises its own error types (rate limits, no results)
                error = e
        print(f"bot> Search failed: {error}")
        return None

    def list_results(self, items):
        self.last_headlines = items  # so /read <number> works on search results too
        print()
        for i, item in enumerate(items, 1):
            print(f"  {i}. {item['title']}\n     {item['link']}")
        print("\n(Use /read <number> to read a result in full.)\n")
        for item in items:
            kind = "web"
            if research.on_site(item["link"], research.OFFICIAL_FINANCE_SITES):
                kind = "official"
            elif research.on_site(item["link"], research.ESTABLISHED_FINANCE_SITES):
                kind = "established"
            self.sources.setdefault(research.site_name(item["link"]), f"{kind}, summary only")

    def read_top_pages(self, items):
        """Two pages, so answers don't rest on snippets alone. It tries four, because some sites refuse bots."""
        pages = []
        for item in items[:4]:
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
        return pages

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
