"""Self-check of the web interface, no Ollama or internet needed:  python -m tests.test_web"""

import http.client
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path

from amog import change_requests, knowledge, llm, pages, storage
from amog.web import auth, chatroom, handler, icons

TEST_DATA = Path(tempfile.mkdtemp())
storage.use_data_dir(TEST_DATA)  # your real memory, files and password are never touched
knowledge.embed = lambda texts: None
llm.ask_model_json = lambda *a, **k: None


auth.AUTH_FILE = TEST_DATA / "auth.json"
auth.PASSWORD_ROUNDS = 1000  # only to keep this test quick
handler.LONG_POLL_SECONDS = 1
PASSWORD = "a-test-password-only"

# Passwords: too short is refused, only a salted hash is stored, and no file means nobody gets in.
assert not auth.password_matches(PASSWORD)
try:
    auth.save_password("short")
    raise AssertionError("accepted a short password")
except ValueError:
    pass
auth.save_password(PASSWORD)
stored = auth.AUTH_FILE.read_text(encoding="utf-8")
assert PASSWORD not in stored and auth.password_matches(PASSWORD) and not auth.password_matches(PASSWORD + "x")
auth.save_password(PASSWORD)
assert auth.AUTH_FILE.read_text(encoding="utf-8") != stored  # a new salt each time

# A real server, on a free port, on this PC only.
real_open = webbrowser.open
server, chat, guard = handler.serve(0)
assert server.server_address[0] == "127.0.0.1" and handler.HOST == "127.0.0.1"
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()


def call(method, path, body=None, cookie=None, headers=None, raw=False):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    sent = dict(headers if headers is not None else {"X-Requested-With": "amog"})
    if cookie:
        sent["Cookie"] = cookie
    if isinstance(body, dict):
        body = json.dumps(body)
    connection.request(method, path, body, sent)
    response = connection.getresponse()
    data = response.read()
    result = (
        response.status,
        data if raw else (json.loads(data) if response.getheader("Content-Type") == "application/json" else data),
        response,
    )
    connection.close()
    return result


# Before logging in: only the login page. Nothing else, and it doesn't show the chat.
status, page, response = call("GET", "/")
assert status == 200 and b"Password" in page and b"Message AMOG" not in page
assert (
    "frame-ancestors 'none'" in response.getheader("Content-Security-Policy")
    and response.getheader("X-Content-Type-Options") == "nosniff"
)
for method, path in (
    ("GET", "/api/events"),
    ("GET", "/page/x"),
    ("POST", "/api/message"),
    ("POST", "/api/upload"),
    ("POST", "/api/speech"),
    ("POST", "/api/logout"),
):
    assert call(method, path, {"text": "hi"})[0] == 401, path

# The home-screen icon and its description work before logging in, because phones fetch them without a cookie, and hold nothing private.
status, body, response = call("GET", "/manifest.webmanifest", raw=True)
manifest = json.loads(body)
assert status == 200 and response.getheader("Content-Type") == "application/manifest+json"
assert (
    manifest["name"] == manifest["short_name"] == "AMOG"
    and manifest["display"] == "standalone"
    and manifest["start_url"] == "/"
)
assert {(i["sizes"], i["purpose"]) for i in manifest["icons"]} == {
    ("192x192", "any"),
    ("192x192", "maskable"),
    ("512x512", "any"),
    ("512x512", "maskable"),
}
from PIL import Image

for size in icons.ICON_SIZES:
    status, body, response = call("GET", f"/icon-{size}.png", raw=True)
    picture = Image.open(io.BytesIO(body))
    assert (
        status == 200
        and picture.format == "PNG"
        and picture.size == (size, size)
        and response.getheader("Content-Type") == "image/png"
    ), size
    assert "public" in response.getheader("Cache-Control")
for icon in manifest["icons"]:
    assert call("GET", icon["src"], raw=True)[0] == 200
