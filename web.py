#!/usr/bin/env python3
"""
AMOG in your browser, from any device: python web.py

  python web.py --set-password   choose the password (needed once, before the first start)
  python web.py --install        start it by itself when you sign in to Windows (--uninstall stops that)

It only listens on this PC (127.0.0.1). To reach it from elsewhere, use a private network such as Tailscale:
see "Using AMOG from anywhere" in the README. Don't expose it to the public internet.
"""
import base64
import getpass
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import url2pathname

import bot

HOST = "127.0.0.1"  # deliberately not configurable: reaching it from elsewhere goes through a private network
PORT = int(os.environ.get("AMOG_WEB_PORT", "8765"))
AUTH_FILE = bot.BASE / "web_auth.json"
TASK_NAME = "AMOG web"
PASSWORD_ROUNDS = 600_000
MIN_PASSWORD = 10
SESSION_SECONDS = 30 * 24 * 3600
MAX_FAILURES = 5  # wrong passwords in a row before logins pause
LOCK_SECONDS = 300
MAX_JSON_BYTES = 1_000_000
MAX_UPLOAD_BYTES = 25_000_000
MAX_EVENTS = 1500  # kept for reloads and other devices; the oldest go first
LONG_POLL_SECONDS = 25
PAGE_RULES = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
APP_RULES = PAGE_RULES.replace("img-src data:", "img-src data: 'self'") + "; manifest-src 'self'; connect-src 'self'; frame-ancestors 'none'"
ICON_SIZES = (64, 180, 192, 512)
BACKGROUND = "#0e0607"
# What a phone needs to make a home-screen app. It holds nothing private, so it's readable before logging in.
MANIFEST = {
    "name": "AMOG", "short_name": "AMOG", "id": "/", "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": BACKGROUND, "theme_color": BACKGROUND,
    "icons": [
        {"src": f"/icon-{size}.png", "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
        for size in (192, 512) for purpose in ("any", "maskable")
    ],
}


# ----------------------------------------------------------------------------
# Password and sessions
# ----------------------------------------------------------------------------
def hash_password(password, salt=None, rounds=PASSWORD_ROUNDS):
    salt = salt or secrets.token_bytes(16)
    return {"salt": salt.hex(), "rounds": rounds, "hash": hashlib.pbkdf2_hmac("sha256", password.encode(), salt, rounds).hex()}


def save_password(password):
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"use at least {MIN_PASSWORD} characters")
    temporary = AUTH_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(hash_password(password)), encoding="utf-8")
    os.replace(temporary, AUTH_FILE)


def password_matches(password):
    try:
        saved = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        attempt = hash_password(password, bytes.fromhex(saved["salt"]), saved["rounds"])["hash"]
    except (OSError, ValueError, KeyError, TypeError):
        return False  # no usable password file means nobody gets in
    return hmac.compare_digest(attempt, saved["hash"])


