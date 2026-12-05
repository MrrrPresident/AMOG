"""Quick self-check of the practice portfolios, no Ollama or internet needed:  python -m tests.test_simulator"""

import contextlib
import io
import json
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from amog import market, storage
from amog import simulator as sim
from amog.assistant import core

NY = sim.NY
TEST_DATA = Path(tempfile.mkdtemp())
storage.use_data_dir(TEST_DATA)  # your real portfolios and logs are never touched


def series(prices, start="2026-01-05", splits=None):
    """Bars with weekday dates from (open, close) pairs."""
    day, dates = datetime.fromisoformat(start), []
    while len(dates) < len(prices):
        if day.weekday() < 5:
            dates.append(day.date().isoformat())
        day += timedelta(days=1)
    return {"dates": dates, "open": [p[0] for p in prices], "close": [p[1] for p in prices], "splits": splits or {}}


def flat(n, value=100.0):
    return series([(value, value)] * n)


def order(symbol, target, confidence="medium"):
    return {"symbol": symbol, "target": target, "reason": "r", "source": "data", "confidence": confidence}


# The rules: bad symbols, shorts, oversized positions and too many orders never get through.
orders, refused = sim.validate_orders(
    [
        {"symbol": "aapl", "target_percent": 50, "reason": "r", "source": "data", "confidence": "high"},
        {"symbol": "SPY", "target_percent": 90},
        {"symbol": "MSFT", "target_percent": -20},
        {"symbol": "FAKE", "target_percent": 5},
        {"symbol": "NVDA", "target_percent": float("nan")},
        {"symbol": "XOM", "target_percent": True},
        "garbage",
    ]
)
assert [(o["symbol"], o["target"]) for o in orders] == [("AAPL", 10.0), ("SPY", 25.0)], orders
assert len(refused) == 7 and any("short" in r for r in refused) and any("approved list" in r for r in refused), refused
assert sim.validate_orders("not a list") == ([], [])
assert (
    sim.validate_orders([{"symbol": "AAPL", "target_percent": 5, "confidence": "certain"}])[0][0]["confidence"] == "low"
)
many, refused = sim.validate_orders([{"symbol": s, "target_percent": 1} for s in sim.STOCKS[:8]])
assert len(many) == sim.MAX_ORDERS and len(refused) == 3

# Orders fill at the NEXT open, with slippage: never on the day of the decision, and never at a price already seen.
bars = {sim.BENCHMARK: series([(100, 100), (100, 100), (100, 100)]), "AAPL": series([(50, 50), (60, 70), (70, 70)])}
p = sim.new_portfolio("2026-01-05")
p["pending"].append({"decided": "2026-01-05", "decision": 1, "orders": [order("AAPL", 10)]})
filled = []
sim.advance(p, bars, "2026-01-05", "2026-01-05", 0, record_fill=lambda b, f: filled.append(f))
assert not filled and not p["shares"], "traded on the day it decided"
sim.advance(p, bars, "2026-01-06", "2026-01-06", 0, record_fill=lambda b, f: filled.append(f))
assert filled[0]["date"] == "2026-01-06" and filled[0]["trades"][0]["price"] == 60
assert abs(p["shares"]["AAPL"] - 10_000 * (1 - sim.SLIPPAGE) / 60) < 1e-9 and p["cash"] == 90_000
assert abs(p["equity"][-1][1] - (90_000 + p["shares"]["AAPL"] * 70)) < 1e-6 and p["equity"][-1][0] == "2026-01-06"

# Before the close, a fill can happen but the day's value isn't final.
p2 = sim.new_portfolio("2026-01-05")
p2["pending"].append({"decided": "2026-01-05", "decision": 1, "orders": [order("AAPL", 10)]})
sim.advance(p2, bars, "2026-01-06", "2026-01-05", 0)
assert p2["shares"] and not p2["equity"]

# Days when the PC was off still count, each with its own close.
p3 = sim.new_portfolio("2026-01-05")
sim.advance(p3, bars, "2026-01-07", "2026-01-07", 0)
assert [row[0] for row in p3["equity"]] == ["2026-01-06", "2026-01-07"]

