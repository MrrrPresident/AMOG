#!/usr/bin/env python3
"""
Technical analysis with a track record: python technical.py AAPL

Code works out the indicators and signals, then measures how each signal has actually done on this stock. Each signal
fires at a close and is measured from the next day's open, against the market and against the stock's usual days.
These are measurements of the past: they don't predict prices.
"""

import sys

import numpy as np
import requests

from amog import config, stock_chart

MARKET = "SPY"
HORIZONS = (5, 21, 63)  # trading days after a signal
MAIN_HORIZON = 21  # the only one a verdict rests on: judging by the best of several would flatter every signal
SPACING = MAIN_HORIZON  # a signal counts again only after this many days, so one long move isn't counted many times
MIN_EVENTS = 20  # with fewer, no verdict is given
# Testing 12 signals means some look good by luck. This is about a 5% chance of even one false alarm across all 12.
STRONG_Z = 2.87
ACTIVE_DAYS = 5  # a signal this recent counts as active now

SIGNALS = {
    "rsi_low": ("RSI fell below 30", 1, "oversold, often read as a possible rebound"),
    "rsi_high": ("RSI rose above 70", -1, "overbought, often read as a possible pullback"),
    "macd_up": ("MACD crossed above its signal line", 1, "momentum turning up"),
    "macd_down": ("MACD crossed below its signal line", -1, "momentum turning down"),
    "golden": ("Golden cross: the 50-day average crossed above the 200-day", 1, "a long-term trend turning up"),
    "death": ("Death cross: the 50-day average crossed below the 200-day", -1, "a long-term trend turning down"),
    "above_200": ("Price crossed above its 200-day average", 1, "trend improving"),
    "below_200": ("Price crossed below its 200-day average", -1, "trend weakening"),
    "band_low": ("Price closed below the lower Bollinger Band", 1, "stretched low, often read as a possible rebound"),
    "band_high": (
        "Price closed above the upper Bollinger Band",
        -1,
        "stretched high, often read as a possible pullback",
    ),
    "high_52": ("Price set a new 52-week closing high", 1, "a breakout"),
    "low_52": ("Price set a new 52-week closing low", -1, "a breakdown"),
}


# ----------------------------------------------------------------------------
# Indicators: each value uses only prices up to its own day
# ----------------------------------------------------------------------------
def sma(values, n):
    out = np.full(len(values), np.nan)
    if len(values) >= n:
        totals = np.cumsum(np.insert(values, 0, 0.0))
        out[n - 1 :] = (totals[n:] - totals[:-n]) / n
    return out


def ema(values, n):
    out = np.empty(len(values))
    weight = 2 / (n + 1)
    out[0] = values[0]
    for i in range(1, len(values)):
        out[i] = values[i] * weight + out[i - 1] * (1 - weight)
    return out


def rsi_series(closes, n=14):
    """Wilder's RSI, the same as market.rsi() but for every day."""
    out = np.full(len(closes), np.nan)
    if len(closes) <= n:
        return out
    changes = np.diff(closes)
    gain, loss = np.maximum(changes[:n], 0).mean(), np.maximum(-changes[:n], 0).mean()
    out[n] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    for i in range(n, len(changes)):
        gain = (gain * (n - 1) + max(changes[i], 0)) / n
        loss = (loss * (n - 1) + max(-changes[i], 0)) / n
        out[i + 1] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def rolling_std(values, n):
    out = np.full(len(values), np.nan)
    for i in range(n - 1, len(values)):
        out[i] = values[i - n + 1 : i + 1].std()
    return out


def indicators(closes):
    macd = ema(closes, 12) - ema(closes, 26)
    middle, spread = sma(closes, 20), rolling_std(closes, 20)
    prior_high, prior_low = np.full(len(closes), np.nan), np.full(len(closes), np.nan)
    for i in range(252, len(closes)):
        prior_high[i], prior_low[i] = closes[i - 252 : i].max(), closes[i - 252 : i].min()
    return {
        "sma20": sma(closes, 20),
        "sma50": sma(closes, 50),
        "sma200": sma(closes, 200),
        "rsi": rsi_series(closes),
        "macd": macd,
        "macd_signal": ema(macd, 9),
        "band_low": middle - 2 * spread,
        "band_high": middle + 2 * spread,
        "prior_high": prior_high,
        "prior_low": prior_low,
    }


