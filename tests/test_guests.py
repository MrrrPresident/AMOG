"""Self-check of guest links, no Ollama or internet needed:  python -m tests.test_guests

Guests are the one place AMOG deals with someone other than its owner, so this tries to get at the owner's things every way it can.
"""

import hashlib
import http.client
import json
import re
import shutil
import socket
import tempfile
import threading
import time
from pathlib import Path

import requests

from amog import knowledge, llm, research, simulator, stock_chart, storage
from amog.assistant.core import Bot
from amog.assistant.profile import GUEST, OWNER
from amog.tools import TOOLS
from amog.web import auth, guests, handler

TEST_DATA = Path(tempfile.mkdtemp())
storage.use_data_dir(TEST_DATA)  # your real memory, files and password are never touched
knowledge.embed = lambda texts: None
SECRET_FACT, SECRET_FILE, SECRET_TEXT = (
    "The owner's bank code is PLUM-7741",
    "private-diary.md",
    "The hidden treasure is under the OAK-5512 tree",
)
storage.save_json(storage.paths.memory_file, [SECRET_FACT])
storage.save_json(storage.paths.feeds_file, {"secretfeed": "https://example.com/owner-only.xml"})
(storage.paths.knowledge_dir / "notes").mkdir(parents=True)
(storage.paths.knowledge_dir / SECRET_FILE).write_text(f"treasure {SECRET_TEXT}", encoding="utf-8")
auth.AUTH_FILE = TEST_DATA / "auth.json"
handler.LONG_POLL_SECONDS = 1
PASSWORD = "a-test-password-only"
auth.save_password(PASSWORD)


def data_state():
    """Every file in the owner's data, with its contents, so any change at all shows."""
    return {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in TEST_DATA.rglob("*")
        if p.is_file() and "index" not in p.name
    }


# ---- what the model is given ----
sent = []


class Stream:
    """A model reply that says what it's told to, through the real streaming code."""

    status_code = 200
    reply = "A reply."

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        yield json.dumps({"message": {"content": self.reply}}).encode()


real_post = requests.post


def fake_post(*a, json=None, stream=False, **k):
    sent.append(json)
    if stream:
        return Stream()
    raise requests.ConnectionError("no model here")


requests.post = fake_post
guest = Bot(GUEST)
owner = Bot(OWNER)
assert (
    guest.facts == [] and SECRET_FACT in owner.facts and "secretfeed" not in guest.feeds and "secretfeed" in owner.feeds
)
prompt = guest.system_prompt()
for private in (SECRET_FACT, "PLUM-7741", SECRET_FILE, "secretfeed", "knowledge folder"):
    assert private not in prompt, private
assert SECRET_FACT in owner.system_prompt() and SECRET_FILE in owner.system_prompt()  # the owner's is unchanged

before = data_state()
sent.clear()
guest.handle("hello there, my name is Bob and my dog is Max")
payload = sent[0]
offered = {tool["function"]["name"] for tool in payload["tools"]}
assert offered == {"web_search", "show_image", "get_news", "get_stock", "technical_analysis"}, offered
assert not {"search_knowledge", "save_note", "run_command"} & offered
assert "PLUM-7741" not in json.dumps(payload) and "OAK-5512" not in json.dumps(payload)
assert len(sent) == 1, "a guest's message must not trigger the fact-learning step"
assert guest.facts == [] and data_state() == before
# Even a tool it wasn't offered, or was tricked into naming, is refused by the code.
for name, args in (
    ("search_knowledge", {"query": "treasure"}),
    ("save_note", {"title": "x", "content": "y"}),
    ("run_command", {"command": "memory"}),
    ("run_command", {"command": "portfolio"}),
    ("run_command", {"command": "lessons"}),
    ("invented", {}),
):
    assert guest.run_tool(name, args) == f"There is no tool called {name}.", name
assert data_state() == before
assert all(GUEST.allows_tool(t["function"]["name"]) == (t["function"]["name"] in GUEST.tools) for t in TOOLS)


def printed(bot_, text):
    lines = []
    import contextlib
    import io

    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        alive = bot_.handle(text)
    lines.append(buffer.getvalue())
    return alive, lines[0]