# Sells pay for buys; buys shrink to the cash available; a cash floor is respected.
bars = {sim.BENCHMARK: flat(3), "AAPL": flat(3), "MSFT": flat(3), "NVDA": flat(3)}
p = sim.new_portfolio("2026-01-05")
p["cash"], p["shares"] = 5_000.0, {"AAPL": 950.0}  # 95% in one stock
fill = sim.fill_orders(p, [order("MSFT", 10), order("AAPL", 80)], "2026-01-06", bars, 0)
assert fill["trades"][0]["side"] == "sell" and abs(p["shares"]["AAPL"] - 800) < 1e-6
assert abs(p["shares"]["MSFT"] - 10_000 * 0.999 / 100) < 1e-6 and p["cash"] >= 0
p = sim.new_portfolio("2026-01-05")
for symbol in ("AAPL", "MSFT", "NVDA"):
    sim.fill_orders(p, [order(symbol, 10)], "2026-01-06", bars, 90)
invested = sum(p["shares"].values()) * 100
assert p["cash"] >= 0.9 * (p["cash"] + invested) - 1e-6 and invested < 10_000, (
    p
)  # slippage shrinks the total the floor is measured on
p = sim.new_portfolio("2026-01-05")
sim.fill_orders(p, [order("AAPL", 10)], "2026-01-06", bars, 0)
sim.fill_orders(p, [order("AAPL", 0)], "2026-01-06", bars, 0)
assert not p["shares"] and p["cash"] < 100_000  # a round trip costs slippage

# With no cash left, buys don't leave dust positions or a negative balance.
p = sim.new_portfolio("2026-01-05")
p["cash"], p["shares"] = 0.5, {"AAPL": 1000.0}
sim.fill_orders(p, [order("MSFT", 10)], "2026-01-06", bars, 0)
assert "MSFT" not in p["shares"] and p["cash"] == 0.5

# A symbol with no price that day is skipped, and a holding with none is not treated as worthless.
p = sim.new_portfolio("2026-01-05")
fill = sim.fill_orders(p, [order("GOOGL", 10)], "2026-01-06", bars, 0)
assert "skipped" in fill["trades"][0] and p["cash"] == 100_000
p = sim.new_portfolio("2026-01-05")
p["shares"], p["last_price"], p["cash"] = {"GOOGL": 100.0}, {"GOOGL": 50.0}, 0.0
sim.advance(p, {sim.BENCHMARK: flat(2)}, "2026-01-06", "2026-01-06", 0)
assert p["equity"][-1][1] == 5_000

# A 2-for-1 split doubles the shares, so the value doesn't look like a crash.
bars = {sim.BENCHMARK: flat(3), "AAPL": series([(50, 50), (50, 50), (50, 50)], splits={"2026-01-06": 2.0})}
p = sim.new_portfolio("2026-01-05")
p["shares"], p["cash"], p["last_price"] = {"AAPL": 100.0}, 0.0, {"AAPL": 100.0}
sim.advance(p, bars, "2026-01-07", "2026-01-07", 0)
assert p["shares"]["AAPL"] == 200 and p["equity"][-1][1] == 10_000, p

# What if: a trade that won is compared correctly with not trading and with the opposite.
bars = {sim.BENCHMARK: series([(100, 100)] * 8), "AAPL": series([(100, 100)] + [(100, 110)] * 7)}
fills = [
    {
        "portfolio": "main",
        "date": "2026-01-05",
        "before": {"cash": 100.0},
        "after": {"AAPL": 100.0, "cash": 0.0},
        "trades": [{"symbol": "AAPL", "side": "buy", "confidence": "high"}],
    }
]
row = sim.what_if(fills, bars, 5)[0]
assert abs(row["actual"] - 110) < 1e-9 and row["no_trade"] == 100 and abs(row["opposite"] - 90) < 1e-9, row
assert sim.what_if(fills, bars, 50) == []  # not enough days yet
assert sim.confidence_record(fills, bars, 5) == {"high": [1, 1]}
fills[0]["trades"][0]["side"] = "sell"
assert sim.confidence_record(fills, bars, 5) == {"high": [0, 1]}

