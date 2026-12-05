"""The web server. It only listens on this PC: reaching it from elsewhere goes through a private network."""

import base64
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from amog import config, pages, speech
from amog.assistant.profile import GUEST
from amog.web import auth, chatroom, guests, icons

HOST = "127.0.0.1"  # deliberately not configurable: reaching it from elsewhere goes through a private network
PORT = int(os.environ.get("AMOG_WEB_PORT", "8765"))
MAX_JSON_BYTES = 1_000_000
MAX_UPLOAD_BYTES = 25_000_000
MAX_GUEST_MESSAGE = 4000
LONG_POLL_SECONDS = 25
OWNER_COOKIE, GUEST_COOKIE = "amog_session", "amog_guest"
PAGE_RULES = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; "
    "form-action 'none'"
)
APP_RULES = (
    PAGE_RULES.replace("img-src data:", "img-src data: 'self'")
    + "; manifest-src 'self'; connect-src 'self'; frame-ancestors 'none'"
)
PUBLIC_CACHE = "public, max-age=86400"
GUEST_ENDED = "This guest link has ended or was already used."
Caller = namedtuple("Caller", "chat owner token")
SPEECH_LOCK = threading.Lock()


def speech_clips(text):
    """Base64 WAV clips, one per sentence, as they're made. Uses the same voices and text cleanup as the window."""
    with SPEECH_LOCK:
        for lang, part in speech.language_runs(speech.speech_text(text)):
            name, speaker = speech.VOICES[lang]
            voice = speech.load_voice(name)
            if not voice:
                continue
            synth = speech.synth_config(voice, speaker)
            for chunk in voice.synthesize(part, syn_config=synth):
                rate = voice.config.sample_rate
                gap = bytes(2 * int(rate * speech.SENTENCE_GAP))
                yield base64.b64encode(speech.wav_bytes(chunk.audio_int16_bytes + gap, rate)).decode("ascii")