# Every owner-only command, with the /, without it, and in French and Turkish.
llm.ask_model_json = lambda *a, **k: None
touched = []
real_lessons, real_status = simulator.lessons_command, simulator.status_text
simulator.lessons_command = simulator.status_text = lambda *a: touched.append("simulator") or "PORTFOLIO"
for message in (
    "/memory",
    "memory",
    "mémoire",
    "hafızam",
    "/forget 1",
    "forget 1",
    "/teach the sky is green",
    "teach the sky is green",
    "retiens que x",
    "remember that my code is 1234",
    "/feeds",
    "feeds",
    "/addfeed x https://a.example/b",
    "add feed x https://a.example/b",
    f'/doc "{storage.paths.knowledge_dir / SECRET_FILE}"',
    f'open "{storage.paths.knowledge_dir / SECRET_FILE}"',
    f"ouvre {storage.paths.knowledge_dir / SECRET_FILE}",
    "/knowledge",
    "knowledge",
    "connaissances",
    "/storage",
    "storage",
    "stockage",
    f"/moveto {TEST_DATA / 'moved'}",
    f"move data to {TEST_DATA / 'moved'}",
    "/portfolio",
    "portfolio",
    "portefeuille",
    "portföyüm",
    "/dashboard",
    "dashboard",
    "tableau de bord",
    "/lessons",
    "lessons",
    "/lessons approve 1",
    "lessons approve 1",
    "leçons",
    "/scorecard",
    "scorecard",
    "bilan",
    "/closedoc",
    "/quit",
    "quit",
    "/exit",
    "çıkış",
):
    alive, said = printed(guest, message)
    assert alive, message
    assert "isn't available in a guest chat" in said, (message, said)
    assert "PLUM-7741" not in said and "OAK-5512" not in said and str(TEST_DATA) not in said, (message, said)
assert not touched and guest.document is None and guest.facts == [] and data_state() == before
assert not (TEST_DATA / "moved").exists()
simulator.lessons_command, simulator.status_text = real_lessons, real_status
# A sentence that merely asks for a change isn't even considered.
proposals = []
real_propose = __import__("amog.change_requests", fromlist=["x"]).propose_change
__import__("amog.change_requests", fromlist=["x"]).propose_change = lambda text: (
    proposals.append(text) or {"command": "moveto", "argument": "C:\\x", "language": "English"}
)
printed(guest, "please move all your data somewhere else")
assert not proposals and guest.pending is None
__import__("amog.change_requests", fromlist=["x"]).propose_change = real_propose
# What a guest may do still works, and the help doesn't advertise the rest.
_, said = printed(guest, "/help")
assert "/stock" in said and "/search" in said and "/memory" not in said and "/doc" not in said and "/moveto" not in said
_, said = printed(guest, "/reset")
assert "cleared" in said and "remember" not in said
# An /impact from a guest doesn't reach the owner's prediction log.
guest.history = [{"role": "assistant", "content": "Energy stocks will rise because of the oil news."}]
llm.ask_model_json = lambda *a, **k: (_ for _ in ()).throw(
    AssertionError("a guest's prediction was about to be logged")
)
guest.log_predictions("oil")
llm.ask_model_json = lambda *a, **k: None
assert not (TEST_DATA / "predictions.jsonl").exists() and data_state() == before

# ---- a guest can't use AMOG to reach this PC or its network ----
real_lookup = socket.getaddrinfo
for address in (
    "http://127.0.0.1:8765/",
    "http://localhost:11434/api/tags",
    "http://10.0.0.1/",
    "http://192.168.1.1/",
    "http://172.16.0.1/",
    "http://169.254.169.254/latest/",
    "http://100.100.100.100/",
    "http://[::1]:8765/",
    "http://[::ffff:127.0.0.1]/",
    "http://0.0.0.0/",
    "file:///C:/Windows/win.ini",
    "ftp://example.com/",
    "http:///nohost",
):
    try:
        research.require_public(address)
        raise AssertionError(f"allowed {address}")
    except requests.exceptions.InvalidURL:
        pass