# Random portfolios: beating everything, nothing, or about half reads correctly.
winners = {s: series([(100, 100), (100, 100 + i)]) for i, s in enumerate(sim.UNIVERSE)}
start, end = winners["SPY"]["dates"]
assert sim.random_percentile(10.0, 3, 0, (start, end), winners) == 100
assert sim.random_percentile(-1.0, 3, 0, (start, end), winners) == 0
middle = sim.random_percentile((len(sim.UNIVERSE) - 1) / 2 / 100, 3, 0, (start, end), winners)
assert 40 < middle < 60, middle
assert sim.random_percentile(0.1, 3, 0, (start, end), {}) is None

# The schedule, New York time: reads are found, and a decision can't be made once the next open has passed.
at = lambda text: datetime.fromisoformat(text).replace(tzinfo=NY)
assert [s.strftime("%H:%M") for s in sim.slots_between(at("2026-01-06T08:00"), at("2026-01-06T12:30"))] == [
    "08:30",
    "12:00",
]
assert sim.slots_between(at("2026-01-06T08:31"), at("2026-01-06T09:00")) == []
assert len(sim.slots_between(at("2026-01-05T18:30"), at("2026-01-07T08:30"))) == 5
assert not sim.decision_window_open("2026-01-06", at("2026-01-06T17:59"))
assert sim.decision_window_open("2026-01-06", at("2026-01-06T18:00"))
assert sim.decision_window_open("2026-01-06", at("2026-01-07T09:29"))
assert not sim.decision_window_open("2026-01-06", at("2026-01-07T09:30"))
assert sim.decision_window_open("2026-01-09", at("2026-01-10T15:00"))  # a Saturday
assert sim.last_final_session(["2026-01-05", "2026-01-06"], at("2026-01-06T12:00")) == "2026-01-05"
assert sim.last_final_session(["2026-01-05", "2026-01-06"], at("2026-01-06T16:00")) == "2026-01-06"
assert sim.last_final_session(["2026-01-06"], at("2026-01-06T12:00")) is None

# A decision: what the model returns is checked, its made-up numbers and sources flagged, and what it can't know hidden.
days = 60
bars = {s: flat(days) for s in sim.UNIVERSE}
session = bars["SPY"]["dates"][40]
bars["AAPL"] = series([(100.0, 100.0)] * 41 + [(999.0, 999.0)] * 19)
table = sim.price_table(bars, session)
assert "999" not in table and "AAPL: 100.00" in table
p = sim.new_portfolio(session)
sim.sim_dir().mkdir(parents=True, exist_ok=True)
stories = [{"title": "Oil jumps", "summary": "", "link": "https://x.test/1"}]
real_ask = sim.ask_json
sim.ask_json = lambda prompt, schema: {
    "summary": "s",
    "orders": [
        {"symbol": "XOM", "target_percent": 8, "confidence": "high", "reason": "Oil is up 77.7%", "source": "news 9"},
        {"symbol": "AAPL", "target_percent": 200, "confidence": "low", "reason": "ok", "source": "data"},
    ],
}
now = at("2026-03-02T18:00")
assert sim.decide("main", p, bars, stories=stories, moves="S&P flat", session=session, now=now)
record = sim.read_jsonl("decisions.jsonl")[-1]
assert p["pending"][0]["decided"] == session and [o["target"] for o in p["pending"][0]["orders"]] == [8.0, 10.0]
assert (
    any("77.7" in f for f in record["flags"]) and any("news 9" in f for f in record["flags"]) and record["refused"]
), record
log = (storage.paths.knowledge_dir / "market-log" / "market-log-2026-03-02.md").read_text(encoding="utf-8")
assert "XOM to 8%" in log and "Flagged" in log
sim.ask_json = lambda prompt, schema: None
assert (
    sim.decide("main", p, bars, stories=stories, moves="", session=session, now=now) is False
)  # the model is down: try again later
sim.ask_json = lambda prompt, schema: {"summary": "nothing", "orders": []}
before = len(p["pending"])
assert (
    sim.decide("main", p, bars, stories=stories, moves="", session=session, now=now) and len(p["pending"]) == before
)  # holding is allowed