def crossed_above(a, b):
    """True on the days a moves from at or below b to above it. Days without data are never a cross."""
    gap = a - b
    now, before = gap[1:], gap[:-1]
    with np.errstate(invalid="ignore"):
        return np.insert((before <= 0) & (now > 0), 0, False)


def signal_days(closes, ind):
    """For each signal, a True on each day it fires."""

    def level(n):
        return np.full(len(closes), float(n))

    return {
        "rsi_low": crossed_above(level(30), ind["rsi"]),
        "rsi_high": crossed_above(ind["rsi"], level(70)),
        "macd_up": crossed_above(ind["macd"], ind["macd_signal"]),
        "macd_down": crossed_above(ind["macd_signal"], ind["macd"]),
        "golden": crossed_above(ind["sma50"], ind["sma200"]),
        "death": crossed_above(ind["sma200"], ind["sma50"]),
        "above_200": crossed_above(closes, ind["sma200"]),
        "below_200": crossed_above(ind["sma200"], closes),
        "band_low": crossed_above(ind["band_low"], closes),
        "band_high": crossed_above(closes, ind["band_high"]),
        "high_52": crossed_above(closes, ind["prior_high"]),
        "low_52": crossed_above(ind["prior_low"], closes),
    }


def spaced(days, gap=SPACING):
    """The days a signal fired, skipping repeats too soon after the last one counted."""
    kept, last = [], -gap
    for day in np.flatnonzero(days):
        if day - last >= gap:
            kept.append(int(day))
            last = int(day)
    return kept


# ----------------------------------------------------------------------------
# The track record
# ----------------------------------------------------------------------------
def forward_excess(opens, closes, market_open, market_close, horizon):
    """For each day i, the gain from the next day's open to `horizon` days later, minus the market's over the same
    days."""
    out = np.full(len(closes), np.nan)
    last = len(closes) - horizon - 1
    if last > 0:
        own = closes[1 + horizon : len(closes)] / opens[1 : last + 1] - 1
        market = market_close[1 + horizon : len(closes)] / market_open[1 : last + 1] - 1
        out[:last] = own - market
    return out


def track_record(events, excess, direction):
    """How a signal's days compare with all days. Returns counts, share beating the market, and a verdict."""
    usable_days = excess[~np.isnan(excess)]
    if not len(usable_days):
        return None
    usual = float((usable_days > 0).mean())
    hits = [i for i in events if not np.isnan(excess[i])]
    n = len(hits)
    if not n:
        return {"n": 0, "wins": 0, "share": None, "usual": usual, "median": None, "z": None, "verdict": "too few"}
    wins = sum(excess[i] > 0 for i in hits)
    share = wins / n
    z = (share - usual) / np.sqrt(max(usual * (1 - usual), 1e-9) / n)
    verdict = "too few" if n < MIN_EVENTS else "no clear edge"
    if n >= MIN_EVENTS and abs(z) >= STRONG_Z:
        # It must also hold in both the earlier and the later half, or it's one lucky stretch.
        half = n // 2
        early = np.mean([excess[i] > 0 for i in hits[:half]])
        late = np.mean([excess[i] > 0 for i in hits[half:]])
        if (early - usual) * z > 0 and (late - usual) * z > 0:
            verdict = "possible edge" if np.sign(z) == direction else "opposite of its usual reading"
    return {
        "n": n,
        "wins": int(wins),
        "share": share,
        "usual": usual,
        "median": float(np.median(excess[hits]) * 100),
        "z": float(z),
        "verdict": verdict,
    }