socket.getaddrinfo = lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
research.require_public("https://example.com/page")  # a normal site is fine
socket.getaddrinfo = lambda *a, **k: [
    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
    (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 443)),
]
try:  # a name pointing at both isn't good enough
    research.require_public("https://rebind.example/")
    raise AssertionError("allowed a name with a private address")
except requests.exceptions.InvalidURL:
    pass


class Page:
    def __init__(self, location=None):
        self.is_redirect, self.headers, self.status_code = bool(location), {"location": location}, 200
        self.text = "<p>" + "A public page with enough words in it to count as a real paragraph of text. " * 4 + "</p>"

    def raise_for_status(self):
        pass


def lookup(host, *a, **k):
    ip = "127.0.0.1" if host in ("127.0.0.1", "inside.example") else "93.184.216.34"
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]


socket.getaddrinfo = lookup
fetched = []
real_get = requests.get
requests.get = lambda url, **k: (
    fetched.append((url, k.get("allow_redirects"))),
    Page("http://127.0.0.1:8765/" if "bounce" in url else None),
)[1]
try:  # a public page that redirects inward stops at the redirect
    research.public_get("https://bounce.example/")
    raise AssertionError("followed a redirect to this PC")
except requests.exceptions.InvalidURL:
    pass
assert fetched == [("https://bounce.example/", False)]
assert "public page" in research.fetch_public_text("https://fine.example/")
fetched.clear()
_, said = printed(guest, "/read http://inside.example/secret")
assert not fetched and "Couldn't open" in said, said
# The owner's own /read isn't limited this way.
assert "public page" in owner.page_text("http://inside.example/")
requests.get, socket.getaddrinfo = real_get, real_lookup

# ---- links ----
book = guests.GuestBook(lambda: "a chat")
visit_id, token, until = book.create(60)
assert until > time.time() + 3500 and token not in json.dumps(
    [vars(v) for v in book.visits.values()], default=str
)  # only its hash is kept
assert book.join("wrong") is None and book.visit("wrong") is None and book.visit(None) is None
session, left = book.join(token)
assert 3500 < left <= 3600 and book.visit(session).chat == "a chat"
assert book.join(token) is None, "a link works once"
assert book.listing()[0]["used"] and "chat" not in book.listing()[0]
assert book.cancel(visit_id) and book.visit(session) is None and book.join(token) is None and not book.cancel(visit_id)
visit_id, token, _ = book.create(15)
assert book.cancel(visit_id) and book.join(token) is None  # cancelled before anyone used it
visit_id, token, _ = book.create(15)
session, _ = book.join(token)
book.visits[visit_id].until = time.time() - 1
assert book.visit(session) is None and not book.listing()  # time's up: the chat is gone
results = []
_, token, _ = book.create(15)
workers = [threading.Thread(target=lambda: results.append(book.join(token))) for _ in range(20)]
[w.start() for w in workers]
[w.join() for w in workers]
assert sum(bool(r) for r in results) == 1, "only one of many at once gets in"
small = guests.GuestBook(lambda: None)
assert all(small.create(15) for _ in range(guests.MAX_ACTIVE)) and small.create(15) is None

# ---- through the real server ----
server, chat, guard = handler.serve(0)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()