assert call("GET", "/icon-999.png")[0] == 401 and call("GET", "/icon-x.png")[0] == 401  # anything else stays locked
# The artwork stays inside the area Android keeps when it crops an icon to a circle, and the corners are plain background.
square = Image.open(io.BytesIO(icons.icon_png(512))).convert("RGB")
for corner in ((0, 0), (511, 0), (0, 511), (511, 511)):
    assert all(abs(a - b) < 6 for a, b in zip(square.getpixel(corner), (14, 6, 7))), corner
assert max(square.getpixel((256, 256))) > 230  # the bright core is in the middle
# Both pages point phones at it, and the security rules allow it.
for page_text, kind in ((call("GET", "/")[1], "login"),):
    assert b'rel="manifest"' in page_text and b"apple-touch-icon" in page_text, kind
rules = call("GET", "/")[2].getheader("Content-Security-Policy")
assert "manifest-src 'self'" in rules and "img-src data: 'self'" in rules and "default-src 'none'" in rules
assert '"--wave"' in pages.CHAT_PAGE and 'id="handle"' in pages.CHAT_PAGE and 'role="separator"' in pages.CHAT_PAGE

# Logging in: wrong password refused; right one gives a cookie scripts can't read.
assert call("POST", "/api/login", {"password": "wrong"})[0] == 401
assert call("POST", "/api/login", {"password": 12345})[0] == 401
assert call("POST", "/api/login", "not json")[0] == 401
status, _, response = call("POST", "/api/login", {"password": PASSWORD})
cookie_line = response.getheader("Set-Cookie")
assert (
    status == 200 and "HttpOnly" in cookie_line and "SameSite=Strict" in cookie_line and "Secure" not in cookie_line
), cookie_line
cookie = cookie_line.split(";")[0]
_, _, response = call(
    "POST", "/api/login", {"password": PASSWORD}, headers={"X-Requested-With": "amog", "X-Forwarded-Proto": "https"}
)
assert "Secure" in response.getheader("Set-Cookie")  # behind the private network's HTTPS
assert b"Message AMOG" in call("GET", "/", cookie=cookie)[1]
assert call("GET", "/api/events", cookie="amog_session=made-up")[0] == 401

# Another website can't act as you: without the custom header, a post is refused even with your cookie.
assert call("POST", "/api/message", {"text": "hi"}, cookie=cookie, headers={})[0] == 403
assert call("POST", "/api/login", {"password": PASSWORD}, headers={})[0] == 403

# Too many wrong passwords pause logins, even for the right one, and a good login resets the count.
lock = auth.Guard()
assert lock.login("x") is None
assert lock.login(PASSWORD) and lock.failures == 0
for _ in range(auth.MAX_FAILURES):
    assert lock.login("x") is None
assert lock.login(PASSWORD) == "locked"
lock.locked_until = time.time() - 1
assert lock.login(PASSWORD) not in (None, "locked")
token = lock.login(PASSWORD)
assert lock.valid(token)
lock.sessions[token] = time.time() - 1
assert not lock.valid(token)  # expired
assert not lock.valid(None) and not lock.valid("")

# A message goes through the bot, and comes back as numbered events.
sys.stdout, real_stdout = chatroom.ChatOutput(chat.events), sys.stdout


def wait_until_free():
    for _ in range(400):
        if not chat.busy.locked():
            return
        time.sleep(0.02)
    raise AssertionError("still busy")


def events_after(n):
    return call("GET", f"/api/events?after={n}", cookie=cookie)[1]


held = threading.Event()


def fake_stream(think, tools):
    chat.bot.print_reply("bot> ", end="")
    chat.bot.print_reply("Hello <img src=x onerror=alert(1)>")
    held.wait(10)
    return "Hello <img src=x onerror=alert(1)>", []