class Guard:
    """Logged-in sessions, and a pause after repeated wrong passwords."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sessions = {}  # token: when it expires; forgotten on restart, which only means logging in again
        self.failures = 0
        self.locked_until = 0.0

    def login(self, password):
        """A new session token; None if the password is wrong, or "locked" while logins are paused."""
        with self.lock:
            if time.time() < self.locked_until:
                return "locked"
        matched = isinstance(password, str) and password_matches(password)
        with self.lock:
            if not matched:
                self.failures += 1
                if self.failures >= MAX_FAILURES:
                    self.locked_until, self.failures = time.time() + LOCK_SECONDS, 0
                return None
            self.failures = 0
            token = secrets.token_urlsafe(32)
            self.sessions[token] = time.time() + SESSION_SECONDS
            return token

    def valid(self, token):
        with self.lock:
            return bool(token) and self.sessions.get(token, 0) > time.time()

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)


# ----------------------------------------------------------------------------
# The home-screen icon: AMOG's waves around its glowing core, drawn here so no image file is needed
# ----------------------------------------------------------------------------
ICONS = {}


def icon_png(size):
    """A square PNG. The artwork stays in the middle 80%, because Android may crop an icon to a circle."""
    if size not in ICONS:
        from PIL import Image, ImageChops, ImageDraw, ImageFilter

        big = 1024  # drawn large and shrunk, so the curves come out smooth at every size
        base = Image.new("RGB", (big, big), BACKGROUND)
        glow = Image.new("RGB", (big, big), (0, 0, 0))
        pen = ImageDraw.Draw(glow)
        pen.ellipse((212, 372, 812, 652), fill=(120, 52, 22))
        glow = glow.filter(ImageFilter.GaussianBlur(70))
        lines = Image.new("RGB", (big, big), (0, 0, 0))
        pen = ImageDraw.Draw(lines)
        for cycles, phase, height, color, width in (
            (1.5, 0.3, 225, (214, 80, 42), 13), (2.2, 2.0, 165, (245, 130, 60), 13), (1.1, 4.3, 125, (255, 179, 71), 15),
        ):
            points = []
            for i in range(241):
                u = i / 120 - 1
                fade = max(math.cos(u * math.pi / 2), 0) ** 1.3
                points.append((512 + u * 400, 512 + math.sin(u * math.pi * 2 * cycles + phase) * height * fade))
            pen.line(points, fill=color, width=width, joint="curve")
        lines = lines.filter(ImageFilter.GaussianBlur(1.2))
        core = Image.new("RGB", (big, big), (0, 0, 0))
        ImageDraw.Draw(core).ellipse((412, 412, 612, 612), fill=(255, 150, 60))
        core = core.filter(ImageFilter.GaussianBlur(42))
        ImageDraw.Draw(core).ellipse((462, 462, 562, 562), fill=(255, 238, 200))
        core = core.filter(ImageFilter.GaussianBlur(11))
        for layer in (glow, lines, core):
            base = ImageChops.add(base, layer)
        buffer = io.BytesIO()
        base.resize((size, size), Image.LANCZOS).save(buffer, "PNG")
        ICONS[size] = buffer.getvalue()
    return ICONS[size]


# ----------------------------------------------------------------------------
# One AMOG, shared by every device logged in
# ----------------------------------------------------------------------------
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
            return self.items[max(n - self.base, 0):], self.base + len(self.items)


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
    def __init__(self):
        self.events = Events()
        self.bot = bot.Bot()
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
        self.events.add("image", data=base64.b64encode(buffer.getvalue()).decode("ascii"), caption=f"{title} · {source}")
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
        before = self.bot.history[-1] if self.bot.history else None
        try:
            if not self.bot.handle(text):
                # Closing AMOG from a phone would leave no way to start it again from there.
                print("bot> The web version keeps running, so you can come back any time.")
        except Exception as e:  # keep the page usable if a command crashes
            print(f"\nError: {e}")
        finally:
            if cleanup:
                shutil.rmtree(cleanup, ignore_errors=True)
        last = self.bot.history[-1] if self.bot.history else None
        reply = last["content"] if last is not None and last is not before and last["role"] == "assistant" else None
        self.events.add("done", id=message_id, reply=reply)
        self.events.add("busy", busy=False)
        self.busy.release()


def speech_clips(text):
    """Base64 WAV clips, one per sentence, as they're made. Uses the same voices and text cleanup as the window."""
    import gui

    with SPEECH_LOCK:
        for lang, part in gui.language_runs(gui.speech_text(text)):
            name, speaker = gui.VOICES[lang]
            voice = gui.load_voice(name)
            if not voice:
                continue
            config = gui.synth_config(voice, speaker)
            for chunk in voice.synthesize(part, syn_config=config):
                rate = voice.config.sample_rate
                gap = bytes(2 * int(rate * gui.SENTENCE_GAP))
                yield base64.b64encode(gui.wav_bytes(chunk.audio_int16_bytes + gap, rate)).decode("ascii")


SPEECH_LOCK = threading.Lock()


# ----------------------------------------------------------------------------
# The web server
# ----------------------------------------------------------------------------
def safe_name(name):
    """A file name with no folders or odd characters in it."""
    name = re.sub(r"[^\w. -]", "_", Path(str(name).replace("\\", "/")).name).strip(" .")
    return name[:120] or "upload"


