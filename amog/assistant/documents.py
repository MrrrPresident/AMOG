"""Files the user opens in the conversation."""

import base64
from pathlib import Path

from amog import config, knowledge


class DocumentsMixin:
    def read_picture(self, path):
        """Show a picture (a chart screenshot, say) to the model; it stays in the conversation for follow-ups."""
        data = path.read_bytes()
        if len(data) > config.MAX_IMAGE_BYTES:
            print(f"bot> {path.name} is too large (limit {config.MAX_IMAGE_BYTES // 1_000_000} MB).")
            return
        self.on_image(data, path.name, "your file")
        self.ask(
            "Describe this picture. If it is a chart or graph, say what the axes show, the overall trend, and the "
            "main highs, lows and changes you can read from it, and say when a value is only approximate.",
            images=[base64.b64encode(data).decode("ascii")],
        )

    def open_document(self, arg):
        """Load a file into the conversation and summarize it. With no path, say which one is open."""
        arg = arg.strip().strip("\"'")  # Windows "Copy as path" adds quotes
        if not arg:
            print(f"bot> Open document: {self.document['name']}" if self.document else "bot> Usage: /doc <file path>")
            return None
        path = Path(arg).expanduser()
        try:
            if path.suffix.lower() in config.IMAGE_SUFFIXES:
                return self.read_picture(path)
            text = knowledge.read_document(path).strip()
        except Exception as e:  # missing, damaged, password-protected...: each library raises its own errors
            print(f"bot> I couldn't read {path.name}: {e}")
            return None
        if not text:
            print(f"bot> {path.name} has no text I can read. If it's a scanned PDF, its pages are only pictures.")
            return None
        cut = len(text) > config.MAX_DOCUMENT_CHARS
        self.document = {"name": path.name, "text": text[: config.MAX_DOCUMENT_CHARS], "cut": cut}
        if cut:
            print(
                f"bot> {path.name} is long: I can only read the first {config.MAX_DOCUMENT_CHARS:,} of {len(text):,} "
                f"characters."
            )
        print(f"bot> Opened {path.name}. Web search is off until you close it with /closedoc.")
        self.ask("Summarize the document in a few sentences, in the language it is written in.")
        return None
