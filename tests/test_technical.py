"""Self-check of technical analysis, no Ollama or internet needed:  python -m tests.test_technical"""

import shutil
import tempfile
from pathlib import Path

import numpy as np

from amog import change_requests, config, knowledge, market, storage, tools, verification
from amog.assistant import core

TEST_DATA = Path(tempfile.mkdtemp())
storage.use_data_dir(TEST_DATA)  # your real memory and files are never touched
verification.check_claims = lambda answer, sources, suspects: []
knowledge.embed = lambda texts: None
change_requests.propose_change = lambda text: None

from amog import technical as ta

# The indicators match known values and the bot's own RSI.
values = np.array([1.0, 2, 3, 4, 5])
assert (
    list(ta.sma(values, 2)[1:]) == [1.5, 2.5, 3.5, 4.5]
    and np.isnan(ta.sma(values, 2)[0])
    and np.isnan(ta.sma(values, 9)).all()
)
assert abs(ta.ema(np.array([1.0, 2.0]), 3)[1] - 1.5) < 1e-12
rng = np.random.default_rng(5)
walk = 100 * np.cumprod(1 + rng.normal(0, 0.015, 400))
assert abs(ta.rsi_series(walk)[-1] - market.rsi(list(walk))) < 1e-9
assert abs(ta.rolling_std(values, 5)[-1] - values.std()) < 1e-12

# Crossings fire only on the day of the cross, and never on missing data.
a, b = np.array([1.0, 1, 3, 3, 1, 3]), np.full(6, 2.0)
assert list(np.flatnonzero(ta.crossed_above(a, b))) == [2, 5]
assert not ta.crossed_above(np.array([np.nan, np.nan, 5.0]), np.array([np.nan, 2.0, 2.0])).any()

# No hindsight: what a day shows can't change when later prices change.
full = 100 * np.cumprod(1 + rng.normal(0.0003, 0.02, 800))
changed = full.copy()
changed[500:] *= 3
one, two = ta.indicators(full), ta.indicators(changed)
for key in one:
    assert np.array_equal(one[key][:500], two[key][:500], equal_nan=True), key
fired_one, fired_two = ta.signal_days(full, one), ta.signal_days(changed, two)
for key in fired_one:
    assert np.array_equal(fired_one[key][:500], fired_two[key][:500]), key

# The return starts at the NEXT day's open: a jump on the signal day itself can't be captured.
opens = np.array([10.0, 20, 20, 20, 30])
closes = np.array([20.0, 20, 20, 30, 30])
flat = np.ones(5)
excess = ta.forward_excess(opens, closes, flat, flat, 2)
assert excess[0] == 30 / 20 - 1 and excess[1] == 30 / 20 - 1 and np.isnan(excess[2:]).all(), excess
assert (
    ta.forward_excess(opens, closes, flat, np.array([1, 1, 1, 1.5, 1]), 1)[1] == 0
)  # measured against the market's same days

# Repeats are spaced, so one long slide isn't counted many times.
days = np.zeros(100, bool)
days[[5, 6, 7, 26, 27, 60]] = True
assert ta.spaced(days, 21) == [5, 26, 60]

# Verdicts: too few, nothing special, a real gap held in both halves, a gap in one lucky stretch, and the wrong way round.
base = np.where(np.arange(1000) % 2 == 0, 0.01, -0.01)  # the stock usually wins half the time
few = ta.track_record([0, 2, 4], base, 1)
assert few["n"] == 3 and few["verdict"] == "too few" and few["usual"] == 0.5
assert (
    ta.track_record([i for i in range(0, 200, 4)] + [i for i in range(1, 200, 4)], base, 1)["verdict"]
    == "no clear edge"
)
wins = list(range(0, 400, 2))
strong = ta.track_record(wins, base, 1)
assert strong["verdict"] == "possible edge" and strong["share"] == 1.0, strong
assert ta.track_record(wins, base, -1)["verdict"] == "opposite of its usual reading"
lucky = list(range(0, 100, 2)) + [i for k in range(0, 50) for i in (101 + 4 * k, 103 + 4 * k, 105 + 4 * k)]
lucky_result = ta.track_record(lucky, base, 1)
assert abs(lucky_result["z"]) > 0 and lucky_result["verdict"] != "possible edge", lucky_result
assert ta.track_record([], base, 1)["n"] == 0 and ta.track_record([1], np.full(5, np.nan), 1) is None