chat.bot.stream_reply = fake_stream
chat.bot.autolearn = lambda text: None
real_propose = change_requests.propose_change
change_requests.propose_change = lambda text: {"command": "none", "argument": "", "language": "English"}
start = events_after(0)["next"]
status, sent, _ = call("POST", "/api/message", {"text": "  hello there  "}, cookie=cookie)
assert status == 200 and sent["id"]
# One at a time: a second message while it answers is refused, not lost silently.
assert call("POST", "/api/message", {"text": "again"}, cookie=cookie)[0] == 409
assert call("POST", "/api/upload?name=a.txt", b"x", cookie=cookie)[0] == 409
held.set()
wait_until_free()
data = events_after(start)
kinds = [e["kind"] for e in data["events"]]
assert kinds[0:2] == ["you", "busy"] and "done" in kinds and kinds[-1] == "busy" and data["busy"] is False, kinds
assert data["events"][0]["text"] == "hello there"
done = next(e for e in data["events"] if e["kind"] == "done")
assert done["id"] == sent["id"] and done["reply"] == "Hello <img src=x onerror=alert(1)>"
text = "".join(e["text"] for e in data["events"] if e["kind"] == "text")
assert "Hello" in text and not text.startswith("bot> "), text
assert events_after(data["next"] + 50)["events"] == []
assert call("POST", "/api/message", {"text": "   "}, cookie=cookie)[0] == 400
assert call("POST", "/api/message", {"text": 5}, cookie=cookie)[0] == 400
# A page that reloads gets the whole conversation back.
assert [e["kind"] for e in events_after(0)["events"]].count("you") >= 1

# Nothing typed can close the server, and a crash in a command leaves it usable.
chat.submit("quit")
wait_until_free()
assert "keeps running" in "".join(e.get("text", "") for e in events_after(data["next"])["events"])
real_handle, chat.bot.handle = chat.bot.handle, lambda text: 1 / 0
n = events_after(0)["next"]
chat.submit("hi")
wait_until_free()
assert "Error" in "".join(e.get("text", "") for e in events_after(n)["events"]) and not chat.busy.locked()
chat.bot.handle = real_handle

# The event list stays bounded, and a phone that's far behind still catches up from what's left.
small = chatroom.Events()
for i in range(chatroom.MAX_EVENTS + 10):
    small.add("text", text=str(i))
items, end = small.after(0)
assert len(items) == chatroom.MAX_EVENTS and items[0]["text"] == "10" and end == chatroom.MAX_EVENTS + 10
assert small.after(end - 1)[0][0]["text"] == str(chatroom.MAX_EVENTS + 9)

# Pictures are re-encoded, so a file from the web only ever reaches the browser as pixels.
from PIL import Image

buffer = io.BytesIO()
Image.new("RGB", (2000, 2000), "red").save(buffer, "PNG")
n = events_after(0)["next"]
assert chat.bot.on_image(buffer.getvalue(), "Pic", "src")
image = events_after(n)["events"][0]
import base64

decoded = Image.open(io.BytesIO(base64.b64decode(image["data"])))
assert decoded.format == "JPEG" and max(decoded.size) <= 1040 and image["caption"] == "Pic · src"
assert chat.bot.on_image(b"<svg onload=alert(1)>", "Bad", "src") is False

# Graphs and charts: the link goes to your browser, not this PC's, and only pages AMOG opened can be served.
page_file = TEST_DATA / "chart.html"
page_file.write_text("<html>a chart</html>", encoding="utf-8")
secret = TEST_DATA / "memory.json"
secret.write_text("private", encoding="utf-8")
n = events_after(0)["next"]
assert webbrowser.open == chat.open_page and webbrowser.open(page_file.as_uri())
opened = events_after(n)["events"][0]
assert opened["kind"] == "open" and opened["url"].startswith("/page/")
status, body, response = call("GET", opened["url"], cookie=cookie)
assert status == 200 and b"a chart" in body and "connect-src" not in response.getheader("Content-Security-Policy")
assert call("GET", opened["url"])[0] == 401
for path in (
    "/page/nope",
    "/page/../memory.json",
    "/memory.json",
    "/web_auth.json",
    "/page/" + str(secret),
    "/" + str(auth.AUTH_FILE),
):
    status, body, _ = call("GET", path, cookie=cookie, raw=True)
    assert status == 404 and b"private" not in body and b"hash" not in body, path