# Sources: real citations pass, and the news strategy can't buy on price moves alone.
three = [{"title": str(i), "summary": "", "link": ""} for i in range(3)]
assert sim.cited_stories("news 1, 3", three) == [1, 3] and sim.cited_stories("News 2 and news 3", three) == [2, 3]
assert (
    sim.cited_stories("news 9", three) is None
    and sim.cited_stories("data", three) is None
    and sim.cited_stories("news 0", three) is None
)
p = sim.new_portfolio(session)
sim.ask_json = lambda prompt, schema: {
    "summary": "s",
    "orders": [
        {"symbol": "XOM", "target_percent": 8, "confidence": "high", "reason": "Oil jumps", "source": "news 1"},
        {"symbol": "MSFT", "target_percent": 8, "confidence": "high", "reason": "rising", "source": "data"},
        {"symbol": "KO", "target_percent": 0, "confidence": "low", "reason": "selling", "source": "data"},
    ],
}
assert sim.decide("news", p, bars, stories=stories, moves="", session=session, now=now)
assert [o["symbol"] for o in p["pending"][0]["orders"]] == ["XOM", "KO"]
assert any("MSFT" in r for r in sim.read_jsonl("decisions.jsonl")[-1]["refused"])

# A full day through tick(): reads and logs on schedule, decides at 18:00, trades next open, survives the PC being off.
shutil.rmtree(sim.sim_dir())
all_bars = {s: flat(60) for s in sim.UNIVERSE}
real_fetch, real_read, real_snapshot = sim.fetch_all, sim.read_news, market.market_snapshot
sim.read_news, market.market_snapshot = lambda: stories, lambda: "S&P flat"
visible = {}


def fetch(symbols, start=None, end=None):
    cut = visible["through"]
    return {s: {k: (v[: cut + 1] if k != "splits" else v) for k, v in b.items()} for s, b in all_bars.items()}


sim.fetch_all = fetch
dates = all_bars["SPY"]["dates"]


def on(i, clock):
    visible["through"] = i
    return datetime.fromisoformat(f"{dates[i]}T{clock}").replace(tzinfo=NY)


