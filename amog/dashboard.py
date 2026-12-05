#!/usr/bin/env python3
"""
A page of graphs of AMOG's practice portfolios: one file, on this PC, using no outside scripts.

  python dashboard.py     rebuild it and open it in your browser

It's rebuilt after each market read, and the open page reloads itself every 5 minutes.
"""

import json
import sys
import webbrowser
from datetime import datetime

import numpy as np

from amog import pages
from amog import simulator as sim

COLORS = {"main": 1, "cautious": 2, "news": 3, "trend": 4}  # fixed, so a portfolio keeps its color


def page_path():
    return sim.sim_dir() / "dashboard.html"


def random_band(holdings, cash_share, dates, start, bars, *, count=2000, seed=7):
    """The range holding the middle 90% of random portfolios on each date: [[date, low %, high %], ...]."""
    usable = [s for s in sim.UNIVERSE if sim.price(bars, s, start)]
    if not usable or not dates:
        return []
    rng = np.random.default_rng(seed)
    size = min(max(int(round(holdings)), 1), len(usable))
    picks = np.argsort(rng.random((count, len(usable))), axis=1)[:, :size]
    band = []
    for day in dates:
        changes = np.array(
            [(sim.price(bars, s, day) or sim.price(bars, s, start)) / sim.price(bars, s, start) - 1 for s in usable]
        )
        outcomes = changes[picks].mean(axis=1) * (1 - cash_share) * 100
        band.append([day, float(np.percentile(outcomes, 5)), float(np.percentile(outcomes, 95))])
    return band


def build_data(state, bars, now=None):
    """Everything the page shows. All the numbers come from code; the only model text is reasons and summaries."""
    now = now or datetime.now(sim.NY)
    bars = sim.with_latest_prices(bars)
    start = state["start_session"]
    market_start = sim.price(bars, sim.BENCHMARK, start)
    fills = sim.read_jsonl("fills.jsonl")
    decisions = sim.read_jsonl("decisions.jsonl")
    portfolios = []
    for name, p in state["portfolios"].items():
        days = p["equity"]
        value = days[-1][1] if days else sim.START_CASH
        gain = value / sim.START_CASH - 1
        market_end = sim.price(bars, sim.BENCHMARK, days[-1][0]) if days else None
        market = market_end / market_start - 1 if market_start and market_end else None
        beat = (
            sim.random_percentile(
                gain, np.mean([r[2] for r in days]), np.mean([r[3] for r in days]), (start, days[-1][0]), bars
            )
            if days
            else None
        )
        holdings = [
            {
                "symbol": s,
                "dollars": n * p["last_price"].get(s, 0),
                "percent": n * p["last_price"].get(s, 0) / value * 100,
            }
            for s, n in p["shares"].items()
        ]
        own = [f for f in fills if f.get("portfolio") == name]
        what_ifs = []
        for horizon in sim.WHAT_IF_DAYS:
            rows = sim.what_if(own, bars, horizon)
            if rows:
                what_ifs.append(
                    {
                        "days": horizon,
                        "count": len(rows),
                        "beat_no_trade": sum(r["actual"] > r["no_trade"] for r in rows),
                        "average": float(np.mean([r["actual"] - r["no_trade"] for r in rows])),
                        "against_opposite": float(np.mean([r["actual"] - r["opposite"] for r in rows])),
                    }
                )
        portfolios.append(
            {
                "name": name,
                "label": sim.STRATEGIES[name]["style"].split(":")[0],
                "color": COLORS[name],
                "value": value,
                "gain": gain * 100,
                "versus": (gain - market) * 100 if market is not None else None,
                "beat": beat,
                "series": [[r[0], (r[1] / sim.START_CASH - 1) * 100] for r in days],
                "holdings": sorted(holdings, key=lambda h: -h["dollars"]),
                "cash": p["cash"] / value * 100 if value else 100,
                "pending": sum(len(b["orders"]) for b in p["pending"]),
                "missed": p["missed_decisions"],
                "late": p.get("late_decisions", 0),
                "stop": market is not None and (gain - market) * 100 <= -sim.STOP_RULE_POINTS,
                "what_if": what_ifs,
                "confidence": sim.confidence_record(own, bars, sim.WHAT_IF_DAYS[-1]),
            }
        )
    dates = [r[0] for r in state["portfolios"]["main"]["equity"]]
    main = state["portfolios"]["main"]["equity"]
    held = np.mean([r[2] for r in main]) if main else 8
    cash = np.mean([r[3] for r in main]) if main else 0
    return {
        "generated": now.strftime("%A %B %d, %Y at %H:%M") + " New York time",
        "started": state["started"],
        "start_cash": sim.START_CASH,
        "benchmark": sim.BENCHMARK,
        "stop_points": sim.STOP_RULE_POINTS,
        "random_count": sim.RANDOM_PORTFOLIOS,
        "portfolios": portfolios,
        "market": [
            [d, (sim.price(bars, sim.BENCHMARK, d) / market_start - 1) * 100]
            for d in dates
            if market_start and sim.price(bars, sim.BENCHMARK, d)
        ],
        "band": random_band(held, cash, dates, start, bars),
        "decisions": [
            {k: d.get(k) for k in ("portfolio", "session", "summary", "orders", "refused", "flags", "news")}
            for d in decisions[-60:]
        ][::-1],
        "lessons": [lesson for lesson in sim.load_lessons() if lesson["status"] != "rejected"][::-1],
    }


def render(data):
    # No "<" at all inside the script: news text must never be able to end it and inject anything.
    return PAGE.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


def write_page(state, bars):
    sim.sim_dir().mkdir(parents=True, exist_ok=True)
    path = page_path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(render(build_data(state, bars)), encoding="utf-8")
    temporary.replace(path)
    return path


def open_page():
    """Rebuild the page and open it. Returns what to tell the user."""
    state = sim.load_state()
    if not state:
        return "The practice portfolios haven't started yet. Run:  python simulator.py --install"
    bars = sim.fetch_all(sim.UNIVERSE)
    if sim.BENCHMARK not in bars:
        if page_path().exists():
            webbrowser.open(page_path().as_uri())
            return f"I couldn't read fresh market data, so this is the last saved page: {page_path()}"
        return "I couldn't read the market data just now, so there's no page to show yet."
    path = write_page(state, bars)
    webbrowser.open(path.as_uri())
    return f"Opened the graphs in your browser: {path}"


PAGE = pages.load("dashboard.html")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(open_page())