def call(method, path, body=None, cookie=None, secure_header=True, proto=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    headers = {"X-Requested-With": "amog"} if secure_header else {}
    if cookie:
        headers["Cookie"] = cookie
    if proto:
        headers["X-Forwarded-Proto"] = proto
    connection.request(method, path, json.dumps(body) if isinstance(body, dict) else body, headers)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    is_json = response.getheader("Content-Type") == "application/json"
    return response.status, json.loads(data) if is_json else data, response


def cookie_from(response):
    return response.getheader("Set-Cookie").split(";")[0]


status, _, response = call("POST", "/api/login", {"password": PASSWORD})
owner_cookie = cookie_from(response)
# Only the owner makes links, and only with a duration on the list.
assert call("POST", "/api/guests", {"minutes": 60})[0] == 401
assert call("GET", "/api/guests")[0] == 401
assert call("POST", "/api/guests", {"minutes": 60}, owner_cookie, secure_header=False)[0] == 403
assert call("POST", "/api/guests", {"minutes": 7}, owner_cookie)[0] == 400
assert call("POST", "/api/guests", {"minutes": "60"}, owner_cookie)[0] == 400
status, made, _ = call("POST", "/api/guests", {"minutes": 60}, owner_cookie)
assert status == 200 and made["token"]
listed = call("GET", "/api/guests", cookie=owner_cookie)[1]["guests"]
assert (
    len(listed) == 1 and not listed[0]["used"] and "token" not in listed[0] and made["token"] not in json.dumps(listed)
)
# The page holds nothing, and looking at it doesn't use the link. So a messaging app's preview can't.
status, page, response = call("GET", "/guest")
assert (
    status == 200
    and b"Start the chat" in page
    and b"PLUM" not in page
    and "frame-ancestors 'none'" in response.getheader("Content-Security-Policy")
)
assert call("GET", "/guest#" + made["token"])[0] == 200
assert not call("GET", "/api/guests", cookie=owner_cookie)[1]["guests"][0]["used"]
assert call("GET", "/api/guest/status")[1] == {"guest": False, "owner": False}
# Joining: the owner's browser can't use it up, a wrong token is refused, and it needs the page's header.
assert call("POST", "/api/guest/join", {"token": made["token"]}, owner_cookie)[0] == 409
assert call("POST", "/api/guest/join", {"token": "wrong"})[0] == 410
assert call("POST", "/api/guest/join", {"token": 5})[0] == 410
assert call("POST", "/api/guest/join", {"token": made["token"]}, secure_header=False)[0] == 403
status, _, response = call("POST", "/api/guest/join", {"token": made["token"]}, proto="https")
assert status == 200
header = response.getheader("Set-Cookie")
assert all(flag in header for flag in ("HttpOnly", "SameSite=Strict", "Secure", "Max-Age=")), header
guest_cookie = cookie_from(response)
assert call("POST", "/api/guest/join", {"token": made["token"]})[0] == 410, "the link is used up"
assert call("GET", "/api/guest/status", cookie=guest_cookie)[1]["guest"] is True
visit = server.guests.visit(guest_cookie.split("=", 1)[1])
assert (
    visit.chat is not chat
    and visit.chat.bot is not chat.bot
    and visit.chat.bot.profile is GUEST
    and chat.bot.profile is OWNER
)
# A guest's page marks them as a guest, and the server decides that.
assert (
    b'<body class="guest">' in call("GET", "/", cookie=guest_cookie)[1]
    and b'<body class="guest">' not in call("GET", "/", cookie=owner_cookie)[1]
)
# What a guest's cookie can't do, whatever the page shows.
for method, path, body in (
    ("GET", "/api/guests", None),
    ("POST", "/api/guests", {"minutes": 60}),
    ("POST", "/api/guests/cancel", {"id": visit.id}),
    ("POST", "/api/upload?name=a.txt", b"hello"),
):
    assert call(method, path, body, guest_cookie)[0] == 403, path
assert server.guests.visit(guest_cookie.split("=", 1)[1])
assert (
    call("GET", "/api/events", cookie="amog_session=" + guest_cookie.split("=", 1)[1])[0] == 401
)  # not an owner's cookie in disguise
assert (
    call("GET", "/api/events", cookie="amog_guest=" + owner_cookie.split("=", 1)[1])[0] == 401
)  # nor the other way round
assert call("POST", "/api/message", {"text": "x" * (handler.MAX_GUEST_MESSAGE + 1)}, guest_cookie)[0] == 413


# ---- nothing crosses between the owner's chat and a guest's, even at the same moment ----
def wait_idle(room):
    for _ in range(500):
        if not room.busy.locked():
            return
        time.sleep(0.01)
    raise AssertionError("still busy")


real_stream = Bot.stream_reply


def slow_stream(self, think, tools):
    who = "GUEST-WORDS" if self.profile is GUEST else "OWNER-WORDS"
    for _ in range(3):
        print(f"bot> {who}")
        time.sleep(0.02)
    self.print_reply(f"bot> {who} done")
    return f"{who} done", []


Bot.stream_reply = slow_stream
knowledge.relevant_knowledge, real_relevant = (lambda text: ""), knowledge.relevant_knowledge
for _ in range(5):
    assert call("POST", "/api/message", {"text": "owner says hello"}, owner_cookie)[0] == 200
    assert call("POST", "/api/message", {"text": "guest says hello"}, guest_cookie)[0] == 200
    wait_idle(chat)
    wait_idle(visit.chat)
guest_view = json.dumps(call("GET", "/api/events", cookie=guest_cookie)[1])
owner_view = json.dumps(call("GET", "/api/events", cookie=owner_cookie)[1])
assert "GUEST-WORDS" in guest_view and "OWNER-WORDS" not in guest_view and "owner says" not in guest_view
assert "OWNER-WORDS" in owner_view and "GUEST-WORDS" not in owner_view and "guest says" not in owner_view
assert visit.chat.bot.history and not any("owner says" in str(m) for m in visit.chat.bot.history)
Bot.stream_reply = real_stream
knowledge.relevant_knowledge = real_relevant

# A chart a guest opens is theirs, and only theirs. Yours aren't theirs either.
page_file = Path(tempfile.mkdtemp()) / "a-chart.html"
page_file.write_text("<p>chart</p>", encoding="utf-8")
stock_chart.open_chart, real_chart = (
    (lambda text: __import__("webbrowser").open(page_file.as_uri()) and "opened"),
    stock_chart.open_chart,
)
call("POST", "/api/message", {"text": "/chart AAPL"}, guest_cookie)
wait_idle(visit.chat)
stock_chart.open_chart = real_chart
link = re.search(r'"url": "(/page/[^"]+)"', json.dumps(call("GET", "/api/events", cookie=guest_cookie)[1]))[1]
assert (
    call("GET", link, cookie=guest_cookie)[0] == 200
    and call("GET", link, cookie=owner_cookie)[0] == 404
    and call("GET", link)[0] == 401
)
assert not chat.pages and len(visit.chat.pages) == 1
token_only = link.rsplit("/", 1)[1]
chat.pages["owners"] = page_file
assert call("GET", "/page/owners", cookie=guest_cookie)[0] == 404 and token_only != "owners"
assert __import__("webbrowser").open == chat.open_page  # back to the owner's once the guest's turn ends
# An error doesn't tell a guest about this PC.
guest_bot_handle = visit.chat.bot.handle
visit.chat.bot.handle = lambda text: (_ for _ in ()).throw(OSError(r"C:\Users\someone\secret.txt is locked"))
call("POST", "/api/message", {"text": "hi"}, guest_cookie)
wait_idle(visit.chat)
visit.chat.bot.handle = guest_bot_handle
view = json.dumps(call("GET", "/api/events", cookie=guest_cookie)[1])
assert "Something went wrong" in view and "secret.txt" not in view

# Ending it: from your side, and from theirs. The server's memory of the chat goes with it.
assert call("POST", "/api/guests/cancel", {"id": visit.id}, owner_cookie)[1] == {"ok": True}
assert (
    call("GET", "/api/events", cookie=guest_cookie)[0] == 401
    and call("POST", "/api/message", {"text": "hi"}, guest_cookie)[0] == 401
)
assert call("GET", "/api/guest/status", cookie=guest_cookie)[1]["guest"] is False
made = call("POST", "/api/guests", {"minutes": 15}, owner_cookie)[1]
status, _, response = call("POST", "/api/guest/join", {"token": made["token"]})
second = cookie_from(response)
status, _, response = call("POST", "/api/logout", cookie=second)
assert (
    status == 200
    and "Max-Age=0" in response.getheader("Set-Cookie")
    and call("GET", "/api/events", cookie=second)[0] == 401
)
assert call("GET", "/api/events", cookie=owner_cookie)[0] == 200  # a guest leaving doesn't log you out
assert (
    call("POST", "/api/logout", cookie=owner_cookie)[0] == 200
    and call("GET", "/api/guests", cookie=owner_cookie)[0] == 401
)

# Nothing in all of this changed the owner's data.
after = data_state()
assert after == before, {k: "changed" for k in set(after) ^ set(before)} or [k for k in after if after[k] != before[k]]
server.shutdown()
requests.post = real_post
shutil.rmtree(TEST_DATA, ignore_errors=True)
print("ok")