sim.ask_json = lambda prompt, schema: (
    {
        "summary": "s",
        "orders": [{"symbol": "XOM", "target_percent": 8, "confidence": "high", "reason": "ok", "source": "news 1"}],
    }
    if "orders" in schema["properties"]
    else {"summary": "calm"}
)
sim.tick(on(40, "07:00"))
state = sim.load_state()
assert state["portfolios"]["main"]["decided_through"] == dates[39] and not sim.read_jsonl("decisions.jsonl")
sim.tick(on(40, "08:31"))
log = (storage.paths.knowledge_dir / "market-log" / f"market-log-{dates[40]}.md").read_text(encoding="utf-8")
assert "## 08:30 New York time" in log and "calm" in log and "(late" not in log
assert not sim.read_jsonl("decisions.jsonl")  # the morning read isn't a decision time
mtime = (sim.sim_dir() / "state.json").stat().st_mtime_ns
calls = visible.copy()
sim.fetch_all = lambda *a, **k: (_ for _ in ()).throw(AssertionError("fetched prices with nothing due"))
sim.tick(on(40, "08:40"))
sim.fetch_all = fetch
assert (sim.sim_dir() / "state.json").stat().st_mtime_ns == mtime
sim.tick(on(40, "18:02"))
state = sim.load_state()
assert len(sim.read_jsonl("decisions.jsonl")) == 4 and all(p["pending"] for p in state["portfolios"].values())
assert not state["portfolios"]["main"]["shares"]
sim.tick(on(40, "18:30"))
assert len(sim.read_jsonl("decisions.jsonl")) == 4  # not asked twice
sim.tick(on(41, "12:01"))
state = sim.load_state()
assert state["portfolios"]["main"]["shares"] and sim.read_jsonl("fills.jsonl")[0]["date"] == dates[41]
assert state["portfolios"]["main"]["equity"][-1][0] == dates[40]  # today isn't over
log = (storage.paths.knowledge_dir / "market-log" / f"market-log-{dates[41]}.md").read_text(encoding="utf-8")
assert "08:30 New York time" in log and "made up by the read at 12:01" in log and "## 12:00" in log
assert "Not read" not in log
# The PC is off for two days, and comes back after the open. The latest decision is made at once, but late: it fills
# at the next open, never at today's, whose price it could already see. The two sessions before it are missed.
seen = []
real_ask = sim.ask_json
sim.ask_json = lambda prompt, schema: seen.append(prompt) or real_ask(prompt, schema)
sim.tick(on(44, "10:00"))
sim.ask_json = real_ask
state = sim.load_state()
main = state["portfolios"]["main"]
assert main["decided_through"] == dates[43] and main["missed_decisions"] == 2 and main["late_decisions"] == 1, main
assert main["equity"][-1][0] == dates[43] and len(sim.read_jsonl("decisions.jsonl")) == 8
late = sim.read_jsonl("decisions.jsonl")[-1]
assert late["late"] and late["session"] == dates[43]
assert any(batch["decided"] == dates[44] for batch in main["pending"]), main["pending"]
assert any("the PC was off then" in prompt and "not at any open that has passed" in prompt for prompt in seen)
log = (storage.paths.knowledge_dir / "market-log" / f"market-log-{dates[44]}.md").read_text(encoding="utf-8")
assert "(late" in log and "made late, at 10:00" in log
missed_day = (storage.paths.knowledge_dir / "market-log" / f"market-log-{dates[42]}.md").read_text(encoding="utf-8")
assert missed_day.count("made up by the read at 10:00") == len(sim.SLOTS) and "Not read" not in missed_day
assert "made late, once the PC was back on" in sim.report(state, fetch(None)) and "2 decision(s) missed" in sim.report(
    state, fetch(None)
)
fills_before = len(sim.read_jsonl("fills.jsonl"))
# No market data: nothing is lost, and the read is tried again.
before = sim.load_state()["last_check"]
sim.fetch_all = lambda *a, **k: {}
sim.tick(on(44, "12:05"))
assert sim.load_state()["last_check"] == before
sim.fetch_all = fetch
sim.tick(on(44, "12:06"))
assert sim.load_state()["last_check"] != before
# Later the same day: today's open has passed, so the late orders still wait for tomorrow's.
assert len(sim.read_jsonl("fills.jsonl")) == fills_before and len(sim.read_jsonl("decisions.jsonl")) == 8
# Nothing to read: also tried again.
sim.read_news, market.market_snapshot = lambda: [], lambda: ""
before = sim.load_state()["last_check"]
sim.tick(on(44, "16:05"))
assert sim.load_state()["last_check"] == before
sim.read_news, market.market_snapshot = lambda: stories, lambda: "S&P flat"

# Started after the close but before 18:00: the first decision can still happen that evening.
fresh = sim.start_state(fetch(None) if visible.update(through=20) is None else None, on(20, "17:30"))
assert fresh["portfolios"]["main"]["decided_through"] == dates[19] and fresh["start_session"] == dates[20]
assert sim.start_state(fetch(None), on(20, "18:30"))["portfolios"]["main"]["decided_through"] == dates[20]