def price_levels(highs, lows, closes, *, lookback=252, window=5, tolerance=0.015):
    """Support and resistance: prices where turning points have clustered over the past year. Rough by nature."""
    start = max(len(closes) - lookback, window)
    turns = []
    for i in range(start, len(closes) - window):
        if highs[i] >= highs[i - window : i + window + 1].max():
            turns.append(highs[i])
        if lows[i] <= lows[i - window : i + window + 1].min():
            turns.append(lows[i])
    clusters = []
    for value in sorted(turns):
        if clusters and value <= clusters[-1][0] * (1 + tolerance):
            clusters[-1].append(value)
        else:
            clusters.append([value])
    levels = [(float(np.mean(c)), len(c)) for c in clusters if len(c) >= 2]
    last = closes[-1]
    below = sorted([level for level in levels if level[0] < last], key=lambda level: last - level[0])[:2]
    above = sorted([level for level in levels if level[0] >= last], key=lambda level: level[0] - last)[:2]
    return below, above


# ----------------------------------------------------------------------------
# Putting it together
# ----------------------------------------------------------------------------
def load(symbol):
    symbol = symbol.strip().upper()
    if not config.TICKER.fullmatch(symbol):
        raise ValueError(f"'{symbol}' is not a ticker symbol")
    details, rows = stock_chart.fetch_rows(symbol)
    if not rows:
        raise ValueError(f"no market data for '{symbol}'")
    columns = {
        name: np.array([r[i] for r in rows], dtype=float)
        for i, name in enumerate(("open", "high", "low", "close", "volume"), 1)
    }
    return details, [r[0] for r in rows], columns


def analyse(symbol):
    """The whole analysis as data. Raises ValueError or a requests error if the prices can't be read."""
    details, dates, prices = load(symbol)
    closes, opens = prices["close"], prices["open"]
    if len(closes) < 60:
        raise ValueError(
            f"only {len(closes)} days of prices for {details.get('symbol', symbol)}, which is too few for this"
        )
    is_market = details.get("symbol") == MARKET
    if is_market:
        market_open, market_close = np.zeros(len(closes)) + 1, np.zeros(len(closes)) + 1
    else:
        _, market_dates, market = load(MARKET)
        where = {d: i for i, d in enumerate(market_dates)}
        order = [where.get(d, -1) for d in dates]
        # Days the market has no price, such as before SPY existed or weekends for crypto, can't be compared.
        market_open = np.array([market["open"][i] if i >= 0 else np.nan for i in order])
        market_close = np.array([market["close"][i] if i >= 0 else np.nan for i in order])
    ind = indicators(closes)
    fired = signal_days(closes, ind)
    excess = {h: forward_excess(opens, closes, market_open, market_close, h) for h in HORIZONS}
    records = {}
    for key, (_, direction, _) in SIGNALS.items():
        days = spaced(fired[key])
        records[key] = {
            "days": days,
            "active": any(day >= len(closes) - ACTIVE_DAYS for day in np.flatnonzero(fired[key])),
            "by_horizon": {h: track_record(days, excess[h], direction) for h in HORIZONS},
        }
    return {
        "symbol": details.get("symbol", symbol.upper()),
        "name": details.get("longName") or details.get("shortName") or symbol.upper(),
        "currency": details.get("currency", ""),
        "dates": dates,
        "closes": closes,
        "ind": ind,
        "records": records,
        "is_market": is_market,
        "levels": price_levels(prices["high"], prices["low"], closes),
        "volume": prices["volume"],
    }


