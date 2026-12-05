"""A conversation on the web page: the owner's, shared by every device logged in, or one guest's."""

import base64
import contextlib
import io
import secrets
import shutil
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from amog.assistant import core
from amog.assistant.profile import OWNER

MAX_EVENTS = 1500  # kept for reloads and other devices; the oldest go first

# One turn at a time, across every chat: printing and opening pages go to whichever chat holds it, and the GPU can only
# really do one anyway. This is what keeps a guest's words out of your chat, and yours out of theirs.
TURN = threading.Lock()


class Events:
    """What happened in the chat, numbered, so a phone that lost signal or a reloaded page can catch up."""

    def __init__(self):
        self.changed = threading.Condition()
        self.items, self.base = [], 0

    def add(self, kind, **fields):
        with self.changed:
            self.items.append({"n": self.base + len(self.items), "kind": kind, **fields})
            if len(self.items) > MAX_EVENTS:
                self.base += len(self.items) - MAX_EVENTS
                self.items = self.items[-MAX_EVENTS:]
            self.changed.notify_all()

    def after(self, n, wait=0):
        with self.changed:
            if self.base + len(self.items) <= n and wait:
                self.changed.wait(wait)
            return self.items[max(n - self.base, 0) :], self.base + len(self.items)


class ChatOutput:
    """Stands in for the screen: what AMOG prints becomes events."""

    def __init__(self, events):
        self.events = events

    def write(self, text):
        if text:
            self.events.add("text", text=text[5:] if text.startswith("bot> ") else text)
        return len(text)

    def flush(self):
        pass


class Chat:
    def __init__(self, profile=OWNER):
        self.profile = profile
        self.events = Events()
        self.bot = core.Bot(profile)
        self.bot.on_image = self.show_image
        self.busy = threading.Lock()
        self.pages = {}  # token: file, for pages AMOG has opened; nothing else on this PC can be served

    def show_image(self, data, title, source):
        """Re-encoded as JPEG, so a file from the web is only ever pixels when it reaches the browser."""
        from PIL import Image

        try:
            picture = Image.open(io.BytesIO(data))
            picture.thumbnail((1040, 800))
            buffer = io.BytesIO()
            picture.convert("RGB").save(buffer, "JPEG", quality=85)
        except Exception:  # not a picture Pillow can read: the bot tries the next one
            return False
        self.events.add(
            "image", data=base64.b64encode(buffer.getvalue()).decode("ascii"), caption=f"{title} · {source}"
        )
        return True

    def open_page(self, uri):
        """Stands in for webbrowser.open: the browser that gets the page is yours, not this PC's."""
        path = Path(url2pathname(urlsplit(uri).path))
        token = secrets.token_urlsafe(16)
        self.pages[token] = path
        self.events.add("open", url=f"/page/{token}", title=path.stem.replace("-", " "))
        return True

    def submit(self, text, shown=None, cleanup=None):
        """Start handling a message. False if AMOG is still busy with the last one."""
        if not self.busy.acquire(blocking=False):
            return None
        message_id = secrets.token_hex(8)
        self.events.add("you", text=shown or text)
        self.events.add("busy", busy=True)
        threading.Thread(target=self.work, args=(text, message_id, cleanup), daemon=True).start()
        return message_id

    def work(self, text, message_id, cleanup):
        if not TURN.acquire(blocking=False):
            self.events.add("text", text="AMOG is finishing something else. You're next.\n")
            TURN.acquire()
        browser = webbrowser.open
        webbrowser.open = self.open_page
        before = self.bot.history[-1] if self.bot.history else None
        try:
            with contextlib.redirect_stdout(ChatOutput(self.events)):
                self.answer(text)
        finally:
            webbrowser.open = browser
            TURN.release()
            if cleanup:
                shutil.rmtree(cleanup, ignore_errors=True)
        last = self.bot.history[-1] if self.bot.history else None
        reply = last["content"] if last is not None and last is not before and last["role"] == "assistant" else None
        self.events.add("done", id=message_id, reply=reply)
        self.events.add("busy", busy=False)
        self.busy.release()

    def answer(self, text):
        try:
            if not self.bot.handle(text):
                # Closing AMOG from a phone would leave no way to start it again from there.
                print("bot> The web version keeps running, so you can come back any time.")
        except Exception as e:  # keep the page usable if a command crashes
            # An error can name a file or folder on this PC, which is no business of a guest's.
            print(f"\nError: {e}" if self.profile.personal else "\nSomething went wrong with that. Please try again.")