# Reports: all the parts appear, the stop rule triggers, and they're written once at each milestone.
state = sim.load_state()
text = sim.report(state, all_bars)
assert "main (Balanced)" in text and "random portfolios" in text and "not" in text and "real money" in text, text
state["portfolios"]["main"]["equity"][-1][1] = 70_000
assert "STOP RULE REACHED" in sim.report(state, all_bars)
state["started"] = (datetime.fromisoformat(dates[44]) - timedelta(days=31)).date().isoformat()
sim.write_due_reports(state, all_bars, on(44, "12:00"))
path = storage.paths.knowledge_dir / "simulation-reports" / "report-after-1-month.md"
assert path.exists() and state["reports_done"] == [30]
path.unlink()
sim.write_due_reports(state, all_bars, on(44, "12:00"))
assert not path.exists()
# After 12 months the portfolios stop deciding.
state = sim.load_state()
state["started"] = "2020-01-01"
sim.save_state(state)
count = len(sim.read_jsonl("decisions.jsonl"))
sim.tick(on(45, "18:01"))
assert len(sim.read_jsonl("decisions.jsonl")) == count
sim.fetch_all, sim.read_news, market.market_snapshot, sim.ask_json = real_fetch, real_read, real_snapshot, real_ask

# Lessons: too few orders gives none; numbers it can't back up are dropped; nothing is used until you approve it.
shutil.rmtree(sim.sim_dir())
sim.sim_dir().mkdir(parents=True)
lesson_bars = {sim.BENCHMARK: flat(40), "XOM": series([(100.0, 100.0)] * 12 + [(100.0, 90.0)] * 28)}
when = datetime.fromisoformat("2026-03-20T18:00").replace(tzinfo=NY)
state = {"started": "2026-01-05", "portfolios": {"main": {}}}
sim.ask_json = lambda prompt, schema: (_ for _ in ()).throw(AssertionError("asked the model with too few orders"))
assert sim.draft_lessons(state, lesson_bars, when) and sim.load_lessons() == [] and state["lessons_through"] == 2
sim.sim_dir().joinpath("decisions.jsonl").write_text(
    json.dumps({"id": 1, "orders": [{"symbol": "XOM", "reason": "Oil is rising"}]}) + "\n", encoding="utf-8"
)
fills_text = "".join(
    json.dumps(
        {
            "portfolio": "main",
            "decision": 1,
            "date": lesson_bars[sim.BENCHMARK]["dates"][i],
            "before": {},
            "after": {},
            "trades": [{"symbol": "XOM", "side": "buy", "confidence": "high"}],
        }
    )
    + "\n"
    for i in range(12)
)
sim.sim_dir().joinpath("fills.jsonl").write_text(fills_text, encoding="utf-8")
rows = sim.order_outcomes("main", lesson_bars)
assert (
    len(rows) == 12
    and rows[0]["reason"] == "Oil is rising"
    and rows[0]["right"] is False
    and abs(rows[0]["own"] + 10) < 1e-9
), rows[0]
prompts = []


def lesson_reply(prompt, schema):
    prompts.append(prompt)
    return {
        "lessons": [
            {"text": "Be careful with oil buys.", "evidence": "12 finished orders, 0 right."},
            {"text": "Buy more", "evidence": "It worked 97.5% of the time."},
        ]
    }


sim.ask_json = lesson_reply
state = {"started": "2026-01-05", "portfolios": {"main": {}}, "lessons_through": 0}
assert sim.draft_lessons(state, lesson_bars, when)
lessons = sim.load_lessons()
assert [l["text"] for l in lessons] == ["Be careful with oil buys."] and lessons[0]["status"] == "pending", lessons
assert sim.lessons_for("main") == []  # drafted, but not used
assert (
    "Waiting for you" in sim.lessons_command("")
    and "no lesson number" in sim.lessons_command("approve 99")
    and "Usage" in sim.lessons_command("banana")
)
assert sim.draft_lessons(state, lesson_bars, when) and len(prompts) == 1  # only once a month
sim.ask_json = lambda prompt, schema: None
assert (
    sim.draft_lessons({"started": "2026-01-05", "portfolios": {"main": {}}, "lessons_through": 0}, lesson_bars, when)
    is False
)  # model down: try again
assert sim.lessons_for("main") == []
assert "approved" in sim.lessons_command("approve 1")
assert sim.lessons_for("main") == ["Be careful with oil buys."]
assert "Be careful" in (storage.paths.knowledge_dir / "lessons" / "lessons-main.md").read_text(encoding="utf-8")
seen = []
sim.ask_json = lambda prompt, schema: seen.append(prompt) or {"summary": "s", "orders": []}
p = sim.new_portfolio(session)
assert (
    sim.decide("main", p, bars, stories=stories, moves="", session=session, now=now)
    and "Be careful with oil buys." in seen[-1]
)
assert (
    sim.decide("trend", p, bars, stories=stories, moves="", session=session, now=now)
    and "Be careful with oil buys." not in seen[-1]
)  # its own lessons only
assert "rejected" in sim.lessons_command("reject 1") and sim.lessons_for("main") == []
sim.sim_dir().joinpath("lessons.json").write_text("not json", encoding="utf-8")
assert sim.load_lessons() == []
sim.save_lessons([{"id": 1, "portfolio": "main", "text": "t", "evidence": "e", "status": "pending"}])
out = io.StringIO()
with contextlib.redirect_stdout(out):
    core.Bot()
