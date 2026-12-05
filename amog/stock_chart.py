#!/usr/bin/env python3
"""
An interactive stock chart in your browser: one local file with no outside scripts.

  python stock_chart.py AAPL            one stock
  python stock_chart.py AAPL MSFT NVDA  compare them, in percent (up to 5)

The prices are saved in the page, so it shows them as of when it was made: run it again for fresh ones.
"""

import json
import re
import sys
import tempfile
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import requests

from amog import config, pages

MAX_SYMBOLS = 5


def fetch_rows(symbol, intraday=None):
    """(details, rows) with rows as [time, open, high, low, close, volume]. Times are the exchange's own local time."""
    if intraday:
        params = {"range": intraday[0], "interval": intraday[1]}
    else:  # explicit dates: asking for range=max at 1d silently returns monthly data instead
        params = {"period1": 0, "period2": int(time.time()), "interval": "1d"}
    r = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(symbol)}",
        params=params,
        timeout=30,
        headers={"User-Agent": config.USER_AGENT},
    )
    if r.status_code == 404:
        raise ValueError(f"no market data for '{symbol}'")
    r.raise_for_status()
    result = r.json()["chart"]["result"][0]
    details, row = result["meta"], result["indicators"]["quote"][0]
    offset = details.get("gmtoffset", 0)
    shape = "%Y-%m-%d %H:%M" if intraday else "%Y-%m-%d"
    rows = []
    for stamp, o, h, low, c, v in zip(
        result.get("timestamp", []), row["open"], row["high"], row["low"], row["close"], row["volume"], strict=False
    ):
        if None not in (o, h, low, c):
            when = datetime.fromtimestamp(stamp + offset, UTC).strftime(shape)
            rows.append([when, round(o, 4), round(h, 4), round(low, 4), round(c, 4), v or 0])
    # Yahoo's daily list can leave out the newest session some of the time, while its summary has that session's price.
    newest, stamp = details.get("regularMarketPrice"), details.get("regularMarketTime")
    if not intraday and rows and newest and stamp:
        day = datetime.fromtimestamp(stamp + offset, UTC).strftime("%Y-%m-%d")
        if day > rows[-1][0]:
            high, low = details.get("regularMarketDayHigh") or newest, details.get("regularMarketDayLow") or newest
            rows.append(
                [
                    day,
                    round(details.get("regularMarketOpen") or newest, 4),
                    round(high, 4),
                    round(low, 4),
                    round(newest, 4),
                    details.get("regularMarketVolume") or 0,
                ]
            )
    return details, rows


def fetch_symbol(symbol):
    """All of a symbol's prices. Raises ValueError if there's no daily data; missing intraday data just disables 1D
    and 5D."""
    symbol = symbol.strip().upper()
    if not config.TICKER.fullmatch(symbol):
        raise ValueError(f"'{symbol}' is not a ticker symbol")
    details, daily = fetch_rows(symbol)
    if not daily:
        raise ValueError(f"no market data for '{symbol}'")
    data = {
        "symbol": details.get("symbol", symbol),
        "name": details.get("longName") or details.get("shortName") or symbol,
        "exchange": details.get("fullExchangeName", ""),
        "currency": details.get("currency", ""),
        "price": details.get("regularMarketPrice"),
        "high52": details.get("fiftyTwoWeekHigh"),
        "low52": details.get("fiftyTwoWeekLow"),
        "daily": daily,
        "day": [],
        "week": [],
        "previous": None,
    }
    for key, setting in (("day", ("1d", "5m")), ("week", ("5d", "15m"))):
        try:
            found, rows = fetch_rows(symbol, setting)
            data[key] = rows
            if key == "day":
                data["previous"] = found.get("chartPreviousClose")
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
            pass
    return data


def build_page(stocks, made=None):
    payload = {"stocks": stocks, "made": made or datetime.now().strftime("%B %d, %Y at %H:%M")}
    # No "<" at all inside the script: text from the data must never be able to end it and inject anything.
    return PAGE.replace(
        "__DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    )


def chart_path(symbols):
    folder = Path(tempfile.gettempdir()) / "amog-charts"  # rebuilt on demand, so it doesn't belong with AMOG's data
    folder.mkdir(exist_ok=True)
    return folder / f"chart-{'-'.join(re.sub(r'[^A-Z0-9]', '_', s) for s in symbols)}.html"


def open_chart(argument):
    """Build the page for the symbols named and open it. Returns what to tell the user."""
    symbols = list(dict.fromkeys(re.split(r"[\s,]+", argument.strip().upper())))
    symbols = [s for s in symbols if s]
    if not symbols:
        return "Usage: /chart <ticker>, for example /chart AAPL, or /chart AAPL MSFT to compare them"
    notes = []
    if len(symbols) > MAX_SYMBOLS:
        notes.append(f"I can only compare {MAX_SYMBOLS} at a time, so I left out: {', '.join(symbols[MAX_SYMBOLS:])}.")
        symbols = symbols[:MAX_SYMBOLS]

    def one(symbol):
        try:
            return fetch_symbol(symbol)
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError) as e:
            notes.append(f"I couldn't chart {symbol}: {e}.")
            return None

    with ThreadPoolExecutor(MAX_SYMBOLS) as pool:
        stocks = [s for s in pool.map(one, symbols) if s]
    if not stocks:
        return " ".join(notes)
    path = chart_path([s["symbol"] for s in stocks])
    path.write_text(build_page(stocks), encoding="utf-8")
    webbrowser.open(path.as_uri())
    return " ".join(
        notes + [f"Opened the interactive chart of {', '.join(s['symbol'] for s in stocks)} in your browser."]
    )


PAGE = pages.load("chart.html")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(open_chart(" ".join(sys.argv[1:])))