# The most important check: on prices with no pattern at all, it must almost never claim an edge.
claims = 0
tests = 0
rng = np.random.default_rng(11)
for _ in range(25):
    n = 5000
    market = 100 * np.cumprod(1 + rng.normal(0.0003, 0.01, n))
    stock = 100 * np.cumprod(1 + rng.normal(0.0003, 0.02, n))
    stock_open = np.r_[stock[0], stock[:-1]]
    market_open = np.r_[market[0], market[:-1]]
    ind = ta.indicators(stock)
    fired = ta.signal_days(stock, ind)
    excess = ta.forward_excess(stock_open, stock, market_open, market, ta.MAIN_HORIZON)
    for key, (_, direction, _) in ta.SIGNALS.items():
        result = ta.track_record(ta.spaced(fired[key]), excess, direction)
        tests += 1
        claims += result["verdict"] in ("possible edge", "opposite of its usual reading")
assert claims / tests < 0.02, f"{claims} false claims in {tests} tests on random prices"
print(f"random prices: {claims} false claims in {tests} tests")

# Support and resistance sit on the right sides of the price, and need repeat visits.
pattern = np.array(([100.0] * 6 + [110.0] * 6) * 25 + [105.0] * 8)
below, above = ta.price_levels(pattern + 0.5, pattern - 0.5, pattern)
assert (
    below
    and above
    and all(v < 105 for v, _ in below)
    and all(v >= 105 for v, _ in above)
    and all(n >= 2 for _, n in below + above)
), (below, above)
assert ta.price_levels(np.arange(30.0) + 1, np.arange(30.0), np.arange(30.0)) == ([], [])

# The whole report from a fake price feed: every section appears, and SPY is judged on its own.
history = 100 * np.cumprod(1 + np.random.default_rng(2).normal(0.0004, 0.015, 1500))


def fake_load(symbol):
    symbol = symbol.upper()
    if symbol == "SHORT":
        return {"symbol": "SHORT"}, ["d"] * 10, {k: np.ones(10) for k in ("open", "high", "low", "close", "volume")}
    if symbol == "FAIL":
        raise ta.requests.ConnectionError("offline")
    if not config.TICKER.fullmatch(symbol):
        raise ValueError(f"'{symbol}' is not a ticker symbol")
    dates = [f"d{i:05}" for i in range(1500)]
    return (
        {"symbol": symbol, "longName": "Test Co", "currency": "USD"},
        dates,
        {
            "open": history * 0.999,
            "high": history * 1.01,
            "low": history * 0.99,
            "close": history,
            "volume": np.full(1500, 1000.0),
        },
    )


real_load, ta.load = ta.load, fake_load
text, ok = ta.analysis_text("test")
assert (
    ok
    and "Test Co (TEST)" in text
    and "RSI (14 days)" in text
    and "MACD" in text
    and "Bollinger" in text
    and "Golden cross" in text
), text
assert (
    "Summary of all 12 signals" in text
    and "beat the market (SPY)" in text
    and "Verdict:" in text
    and "none of it predicts prices" in text
)
assert all(label in text for label, _, _ in ta.SIGNALS.values()), text
assert "how often it went up" in ta.analysis_text("spy")[0]
assert ta.analysis_text("short") == (
    "I couldn't analyse that: only 10 days of prices for SHORT, which is too few for this. Use the ticker symbol, for example AAPL.",
    False,
)
assert not ta.analysis_text("fail")[1] and "offline" in ta.analysis_text("fail")[0]
assert not ta.analysis_text("../bad")[1]

# In AMOG: /ta shows the report and asks for an explanation checked against it; a bad ticker doesn't reach the model.
b = core.Bot()
asked = []
b.ask = lambda text, **k: asked.append((text, k))
b.handle("/ta test")
assert (
    asked
    and asked[0][0].startswith(ta.EXPLAIN[:30])
    and "Test Co" in asked[0][1]["evidence"]
    and not asked[0][1].get("tools")
), asked
asked.clear()
b.handle("/ta fail")
b.handle("/ta")
assert not asked
assert "Test Co" in b.run_tool("technical_analysis", {"query": "test"})
assert any(t["function"]["name"] == "technical_analysis" for t in tools.TOOLS)
ta.load = real_load

shutil.rmtree(TEST_DATA, ignore_errors=True)
print("ok")