assert "1 lesson(s)" in out.getvalue()
sim.save_lessons([])
sim.ask_json = real_ask

# The graphs: they build with no data or a lot, and text from the news can't break out of the page.
from amog import dashboard

sim.sim_dir().joinpath("fills.jsonl").write_text("", encoding="utf-8")
sim.sim_dir().joinpath("decisions.jsonl").write_text(
    json.dumps(
        {
            "id": 1,
            "portfolio": "main",
            "session": "2026-01-05",
            "summary": "</script><script>alert(1)</script>",
            "orders": [],
            "refused": [],
            "flags": [],
            "news": [{"title": "<img src=x onerror=alert(1)>", "link": "javascript:alert(1)"}],
        }
    )
    + "\n",
    encoding="utf-8",
)
graph_bars = {s: flat(30, 100.0 + i) for i, s in enumerate(sim.UNIVERSE)}
start_day = graph_bars[sim.BENCHMARK]["dates"][0]
empty = {
    "started": "2026-01-05",
    "start_session": start_day,
    "portfolios": {name: sim.new_portfolio(start_day) for name in sim.STRATEGIES},
}
data = dashboard.build_data(empty, graph_bars)
assert [p["name"] for p in data["portfolios"]] == list(sim.STRATEGIES) and data["market"] == [] and data["band"] == []
html = dashboard.render(data)
assert "</script><script>alert" not in html and "__DATA__" not in html and html.count("<script") == 2, (
    "news text could break out of the page"
)
filled = sim.new_portfolio(start_day)
sim.advance(filled, graph_bars, graph_bars[sim.BENCHMARK]["dates"][-1], graph_bars[sim.BENCHMARK]["dates"][-1], 0)
empty["portfolios"]["main"] = filled
data = dashboard.build_data(empty, graph_bars)
main_data = data["portfolios"][0]
assert (
    len(main_data["series"]) == 29
    and main_data["series"][-1][1] == 0
    and len(data["market"]) == 29
    and len(data["band"]) == 29
), main_data
assert all(low <= high for _, low, high in data["band"])
path = dashboard.write_page(empty, graph_bars)
assert path.exists() and not path.with_suffix(".tmp").exists() and path.parent == sim.sim_dir()
# A failing graph never affects the portfolios: the run still completes.
real_write, real_due = dashboard.write_page, sim.run_due
real_error = sim.ERROR_LOG
sim.ERROR_LOG = TEST_DATA / "errors.log"
dashboard.write_page = lambda *a: 1 / 0
sim.run_due = lambda now=None: graph_bars
sim.tick()
assert "dashboard" in sim.ERROR_LOG.read_text(encoding="utf-8")
dashboard.write_page, sim.run_due, sim.ERROR_LOG = real_write, real_due, real_error

# Crash replay: reckless orders through a falling market break no rules, and a broken rule would be caught.
falling = {s: series([(100 - i, 100 - i - 0.5) for i in range(60)]) for s in sim.UNIVERSE[:15]}
assert sim.stress_test(falling) == []
p = sim.new_portfolio("2026-01-05")
p["cash"] = -5.0
assert sim.rule_breaks(p, {"date": "2026-01-06", "trades": [], "after": {}}, 100.0, 0)
p = sim.new_portfolio("2026-01-05")
fill = {"date": "d", "trades": [{"side": "buy", "symbol": "AAPL"}], "after": {"AAPL": 50.0}}
assert any("over its limit" in b for b in sim.rule_breaks(p, fill, 100.0, 0))