def report_text(result):
    closes, ind, dates = result["closes"], result["ind"], result["dates"]
    last, money = closes[-1], lambda v: f"{v:,.2f}"
    measure = "went up" if result["is_market"] else f"beat the market ({MARKET})"
    lines = [
        f"Technical analysis of {result['name']} ({result['symbol']}), latest close {money(last)} "
        f"{result['currency']} on {dates[-1]}",
        "",
        "Where it stands now:",
    ]
    for n in (20, 50, 200):
        value = ind[f"sma{n}"][-1]
        if not np.isnan(value):
            lines.append(
                f"  {n}-day average: {money(value)} (price is {'above' if last > value else 'below'} it, by "
                f"{abs(last / value - 1) * 100:.1f}%)"
            )
    if not np.isnan(ind["rsi"][-1]):
        reading = ind["rsi"][-1]
        meaning = "between the common 30 and 70 levels"
        if reading > 70:
            meaning = "above 70, called overbought"
        elif reading < 30:
            meaning = "below 30, called oversold"
        lines.append(f"  RSI (14 days): {reading:.1f} ({meaning})")
    macd, line = ind["macd"][-1], ind["macd_signal"][-1]
    lines.append(f"  MACD: {macd:.2f}, {'above' if macd > line else 'below'} its signal line at {line:.2f}")
    if not np.isnan(ind["band_low"][-1]):
        lines.append(f"  Bollinger Bands: {money(ind['band_low'][-1])} to {money(ind['band_high'][-1])}")
    usual = np.nanmean(result["volume"][-64:-1]) if len(result["volume"]) > 63 else 0
    if usual:
        lines.append(f"  Latest volume: {result['volume'][-1] / usual:.1f} times its 3-month average")
    below, above = result["levels"]
    if below:
        lines.append(
            "  Support, where past falls clustered: "
            + ", ".join(f"about {money(v)} ({n} turning points)" for v, n in below)
        )
    if above:
        lines.append(
            "  Resistance, where past rises clustered: "
            + ", ".join(f"about {money(v)} ({n} turning points)" for v, n in above)
        )
    active = [k for k, r in result["records"].items() if r["active"]]

    def verdict_of(k):
        return (result["records"][k]["by_horizon"][MAIN_HORIZON] or {"verdict": "too few"})["verdict"]

    # Written here, not left to the model: asked to sum up all 12 lines itself, it misreported them in testing.
    lines += [
        "",
        "Signals in the last 5 trading days: "
        + ("; ".join(f"{SIGNALS[k][0]} (verdict: {verdict_of(k)})" for k in active) if active else "none"),
    ]
    tally = [verdict_of(k) for k in SIGNALS]
    lines.append(
        f"Summary of all {len(tally)} signals on this stock: "
        + ", ".join(
            f"{tally.count(v)} {v}"
            for v in ("possible edge", "opposite of its usual reading", "no clear edge", "too few")
            if tally.count(v)
        )
    )
    lines += [
        "",
        f"Track record on this stock's own history, {MAIN_HORIZON} trading days after each signal, how often it "
        f"{measure}:",
    ]
    for key, (label, _direction, meaning) in SIGNALS.items():
        main = result["records"][key]["by_horizon"][MAIN_HORIZON]
        if not main or not main["n"]:
            lines.append(f"  {label}: no finished cases yet. Verdict: too few.")
            continue
        others = ", ".join(
            f"after {h} days {r['share']:.0%} against {r['usual']:.0%}"
            for h, r in result["records"][key]["by_horizon"].items()
            if h != MAIN_HORIZON and r and r["n"]
        )
        lines.append(
            f"  {label} ({meaning}): {main['wins']} of {main['n']} times, {main['share']:.0%}, against "
            f"{main['usual']:.0%} of all days. "
            f"Median {main['median']:+.1f} points. ({others}.) Verdict: {main['verdict']}."
        )
    lines += [
        "",
        'How to read this: "possible edge" needs at least 20 cases, a gap too big to expect by chance across 12 '
        "signals, and to hold in both the "
        "earlier and later half of the history. Costs and dividends aren't counted. This stock also survived to be "
        "tested, which flatters its history. All of this describes the past, and none of it predicts prices. Type "
        "/chart " + result["symbol"] + " to explore the chart.",
    ]
    return "\n".join(lines)


EXPLAIN = (
    "Explain this technical analysis to a learner in under 150 words, using only the report. Say where the stock "
    "stands, which signals are active with their verdicts, and quote the summary line. Don't go through the other "
    "signals one "
    "by one: "
    'the full list is already on screen. If a verdict is "no clear edge" or "too few", say that plainly rather than '
    "repeating "
    'the signal\'s usual reading as if it worked. "No clear edge" means none was found, not that one is impossible. '
    "Don't predict prices, and don't say to buy or sell.\n\n"
)


def analysis_text(symbol):
    """The report, or a plain message if it can't be made. Returns (text, succeeded)."""
    try:
        return report_text(analyse(symbol)), True
    except ValueError as e:
        return f"I couldn't analyse that: {e}. Use the ticker symbol, for example AAPL.", False
    except (requests.RequestException, KeyError, IndexError, TypeError) as e:
        return f"I couldn't read the prices just now: {e}.", False


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(analysis_text(sys.argv[1] if len(sys.argv) > 1 else "")[0])