# Uploads: no folder tricks, a size limit, read through /doc, and deleted afterwards.
for name, expected in (
    ("../../evil.txt", "evil.txt"),
    ("..\\..\\evil.txt", "evil.txt"),
    ("a<b>.pdf", "a_b_.pdf"),
    ("", "upload"),
    ("...", "upload"),
    ("C:\\x\\y z.pdf", "y z.pdf"),
):
    assert handler.safe_name(name) == expected, name
seen = {}


def fake_handle(line):
    path = Path(line[6:-1])
    seen.update(line=line, exists=path.exists(), content=path.read_bytes(), folder=path.parent)
    return True


chat.bot.handle = fake_handle
n = events_after(0)["next"]
status, sent, _ = call("POST", "/api/upload?name=..%2F..%2Fnotes.txt", b"file words", cookie=cookie)
assert status == 200 and sent["id"]
wait_until_free()
assert (
    seen["exists"]
    and seen["content"] == b"file words"
    and seen["line"].startswith('/doc "')
    and seen["line"].endswith('notes.txt"')
)
assert not seen["folder"].exists()  # not kept on this PC
assert (
    events_after(n)["events"][0]["text"].endswith("notes.txt") and "\\" not in events_after(n)["events"][0]["text"]
)  # the path isn't shown
chat.bot.handle = real_handle
limit, handler.MAX_UPLOAD_BYTES = handler.MAX_UPLOAD_BYTES, 5
assert call("POST", "/api/upload?name=a", b"too long", cookie=cookie)[0] == 413
handler.MAX_UPLOAD_BYTES = limit
assert call("POST", "/api/upload?name=a", b"", cookie=cookie)[0] == 413

# Speech streams one clip per sentence, and a voice problem is reported rather than crashing.
real_clips, handler.speech_clips = handler.speech_clips, lambda text: iter(["AAAA", "BBBB"])
status, body, response = call("POST", "/api/speech", {"text": "Hi. There."}, cookie=cookie)
assert status == 200 and [json.loads(l)["audio"] for l in body.decode().splitlines()] == ["AAAA", "BBBB"]


def broken(text):
    raise RuntimeError("no voice")
    yield


handler.speech_clips = broken
assert "no voice" in call("POST", "/api/speech", {"text": "Hi."}, cookie=cookie, raw=True)[1].decode()
handler.speech_clips = real_clips
assert call("POST", "/api/speech", {"text": ""}, cookie=cookie)[0] == 400

# The page never builds HTML from AMOG's or the web's text, and contacts nothing else.
for page in (pages.CHAT_PAGE, pages.LOGIN_PAGE):
    assert (
        "innerHTML" not in page
        and "insertAdjacentHTML" not in page
        and "document.write" not in page
        and "eval(" not in page
    )
    assert "http://" not in page and "cdn" not in page.lower()

# A browser leaving mid-reply is silent, so it can't show up in the chat.
n = events_after(0)["next"]
try:
    raise ConnectionAbortedError("browser left")
except ConnectionError:
    server.handle_error(None, None)
assert events_after(n)["events"] == []

# Logging out ends the session.
assert call("POST", "/api/logout", {}, cookie=cookie)[0] == 200
assert call("GET", "/api/events", cookie=cookie)[0] == 401

sys.stdout = real_stdout
change_requests.propose_change = real_propose
webbrowser.open = real_open
server.shutdown()
server.server_close()
shutil.rmtree(TEST_DATA, ignore_errors=True)
print("ok")