def safe_name(name):
    """A file name with no folders or odd characters in it."""
    name = re.sub(r"[^\w. -]", "_", Path(str(name).replace("\\", "/")).name).strip(" .")
    return name[:120] or "upload"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # each reply ends by closing, which is what lets speech stream with no extra code
    server_version = "AMOG"
    sys_version = ""
    unread = 0  # bytes of the request's body not read yet

    def log_message(self, *args):
        pass  # nothing about what you're asking should end up in a log

    # -- who is asking --------------------------------------------------------
    def cookie(self, wanted):
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == wanted:
                return value
        return None

    def caller(self):
        """The owner, if logged in, or a guest with a live visit, or None. Each only ever gets their own chat."""
        token = self.cookie(OWNER_COOKIE)
        if self.server.guard.valid(token):
            return Caller(self.server.chat, True, token)
        visit = self.server.guests.visit(self.cookie(GUEST_COOKIE))
        return Caller(visit.chat, False, visit.id) if visit else None

    # -- replying -------------------------------------------------------------
    def discard_unread(self):
        """Read what was sent before answering: closing on unread data can lose the reply on Windows."""
        if self.unread:
            self.rfile.read(min(self.unread, MAX_JSON_BYTES))
            self.unread = 0

    def send(self, status, body=b"", kind="application/json", *, headers=(), cache="no-store", rules=APP_RULES):
        self.discard_unread()
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_security_headers(cache, rules)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def send_security_headers(self, cache="no-store", rules=APP_RULES):
        self.send_header("Content-Security-Policy", rules)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", cache)

    def send_page(self, html):
        self.send(200, html.encode(), "text/html; charset=utf-8")

    def set_cookie(self, name, value, seconds):
        # Secure when the private network's HTTPS is in front: plain http://127.0.0.1 on this PC has to work too.
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        return ("Set-Cookie", f"{name}={value}; Path=/; Max-Age={int(seconds)}; HttpOnly; SameSite=Strict{secure}")

    def json_body(self):
        try:
            if self.unread > MAX_JSON_BYTES:
                return None
            raw = self.rfile.read(self.unread)
            self.unread = 0
            value = json.loads(raw or b"{}")
            return value if isinstance(value, dict) else None
        except ValueError:
            return None

    # -- GET ------------------------------------------------------------------
    def do_GET(self):
        url = urlsplit(self.path)
        if self.send_public(url):
            return
        caller = self.caller()
        if url.path == "/api/guest/status":
            self.send(200, self.guest_status(caller))
        elif caller:
            self.send_private(url, caller)
        elif url.path == "/":
            self.send_page(pages.LOGIN_PAGE)
        else:
            self.send(401, {"error": "log in first"})

    def send_public(self, url):
        """What needs no login: a phone fetches the icon without a cookie, and none of it is private. True if it was
        sent."""
        icon = re.fullmatch(r"/icon-(\d+)\.png", url.path)
        if url.path == "/manifest.webmanifest":
            self.send(200, json.dumps(icons.MANIFEST).encode(), "application/manifest+json", cache=PUBLIC_CACHE)
        elif icon and int(icon[1]) in icons.ICON_SIZES:
            self.send(200, icons.icon_png(int(icon[1])), "image/png", cache=PUBLIC_CACHE)
        elif url.path == "/guest":  # holds nothing: the link's secret stays in the browser until "Start" sends it
            self.send_page(pages.GUEST_PAGE)
        else:
            return False
        return True

    def send_private(self, url, caller):
        if url.path == "/":
            self.send_page(
                pages.CHAT_PAGE if caller.owner else pages.CHAT_PAGE.replace("<body>", '<body class="guest">', 1)
            )
        elif url.path == "/api/events":
            self.events(url, caller.chat)
        elif url.path.startswith("/page/"):
            self.drawn_page(url.path[6:], caller.chat)
        elif url.path != "/api/guests":
            self.send(404, {"error": "not found"})
        elif caller.owner:
            self.send(200, {"guests": self.server.guests.listing(), "durations": guests.DURATIONS})
        else:
            self.send(403, {"error": "refused"})

    def guest_status(self, caller):
        if not caller or caller.owner:
            return {"guest": False, "owner": bool(caller)}
        return {"guest": True, "until": self.server.guests.visit(self.cookie(GUEST_COOKIE)).until}

    def events(self, url, chat):
        try:
            since = max(int(parse_qs(url.query).get("after", ["0"])[0]), 0)
        except ValueError:
            since = 0
        items, end = chat.events.after(since, wait=LONG_POLL_SECONDS)
        return self.send(200, {"events": items, "next": end, "busy": chat.busy.locked()})

    def drawn_page(self, token, chat):
        path = chat.pages.get(token)
        if not path or not path.is_file():
            return self.send(404, {"error": "that page is gone: open it again"})
        # The chart and graph pages draw with their own inline script. They may not contact anything.
        return self.send(
            200, path.read_bytes(), "text/html; charset=utf-8", rules=PAGE_RULES + "; frame-ancestors 'none'"
        )

    # -- POST -----------------------------------------------------------------
    def do_POST(self):
        try:
            self.unread = max(int(self.headers.get("Content-Length", "0")), 0)
        except ValueError:
            self.unread = 0
        url = urlsplit(self.path)
        # A plain cross-site form can't set this header, so another website can't act as you.
        if self.headers.get("X-Requested-With") != "amog":
            self.send(403, {"error": "refused"})
        elif url.path == "/api/login":
            self.login()
        elif url.path == "/api/guest/join":
            self.join()
        else:
            caller = self.caller()
            if caller:
                self.post_as(url, caller)
            else:
                self.send(401, {"error": "log in first"})

    def post_as(self, url, caller):
        """What a logged-in owner or a guest asks for. The owner's part stays closed to a guest, whatever their page
        shows."""
        shared = {
            "/api/logout": lambda: self.logout(caller),
            "/api/message": lambda: self.message(caller),
            "/api/speech": self.speech,
        }
        owner_only = {
            "/api/upload": lambda: self.upload(url, caller.chat),
            "/api/guests": self.create_guest,
            "/api/guests/cancel": self.cancel_guest,
        }
        if url.path in shared:
            shared[url.path]()
        elif url.path not in owner_only:
            self.send(404, {"error": "not found"})
        elif caller.owner:
            owner_only[url.path]()
        else:
            self.send(403, {"error": "That isn't available in a guest chat."})

    def login(self):
        body = self.json_body()
        result = self.server.guard.login(body.get("password")) if body else None
        if result == "locked":
            return self.send(
                429, {"error": f"Too many wrong passwords. Try again in {auth.LOCK_SECONDS // 60} minutes."}
            )
        if not result:
            return self.send(401, {"error": "Wrong password."})
        return self.send(200, {"ok": True}, headers=[self.set_cookie(OWNER_COOKIE, result, auth.SESSION_SECONDS)])

    def logout(self, caller):
        if caller.owner:
            self.server.guard.logout(caller.token)
            return self.send(200, {"ok": True}, headers=[self.set_cookie(OWNER_COOKIE, "", 0)])
        self.server.guests.cancel(caller.token)  # leaving ends the chat: the link has already been used
        return self.send(200, {"ok": True}, headers=[self.set_cookie(GUEST_COOKIE, "", 0)])

    def join(self):
        if self.server.guard.valid(self.cookie(OWNER_COOKIE)):  # opening your own link shouldn't use it up
            return self.send(
                409,
                {
                    "error": "You're logged in as the owner here. Send this link to your guest, or open it in another "
                    "browser."
                },
            )
        body = self.json_body()
        token = body.get("token") if body else None
        joined = self.server.guests.join(token) if isinstance(token, str) and token else None
        if not joined:
            return self.send(410, {"error": GUEST_ENDED})
        session, seconds = joined
        return self.send(200, {"ok": True}, headers=[self.set_cookie(GUEST_COOKIE, session, seconds)])

    def create_guest(self):
        body = self.json_body()
        minutes = body.get("minutes") if body else None
        if minutes not in guests.DURATIONS:
            return self.send(400, {"error": "Choose how long the link lasts."})
        made = self.server.guests.create(minutes)
        if not made:
            return self.send(
                429, {"error": f"You already have {guests.MAX_ACTIVE} active guest links. Cancel one first."}
            )
        visit_id, token, until = made
        return self.send(200, {"id": visit_id, "token": token, "until": until})

    def cancel_guest(self):
        body = self.json_body()
        visit_id = body.get("id") if body else None
        return self.send(200, {"ok": isinstance(visit_id, str) and self.server.guests.cancel(visit_id)})

    def message(self, caller):
        body = self.json_body()
        text = body.get("text") if body else None
        if not isinstance(text, str) or not text.strip():
            return self.send(400, {"error": "empty message"})
        if not caller.owner and len(text) > MAX_GUEST_MESSAGE:
            return self.send(413, {"error": f"Guest messages can be up to {MAX_GUEST_MESSAGE:,} characters."})
        message_id = caller.chat.submit(text.strip())
        return (
            self.send(200, {"id": message_id}) if message_id else self.send(409, {"error": "AMOG is still answering."})
        )

    def upload(self, url, chat):
        length = self.unread
        if not 0 < length <= MAX_UPLOAD_BYTES:
            return self.send(413, {"error": f"Files can be up to {MAX_UPLOAD_BYTES // 1_000_000} MB."})
        if chat.busy.locked():
            return self.send(409, {"error": "AMOG is still answering."})
        name = safe_name(parse_qs(url.query).get("name", ["upload"])[0])
        folder = Path(tempfile.mkdtemp(prefix="amog-upload-"))
        path = folder / name
        with path.open("wb") as f:
            while self.unread:
                piece = self.rfile.read(min(self.unread, 1 << 20))
                if not piece:
                    self.unread = 0
                    shutil.rmtree(folder, ignore_errors=True)
                    return self.send(400, {"error": "The upload was cut off."})
                f.write(piece)
                self.unread -= len(piece)
        # It's deleted once read: an open document stays in memory, and the upload isn't kept on this PC.
        message_id = chat.submit(f'/doc "{path}"', shown=f"\U0001f4ce {name}", cleanup=folder)
        if not message_id:
            shutil.rmtree(folder, ignore_errors=True)
            return self.send(409, {"error": "AMOG is still answering."})
        return self.send(200, {"id": message_id})

    def speech(self):
        body = self.json_body()
        text = body.get("text") if body else None
        if not isinstance(text, str) or not text.strip():
            return self.send(400, {"error": "nothing to say"})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_security_headers()
        self.end_headers()
        try:
            for clip in speech_clips(text[:20_000]):
                self.wfile.write((json.dumps({"audio": clip}) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionError):
            pass  # Stop was pressed: no more clips are made
        except Exception as e:  # the reply is still on screen, so a voice problem shouldn't look like a crash
            self.wfile.write((json.dumps({"error": str(e)}) + "\n").encode())
        return None


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A browser leaving mid-reply is normal. Anything else goes to a file: printed, it would land in the chat."""
        kind, error, _ = sys.exc_info()
        if not issubclass(kind, ConnectionError):
            with (config.BASE / "web_errors.log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M')} {kind.__name__}: {error}\n")


def serve(port=PORT):
    """The server on this PC only. The caller decides when to run it."""
    server = QuietServer((HOST, port), Handler)
    server.chat = chatroom.Chat()
    server.guard = auth.Guard()
    server.guests = guests.GuestBook(lambda: chatroom.Chat(GUEST))
    webbrowser.open = server.chat.open_page
    return server, server.chat, server.guard