def make_handler(chat, guard):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"  # each reply ends by closing, which is what lets speech stream with no extra code
        server_version = "AMOG"
        sys_version = ""

        def log_message(self, *args):
            pass  # nothing about what you're asking should end up in a log

        def token(self):
            for part in self.headers.get("Cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == "amog_session":
                    return value
            return None

        def send(self, status, body=b"", kind="application/json", headers=(), cache="no-store"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_security_headers(cache)
            for name, value in headers:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def send_security_headers(self, cache="no-store"):
            self.send_header("Content-Security-Policy", APP_RULES)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", cache)

        def session_cookie(self, value, seconds):
            # Secure when the private network's HTTPS is in front: plain http://127.0.0.1 on this PC has to work too.
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            return ("Set-Cookie", f"amog_session={value}; Path=/; Max-Age={seconds}; HttpOnly; SameSite=Strict{secure}")

        def json_body(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 <= length <= MAX_JSON_BYTES:
                    return None
                value = json.loads(self.rfile.read(length) or b"{}")
                return value if isinstance(value, dict) else None
            except ValueError:
                return None

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/manifest.webmanifest":
                return self.send(200, json.dumps(MANIFEST).encode(), "application/manifest+json", cache="public, max-age=86400")
            icon = re.fullmatch(r"/icon-(\d+)\.png", url.path)
            if icon and int(icon[1]) in ICON_SIZES:
                return self.send(200, icon_png(int(icon[1])), "image/png", cache="public, max-age=86400")
            if not guard.valid(self.token()):
                if url.path == "/":
                    return self.send(200, LOGIN_PAGE.encode(), "text/html; charset=utf-8")
                return self.send(401, {"error": "log in first"})
            if url.path == "/":
                return self.send(200, CHAT_PAGE.encode(), "text/html; charset=utf-8")
            if url.path == "/api/events":
                try:
                    since = max(int(parse_qs(url.query).get("after", ["0"])[0]), 0)
                except ValueError:
                    since = 0
                items, end = chat.events.after(since, wait=LONG_POLL_SECONDS)
                return self.send(200, {"events": items, "next": end, "busy": chat.busy.locked()})
            if url.path.startswith("/page/"):
                path = chat.pages.get(url.path[6:])
                if not path or not path.is_file():
                    return self.send(404, {"error": "that page is gone: open it again"})
                # The chart and graph pages draw with their own inline script. They may not contact anything.
                body = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Content-Security-Policy", PAGE_RULES + "; frame-ancestors 'none'")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return None
            return self.send(404, {"error": "not found"})

        def do_POST(self):
            # A plain cross-site form can't set this header, so another website can't act as you.
            if self.headers.get("X-Requested-With") != "amog":
                return self.send(403, {"error": "refused"})
            url = urlsplit(self.path)
            if url.path == "/api/login":
                body = self.json_body()
                result = guard.login(body.get("password")) if body else None
                if result == "locked":
                    return self.send(429, {"error": f"Too many wrong passwords. Try again in {LOCK_SECONDS // 60} minutes."})
                if not result:
                    return self.send(401, {"error": "Wrong password."})
                return self.send(200, {"ok": True}, headers=[self.session_cookie(result, SESSION_SECONDS)])
            token = self.token()
            if not guard.valid(token):
                return self.send(401, {"error": "log in first"})
            if url.path == "/api/logout":
                guard.logout(token)
                return self.send(200, {"ok": True}, headers=[self.session_cookie("", 0)])
            if url.path == "/api/message":
                body = self.json_body()
                text = body.get("text") if body else None
                if not isinstance(text, str) or not text.strip():
                    return self.send(400, {"error": "empty message"})
                message_id = chat.submit(text.strip())
                return self.send(200, {"id": message_id}) if message_id else self.send(409, {"error": "AMOG is still answering."})
            if url.path == "/api/upload":
                return self.upload(url)
            if url.path == "/api/speech":
                return self.speech()
            return self.send(404, {"error": "not found"})

        def upload(self, url):
            try:
                length = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                length = -1
            if not 0 < length <= MAX_UPLOAD_BYTES:
                return self.send(413, {"error": f"Files can be up to {MAX_UPLOAD_BYTES // 1_000_000} MB."})
            if chat.busy.locked():
                return self.send(409, {"error": "AMOG is still answering."})
            name = safe_name(parse_qs(url.query).get("name", ["upload"])[0])
            folder = Path(tempfile.mkdtemp(prefix="amog-upload-"))
            path = folder / name
            with path.open("wb") as f:
                left = length
                while left:
                    piece = self.rfile.read(min(left, 1 << 20))
                    if not piece:
                        shutil.rmtree(folder, ignore_errors=True)
                        return self.send(400, {"error": "The upload was cut off."})
                    f.write(piece)
                    left -= len(piece)
            # It's deleted once read: an open document stays in memory, and the upload isn't kept on this PC.
            message_id = chat.submit(f'/doc "{path}"', shown=f"\U0001F4CE {name}", cleanup=folder)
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

    return Handler


class QuietServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A browser leaving mid-reply is normal. Anything else goes to a file: printed, it would land in the chat."""
        kind, error, _ = sys.exc_info()
        if not issubclass(kind, ConnectionError):
            with (bot.BASE / "web_errors.log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M')} {kind.__name__}: {error}\n")


def serve(port=PORT):
    """The server on this PC only. The caller decides when to run it."""
    chat = Chat()
    guard = Guard()
    webbrowser.open = chat.open_page
    return QuietServer((HOST, port), make_handler(chat, guard)), chat, guard


def run_server():
    if not AUTH_FILE.exists():
        raise SystemExit("Choose a password first:  python web.py --set-password")
    server, chat, _ = serve()
    threading.Thread(target=bot.warm_up, daemon=True).start()
    if sys.stdout:
        print(f"AMOG is ready at http://{HOST}:{PORT}  (Ctrl+C to stop)", flush=True)
    sys.stdout = ChatOutput(chat.events)
    server.serve_forever()


def install():
    if not AUTH_FILE.exists():
        raise SystemExit("Choose a password first:  python web.py --set-password")
    runner = Path(sys.executable).with_name("pythonw.exe")
    script = (
        f"$a = New-ScheduledTaskAction -Execute '{runner}' -Argument '\"{Path(__file__).resolve()}\"' -WorkingDirectory '{bot.BASE}';"
        "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME;"
        "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero);"
        f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $a -Trigger $t -Settings $s -Force | Out-Null;"
        f"Start-ScheduledTask -TaskName '{TASK_NAME}'"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    print(f"Started. '{TASK_NAME}' now starts when you sign in to Windows. Stop it with: python web.py --uninstall")


def uninstall():
    script = f"Stop-ScheduledTask -TaskName '{TASK_NAME}'; Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false"
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    print("Stopped.")


def set_password():
    first = getpass.getpass(f"New password (at least {MIN_PASSWORD} characters): ")
    if first != getpass.getpass("Again: "):
        raise SystemExit("Those didn't match, so nothing changed.")
    try:
        save_password(first)
    except ValueError as e:
        raise SystemExit(f"Nothing changed: {e}.")
    print("Saved. Only a salted hash is stored. Restart AMOG if it's running, to log out other devices.")


BASE_STYLE = """
:root{color-scheme:dark;--bg:#0e0607;--panel:#1a0e0b;--edge:#331d15;--text:#f6e7dc;--dim:#a08474;--accent:#ffb347;--button:#1f120e;--hover:#352019;--you:#3a2016}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
button{font:inherit;color:var(--text);background:var(--button);border:0;border-radius:8px;cursor:pointer}
button:hover:not(:disabled){background:var(--hover)}button:disabled{opacity:.45;cursor:not-allowed}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
"""

APP_LINKS = """<meta name="theme-color" content="#0e0607"><link rel="manifest" href="/manifest.webmanifest">
<link rel="icon" type="image/png" sizes="64x64" href="/icon-64.png"><link rel="apple-touch-icon" href="/icon-180.png">"""

LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>AMOG</title>""" + APP_LINKS + """<style>""" + BASE_STYLE + """
body{display:flex;align-items:center;justify-content:center;padding:20px}
form{width:100%;max-width:340px;text-align:center}h1{font-size:30px;margin:0 0 18px}
input{width:100%;font:inherit;font-size:16px;color:var(--text);background:var(--panel);border:1px solid var(--edge);border-radius:12px;padding:12px 14px}
button{width:100%;margin-top:10px;padding:12px;background:var(--accent);color:#1a0e0b;font-weight:600}button:hover:not(:disabled){background:var(--accent)}
#error{min-height:24px;margin-top:10px;color:#ff9c8a}
</style></head><body><form id="f"><h1>AMOG</h1>
<label for="p" style="position:absolute;left:-9999px">Password</label>
<input id="p" type="password" placeholder="Password" autocomplete="current-password" autofocus required>
<button id="b">Log in</button><div id="error" role="alert"></div></form>
<script>
document.getElementById("f").addEventListener("submit", async ev => {
  ev.preventDefault();
  const b = document.getElementById("b"), e = document.getElementById("error");
  b.disabled = true; e.textContent = "";
  try {
    const r = await fetch("/api/login", {method: "POST", headers: {"X-Requested-With": "amog"}, body: JSON.stringify({password: document.getElementById("p").value})});
    if (r.ok) return location.reload();
    e.textContent = (await r.json()).error;
  } catch { e.textContent = "Can't reach AMOG."; }
  b.disabled = false;
});
</script></body></html>"""

CHAT_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>AMOG</title>""" + APP_LINKS + """<style>""" + BASE_STYLE + """
body{display:flex;flex-direction:column;height:100dvh;overflow:hidden;padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
header{flex:none;text-align:center;position:relative}
canvas{display:block;width:100%;height:var(--wave,clamp(84px,20vh,190px))}
body.compact h1{display:none}body.compact #status{padding-top:6px}
#handle{flex:none;height:22px;display:flex;align-items:center;justify-content:center;cursor:row-resize;touch-action:none;user-select:none;-webkit-user-select:none}
#handle span{display:block;width:46px;height:4px;border-radius:2px;background:var(--dim)}#handle:hover span,#handle.dragging span,#handle:focus-visible span{background:var(--accent)}
h1{margin:-8px 0 0;font-size:22px;font-weight:600}#status{color:var(--dim);font-size:13px;min-height:20px}
#logout{position:absolute;top:8px;right:12px;background:none;color:var(--dim);font-size:13px;padding:6px 8px}
#controls{flex:none;display:flex;flex-wrap:wrap;justify-content:center;gap:5px;padding:6px 12px 0}
#controls button{padding:6px 11px;font-size:13px;min-height:34px}#controls button[aria-pressed=true]{color:var(--accent)}
#log{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;padding:6px max(16px,calc((100vw - 820px)/2)) 10px}
.you{display:flex;flex-direction:column;align-items:flex-end;margin:12px 0 2px}
.bubble{background:var(--you);padding:8px 14px;border-radius:14px;max-width:85%;white-space:pre-wrap;overflow-wrap:anywhere}
.amog{white-space:pre-wrap;overflow-wrap:anywhere;margin:8px 0 2px}
.amog a{color:var(--accent)}.copy{background:none;color:var(--dim);font-size:12px;padding:2px 4px;margin-top:1px;min-height:0}
figure{margin:10px 0}figure img{display:block;max-width:100%;height:auto;border-radius:8px}figcaption{color:var(--dim);font-size:12.5px;margin-top:3px;overflow-wrap:anywhere}
.open{display:inline-block;padding:8px 14px;margin:8px 0;border-radius:8px;background:var(--button);color:var(--accent);text-decoration:none}
#pill{flex:none;display:flex;align-items:flex-end;gap:4px;margin:6px max(14px,calc((100vw - 820px)/2)) 12px;padding:6px;background:var(--panel);border:1px solid var(--edge);border-radius:26px}
#pill button{width:40px;height:40px;flex:none;border-radius:50%;background:none;font-size:24px;line-height:1}
#send{background:var(--accent)!important;color:#1a0e0b!important;font-size:17px!important}#send:disabled{background:var(--edge)!important}
textarea{flex:1;min-width:0;font:inherit;font-size:16px;color:var(--text);background:none;border:0;outline:0;resize:none;padding:8px 4px;max-height:140px}
</style></head><body>
<header><canvas id="orb" aria-hidden="true"></canvas><h1>AMOG</h1><div id="status" role="status">Connecting...</div><button id="logout">Log out</button></header>
<div id="controls" role="group" aria-label="Voice and graphs">
<button id="voice"></button><button id="back">Back</button><button id="pause">Pause</button><button id="skip">Skip</button><button id="stop">Stop</button><button id="replay">Replay</button><button id="graphs">Graphs</button></div>
<div id="handle" role="separator" aria-orientation="horizontal" aria-label="Resize the wave" aria-valuemin="0" tabindex="0" title="Drag to resize the wave. Double-click to reset."><span></span></div>
<main id="log" aria-live="polite"></main>
<form id="pill"><button type="button" id="add" aria-label="Add a document or picture" title="Add a document or picture">+</button>
<input id="file" type="file" hidden accept=".pdf,.docx,.txt,.md,.csv,.json,.log,.png,.jpg,.jpeg,.webp">
<textarea id="text" rows="1" placeholder="Message AMOG" aria-label="Message"></textarea>
<button id="send" aria-label="Send">&#10148;</button></form>
<script>
"use strict";
const $ = id => document.getElementById(id);
const log = $("log"), text = $("text");
let last = 0, busy = false, current = null, mine = null, firstLoad = true, orbState = "idle";
const post = (url, body, extra = {}) => fetch(url, {method: "POST", headers: {"X-Requested-With": "amog", ...extra}, body});
const nearEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight < 140;
const add = node => { const follow = nearEnd(); log.append(node); if (follow) log.scrollTop = log.scrollHeight; };

// Everything from AMOG or the web goes in as text, never as HTML, so nothing in it can run here.
function fill(node, raw) {
  node.replaceChildren();
  const pattern = /(\\*\\*[^*\\n]+\\*\\*)|(https?:\\/\\/[^\\s)\\]>"'*]+)/g;
  let at = 0, m;
  while ((m = pattern.exec(raw))) {
    node.append(raw.slice(at, m.index));
    if (m[1]) { const b = document.createElement("b"); b.textContent = m[1].slice(2, -2); node.append(b); }
    else { const a = document.createElement("a"); a.textContent = m[2]; a.href = m[2]; a.target = "_blank"; a.rel = "noopener noreferrer"; node.append(a); }
    at = m.index + m[0].length;
  }
  node.append(raw.slice(at));
}
function copyButton(getText) {
  const b = document.createElement("button"); b.className = "copy"; b.textContent = "Copy";
  b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(getText()); }
    catch { const t = document.createElement("textarea"); t.value = getText(); document.body.append(t); t.select(); document.execCommand("copy"); t.remove(); }
    b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy"; }, 1200);
  });
  return b;
}
function show(ev) {
  if (ev.kind === "you") {
    current = null;
    const row = document.createElement("div"); row.className = "you";
    const bubble = document.createElement("div"); bubble.className = "bubble"; bubble.textContent = ev.text;
    row.append(bubble, copyButton(() => ev.text)); add(row);
  } else if (ev.kind === "text") {
    if (!current) { current = document.createElement("div"); current.className = "amog"; current.raw = ""; add(current); }
    const follow = nearEnd();
    current.raw += ev.text; fill(current, current.raw.replace(/^\\n+/, ""));
    if (follow) log.scrollTop = log.scrollHeight;
  } else if (ev.kind === "image") {
    current = null;
    const f = document.createElement("figure"), i = document.createElement("img"), c = document.createElement("figcaption");
    i.src = "data:image/jpeg;base64," + ev.data; i.alt = ev.caption; c.textContent = ev.caption; f.append(i, c); add(f);
  } else if (ev.kind === "open") {
    current = null;
    const a = document.createElement("a"); a.className = "open"; a.href = ev.url; a.target = "_blank"; a.rel = "noopener"; a.textContent = "Open: " + ev.title; add(a);
  } else if (ev.kind === "done") {
    if (ev.reply) { const copy = ev.reply; add(copyButton(() => copy)); }
    current = null;
    if (ev.id === mine && ev.reply) speak(ev.reply);
  }
}
function setBusy(value) {
  busy = value; orbState = value ? "thinking" : (speaking() ? "speaking" : "idle");
  $("send").disabled = $("add").disabled = $("graphs").disabled = value;
  $("status").textContent = value ? "Thinking..." : "Online";
}
async function follow() {
  let failures = 0;
  for (;;) {
    try {
      const r = await fetch("/api/events?after=" + last);
      if (r.status === 401) return location.reload();
      const data = await r.json();
      if (data.next < last) { last = 0; log.replaceChildren(); continue; }
      data.events.forEach(ev => { if (ev.kind === "busy") return; show(ev); });
      last = data.next; setBusy(data.busy); failures = 0;
      if (firstLoad) { firstLoad = false; log.scrollTop = log.scrollHeight; }
    } catch {
      failures++; $("status").textContent = "Reconnecting...";
      await new Promise(done => setTimeout(done, Math.min(1000 * failures, 8000)));
    }
  }
}
async function send(message) {
  setBusy(true);
  try {
    const r = await post("/api/message", JSON.stringify({text: message}));
    const data = await r.json();
    if (r.ok) mine = data.id; else { $("status").textContent = data.error; }
  } catch { setBusy(false); $("status").textContent = "Can't reach AMOG. Your message wasn't sent."; text.value = text.value || message; }
}
$("pill").addEventListener("submit", ev => {
  ev.preventDefault();
  const message = text.value.trim();
  if (!message || busy) return;
  unlockAudio(); stopSpeech();
  text.value = ""; text.style.height = "auto";
  send(message);
});
text.addEventListener("keydown", ev => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("pill").requestSubmit(); } });
text.addEventListener("input", () => { text.style.height = "auto"; text.style.height = text.scrollHeight + "px"; });
$("add").addEventListener("click", () => { unlockAudio(); $("file").click(); });
$("file").addEventListener("change", async () => {
  const file = $("file").files[0]; $("file").value = "";
  if (!file) return;
  stopSpeech(); setBusy(true); $("status").textContent = "Sending " + file.name + "...";
  try {
    const r = await post("/api/upload?name=" + encodeURIComponent(file.name), file, {"Content-Type": "application/octet-stream"});
    const data = await r.json();
    if (r.ok) mine = data.id; else { setBusy(false); $("status").textContent = data.error; }
  } catch { setBusy(false); $("status").textContent = "The upload failed."; }
});
$("graphs").addEventListener("click", () => { if (!busy) send("/dashboard"); });
$("logout").addEventListener("click", async () => { await post("/api/logout", "{}"); location.reload(); });

