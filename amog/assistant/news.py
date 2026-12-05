"""Headlines, articles and searches the user asks for directly."""

import requests

from amog import research, storage


class NewsMixin:
    def headlines(self, topic):
        """Fetch a feed and list its stories. Returns them, or None after saying what went wrong."""
        url = self.feeds.get(topic)
        if not url:
            print(f"bot> I don't have a '{topic}' feed. Available: {', '.join(self.feeds)}")
            return None
        print(f"bot> Fetching {topic} news...")
        try:
            items = research.fetch_headlines(url)
        except requests.RequestException as e:
            print(f"bot> Couldn't fetch the news: {e}")
            return None
        if not items:
            print("bot> That feed returned no stories.")
            return None
        self.last_headlines = items
        print()
        for i, item in enumerate(items, 1):
            print(f"  {i}. {item['title']}")
        print("\n(Use /read <number> to read a full article.)\n")
        return items

    def news(self, topic=None):
        topic = (topic or "world").lower().strip()
        items = self.headlines(topic)
        if not items:
            return
        self.ask(
            f"Here are today's {topic} headlines:\n{research.format_headlines(items)}\n\n"
            "Give me a short summary of the most important stories.",
            evidence=research.format_headlines(items),
        )

    def read_article(self, arg):
        if arg.startswith("http"):
            item = {"title": arg, "link": arg}
        else:
            try:
                item = self.last_headlines[int(arg) - 1]
            except (ValueError, IndexError):
                print("bot> Run /news or /search first, then /read <number> (or /read <web address>).")
                return
        print(f"bot> Reading: {item['title']}")
        try:
            text = self.page_text(item["link"])
        except requests.RequestException as e:
            print(f"bot> Couldn't open the article: {e}")
            return
        if len(text) < 200:
            print("bot> I couldn't extract enough text (the site may block bots or need a login).")
            print(f"     Link: {item['link']}")
            return
        self.ask(f"Article: {item['title']}\n\n{text}\n\nSummarize this article in 4-5 sentences.", evidence=text)

    def search(self, query):
        if not query:
            print("bot> Usage: /search <what to look up>")
            return
        results = self.web_results(query)
        if results:
            self.ask(
                results + "\n\nAnswer the question using only the results above, and say which result number "
                "each point comes from. If they don't answer it, say so.\n\nQuestion: " + query,
                evidence=results,
            )

    def add_feed(self, arg):
        parts = arg.split()
        if len(parts) != 2 or not parts[1].startswith("http"):
            print("bot> Usage: /addfeed <name> <rss-url>")
            return
        name, url = parts[0].lower(), parts[1]
        self.feeds[name] = url
        storage.save_json(storage.paths.feeds_file, self.feeds)
        print(f"bot> Added feed '{name}'. Try /news {name}")