# Saved state survives a round trip, and the lock stops two runs at once.
state = sim.load_state()
sim.save_state(state)
assert sim.load_state() == state and not (sim.sim_dir() / "state.tmp").exists()
real_lock = sim.LOCK
sim.LOCK = TEST_DATA / "test.lock"
ran = []
sim.locked_run(lambda: ran.append(sim.LOCK.exists()))
assert ran == [True] and not sim.LOCK.exists()
sim.LOCK.write_text("x", encoding="utf-8")
sim.locked_run(lambda: ran.append("second"))
assert ran == [True]
sim.LOCK.unlink()
try:
    sim.locked_run(lambda: 1 / 0)
except ZeroDivisionError:
    pass
assert not sim.LOCK.exists()  # a crash doesn't block later runs
sim.LOCK = real_lock

assert "simulation" in storage.DATA_ITEMS
shutil.rmtree(TEST_DATA, ignore_errors=True)


# A finished day whose close is blank in the daily list: reports use the newest price, and trading doesn't see it.
class BlankClose:
    def raise_for_status(self):
        pass

    def json(self):
        stamps = [int(datetime(2026, 1, d, 14, 30).timestamp()) for d in (5, 6)]
        return {
            "chart": {
                "result": [
                    {
                        "meta": {"gmtoffset": 0, "regularMarketPrice": 110.0, "regularMarketTime": stamps[1] + 3600},
                        "timestamp": stamps,
                        "indicators": {"quote": [{"open": [99.0, 105.0], "close": [100.0, None]}]},
                    }
                ]
            }
        }


real_get = sim.requests.get
sim.requests.get = lambda *a, **k: BlankClose()
listed = sim.fetch_bars("SPY")
sim.requests.get = real_get
assert listed["dates"] == ["2026-01-05"] and listed["close"] == [100.0], "trading must not see a blank close filled in"
assert listed["latest"] == {"date": "2026-01-06", "price": 110.0, "open": 105.0}
shown = sim.with_latest_prices({"SPY": listed})["SPY"]
assert (
    shown["dates"] == ["2026-01-05", "2026-01-06"]
    and shown["close"] == [100.0, 110.0]
    and shown["open"] == [99.0, 105.0]
)
assert listed["dates"] == ["2026-01-05"], "the original prices stay as they were"
assert sim.with_latest_prices({"SPY": shown})["SPY"]["dates"] == shown["dates"]  # already there: not added twice
assert (
    sim.with_latest_prices({"X": {"dates": [], "open": [], "close": [], "latest": listed["latest"]}})["X"]["dates"]
    == []
)
old_style = {"dates": ["2026-01-05"], "open": [1.0], "close": [1.0]}
assert sim.with_latest_prices({"X": old_style})["X"] == old_style

reported = sim.new_portfolio("2026-01-05")
reported["equity"] = [["2026-01-06", 105000.0, 0, 1.0]]
reported["cash"] = 105000.0
report_state = {"started": "2026-01-05", "start_session": "2026-01-05", "portfolios": {"main": reported}}
text = sim.report(report_state, {sim.BENCHMARK: listed})
assert f"{sim.BENCHMARK}, the benchmark: +10.0%. Difference: -5.0 points" in text, text
assert "No comparison" not in text
stale = {**listed, "latest": None}
text = sim.report(report_state, {sim.BENCHMARK: stale})
assert f"No comparison with {sim.BENCHMARK} right now: its price for 2026-01-06 isn't available yet." in text, text
assert "the benchmark:" not in text
data = dashboard.build_data(report_state, {sim.BENCHMARK: listed})
assert data["market"][-1][0] == "2026-01-06" and abs(data["market"][-1][1] - 10.0) < 1e-9, data["market"]
print("ok")