// Voice: made on the server one sentence at a time, played here, so it works on a phone too.
let audio = null, clips = [], index = 0, source = null, reader = null, lastSpoken = "", paused = false, voiceOn = true, session = 0;
try { voiceOn = localStorage.getItem("amogVoice") !== "off"; } catch {}
const speaking = () => !!source;
function drawVoice() { $("voice").textContent = voiceOn ? "Voice on" : "Voice off"; $("voice").setAttribute("aria-pressed", voiceOn); $("pause").textContent = paused ? "Resume" : "Pause"; }
function unlockAudio() { audio ||= new (window.AudioContext || window.webkitAudioContext)(); if (audio.state === "suspended" && !paused) audio.resume(); }
function playNext() {
  if (source || paused || index >= clips.length || !audio) return;
  source = audio.createBufferSource(); source.buffer = clips[index]; source.connect(audio.destination);
  const playing = source, mineNow = session;
  source.onended = () => { if (playing !== source) return; source = null; if (mineNow !== session) return; index++; playNext(); if (!source && !busy) orbState = "idle"; };
  source.start(); orbState = "speaking";
}
function halt() { if (source) { const s = source; source = null; s.onended = null; try { s.stop(); } catch {} } }
function stopSpeech() { session++; halt(); clips = []; index = 0; paused = false; if (audio && audio.state === "suspended") audio.resume(); if (reader) { reader.cancel().catch(() => {}); reader = null; } if (!busy) orbState = "idle"; drawVoice(); }
async function speak(words) {
  lastSpoken = words;
  if (!voiceOn) return;
  stopSpeech();
  unlockAudio();
  const mineNow = session;
  try {
    const r = await post("/api/speech", JSON.stringify({text: words}));
    reader = r.body.getReader();
    const decoder = new TextDecoder(); let buffer = "";
    for (;;) {
      const {value, done} = await reader.read();
      if (done || mineNow !== session) break;
      buffer += decoder.decode(value, {stream: true});
      const lines = buffer.split("\\n"); buffer = lines.pop();
      for (const line of lines) {
        const item = JSON.parse(line);
        if (!item.audio) continue;
        const bytes = Uint8Array.from(atob(item.audio), c => c.charCodeAt(0));
        const decoded = await audio.decodeAudioData(bytes.buffer);
        if (mineNow !== session) return;
        clips.push(decoded); playNext();
      }
    }
  } catch { /* the words are still on screen */ }
}
$("voice").addEventListener("click", () => { unlockAudio(); voiceOn = !voiceOn; try { localStorage.setItem("amogVoice", voiceOn ? "on" : "off"); } catch {} if (!voiceOn) stopSpeech(); drawVoice(); });
$("stop").addEventListener("click", stopSpeech);
$("replay").addEventListener("click", () => { unlockAudio(); if (lastSpoken) { const was = voiceOn; voiceOn = true; speak(lastSpoken); voiceOn = was; } });
$("pause").addEventListener("click", async () => { if (!audio) return; paused = !paused; if (paused) await audio.suspend(); else { await audio.resume(); playNext(); } drawVoice(); });
$("skip").addEventListener("click", () => { if (!source && index >= clips.length) return; halt(); index = Math.min(index + 1, clips.length); playNext(); });
$("back").addEventListener("click", () => { if (!clips.length) return; halt(); index = Math.max(index - 1, 0); playNext(); });
drawVoice();

// The entity: the window's warm waves around a glowing core, livelier while it talks or thinks.
const orb = $("orb"), pen = orb.getContext("2d");
const waves = [[1.1, .9, 0, "255,179,71"], [1.6, -1.2, 1.3, "245,130,60"], [2.3, 1.5, 2.6, "230,90,50"], [.8, -.7, 4, "255,210,140"], [3.1, 1.9, 5.1, "255,150,70"]];
const motes = Array.from({length: 46}, () => ({x: Math.random(), y: Math.random(), r: .4 + Math.random() * 1.3, s: .3 + Math.random() * .7}));
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
let level = .5, clock = 0, previous = 0;
function frame(now) {
  const dt = Math.min((now - previous) / 1000, .1) || 0; previous = now;
  const goal = {idle: .55, thinking: .4, speaking: 1.15}[orbState], pace = {idle: 1, thinking: 2.6, speaking: 2.2}[orbState];
  level += (goal - level) * Math.min(dt * 3, 1); clock += dt * pace;
  const ratio = devicePixelRatio || 1, W = orb.clientWidth, H = orb.clientHeight;
  if (!H) { if (!still) requestAnimationFrame(frame); return; } // shrunk away: nothing to draw
  if (orb.width !== Math.round(W * ratio) || orb.height !== Math.round(H * ratio)) { orb.width = Math.round(W * ratio); orb.height = Math.round(H * ratio); }
  pen.setTransform(ratio, 0, 0, ratio, 0, 0); pen.clearRect(0, 0, W, H);
  const cx = W / 2, cy = H / 2, span = Math.min(W * .46, 430), height = H * .42;
  const pulse = 1 + .08 * Math.sin(clock * (orbState === "speaking" ? 5 : 2));
  let glow = pen.createRadialGradient(cx, cy, 0, cx, cy, span);
  glow.addColorStop(0, "rgba(255,160,70,.34)"); glow.addColorStop(.35, "rgba(190,80,35,.13)"); glow.addColorStop(1, "rgba(14,6,7,0)");
  pen.save(); pen.translate(cx, cy); pen.scale(1, H / span * .62); pen.translate(-cx, -cy); pen.fillStyle = glow; pen.beginPath(); pen.arc(cx, cy, span, 0, 7); pen.fill(); pen.restore();
  pen.globalCompositeOperation = "lighter";
  for (const m of motes) { const x = ((m.x + clock * .012 * m.s) % 1) * W, y = m.y * H + Math.sin(clock * m.s + m.x * 9) * 5; pen.fillStyle = `rgba(255,190,120,${.15 + .4 * m.s * level})`; pen.beginPath(); pen.arc(x, y, m.r, 0, 7); pen.fill(); }
  for (const [freq, speed, phase, color] of waves) {
    pen.beginPath();
    for (let i = 0; i <= 90; i++) {
      const u = i / 90 * 2 - 1, fade = Math.pow(Math.cos(u * Math.PI / 2), 1.6);
      const y = cy + Math.sin(u * 7 * freq + clock * speed + phase) * height * level * fade * (.45 + .25 * Math.sin(clock * .7 + phase));
      i ? pen.lineTo(cx + u * span, y) : pen.moveTo(cx + u * span, y);
    }
    pen.strokeStyle = `rgba(${color},.75)`; pen.lineWidth = 1.6; pen.stroke();
  }
  const r = Math.max(9, H * .1) * pulse;
  const core = pen.createRadialGradient(cx, cy, 0, cx, cy, r * 2.2);
  core.addColorStop(0, "rgba(255,245,215,1)"); core.addColorStop(.35, "rgba(255,190,100,.85)"); core.addColorStop(1, "rgba(255,130,50,0)");
  pen.fillStyle = core; pen.beginPath(); pen.arc(cx, cy, r * 2.2, 0, 7); pen.fill();
  pen.globalCompositeOperation = "source-over";
  if (!still) requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// The handle under the buttons: drag the wave bigger or smaller, down to nothing, for more room for the chat.
const handle = $("handle"), root = document.documentElement;
const waveMax = () => Math.round(innerHeight * .5);
function setWave(px, save = true) {
  const keep = nearEnd();
  px = Math.round(Math.min(Math.max(px, 0), waveMax()));
  if (px < 28) px = 0; // too small to show anything, so it closes
  root.style.setProperty("--wave", px + "px");
  document.body.classList.toggle("compact", px < 56);
  handle.setAttribute("aria-valuemax", waveMax()); handle.setAttribute("aria-valuenow", px);
  if (keep) log.scrollTop = log.scrollHeight;
  if (still) requestAnimationFrame(frame);
  if (save) try { localStorage.setItem("amogWave", px); } catch {}
}
function resetWave() {
  root.style.removeProperty("--wave"); document.body.classList.remove("compact");
  try { localStorage.removeItem("amogWave"); } catch {}
  handle.setAttribute("aria-valuemax", waveMax()); handle.setAttribute("aria-valuenow", orb.clientHeight);
  if (still) requestAnimationFrame(frame);
}
let dragFrom = null;
handle.addEventListener("pointerdown", ev => { handle.setPointerCapture(ev.pointerId); dragFrom = {y: ev.clientY, height: orb.clientHeight}; handle.classList.add("dragging"); ev.preventDefault(); });
handle.addEventListener("pointermove", ev => { if (dragFrom) setWave(dragFrom.height + ev.clientY - dragFrom.y); });
const endDrag = () => { dragFrom = null; handle.classList.remove("dragging"); };
handle.addEventListener("pointerup", endDrag); handle.addEventListener("pointercancel", endDrag);
handle.addEventListener("dblclick", resetWave);
handle.addEventListener("keydown", ev => {
  const step = {ArrowUp: -24, ArrowDown: 24}[ev.key];
  if (step) { setWave(orb.clientHeight + step); ev.preventDefault(); }
  else if (ev.key === "Home") { setWave(0); ev.preventDefault(); }
  else if (ev.key === "End") { setWave(waveMax()); ev.preventDefault(); }
});
addEventListener("resize", () => { if (root.style.getPropertyValue("--wave")) setWave(orb.clientHeight, false); });
let savedWave = null;
try { savedWave = localStorage.getItem("amogWave"); } catch {}
if (savedWave !== null && !isNaN(+savedWave)) setWave(+savedWave, false); else resetWave();
setBusy(false);
follow();
</script></body></html>"""


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "--set-password":
        set_password()
    elif command == "--install":
        install()
    elif command == "--uninstall":
        uninstall()
    elif command:
        print(__doc__)
    else:
        run_server()
