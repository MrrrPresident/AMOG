"""Stock prices and the numbers worked out from them, in code, so the model never does the arithmetic."""

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import requests

from amog import config

# What /impact measures: the market overall, each sector, and the things world events move first.
# What can go wrong reading a price: the network, an unknown ticker, or a reply in an unexpected shape.
DATA_ERRORS = (requests.RequestException, ValueError, KeyError, TypeError, IndexError)
MARKET_WATCH = {
    "^GSPC": "S&P 500 (the whole US market)",
    "XLE": "Energy stocks",
    "XLF": "Financial stocks",
    "XLK": "Technology stocks",
    "XLV": "Health care stocks",
    "XLI": "Industrial and defense stocks",
    "XLB": "Materials stocks",
    "XLY": "Consumer discretionary stocks",
    "XLP": "Consumer staples stocks",
    "XLU": "Utility stocks",
    "XLRE": "Real estate stocks",
    "XLC": "Communication stocks",
    "CL=F": "Crude oil",
    "GC=F": "Gold",
    "DX-Y.NYB": "US dollar index",
    "^TNX": "10-year US Treasury yield (changes are in the yield itself)",
    "^VIX": "VIX (expected market swings; up means more fear)",
}


def moving_average(values, n):
    return sum(values[-n:]) / n if len(values) >= n else None


def rsi(closes, n=14):
    """Relative Strength Index with Wilder's smoothing: 0 to 100, or None with too little data."""
    if len(closes) <= n:
        return None
    changes = [b - a for a, b in zip(closes, closes[1:], strict=False)]
    gain = sum(max(c, 0) for c in changes[:n]) / n
    loss = sum(max(-c, 0) for c in changes[:n]) / n
    for c in changes[n:]:
        gain = (gain * (n - 1) + max(c, 0)) / n
        loss = (loss * (n - 1) + max(-c, 0)) / n
    return 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)


def stock_history(symbol):
    """A year of daily data from Yahoo Finance: (details, dates, closes, volumes). Raises ValueError if unknown."""
    symbol = symbol.strip().upper()
    if not config.TICKER.fullmatch(symbol):
        raise ValueError(f"'{symbol}' is not a ticker symbol")
    # shortcut: Yahoo's unofficial endpoint needs no key but can change or block; swap in a paid API if it does.
    r = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(symbol)}",
        params={"range": "1y", "interval": "1d"},
        timeout=15,
        headers={"User-Agent": config.USER_AGENT},
    )
    if r.status_code == 404:
        raise ValueError(f"no market data for '{symbol}'")
    r.raise_for_status()
    result = r.json()["chart"]["result"][0]
    details, row = result["meta"], result["indicators"]["quote"][0]
    days = [
        d
        for d in zip(result.get("timestamp", []), row.get("close", []), row.get("volume", []), strict=False)
        if d[1] is not None
    ]
    if not days:
        raise ValueError(f"no market data for '{symbol}'")
    offset = timedelta(seconds=details.get("gmtoffset", 0))  # the exchange's own calendar day
    dates = [datetime.fromtimestamp(d[0], UTC) + offset for d in days]
    closes, volumes = [d[1] for d in days], [d[2] or 0 for d in days]
    # The daily list can lag a session behind the summary, which has the newest price.
    if details.get("regularMarketPrice") and details.get("regularMarketTime"):
        newest = datetime.fromtimestamp(details["regularMarketTime"], UTC) + offset
        if newest.date() > dates[-1].date():
            dates.append(newest)
            closes.append(details["regularMarketPrice"])
            volumes.append(details.get("regularMarketVolume") or 0)
    return details, dates, closes, volumes


def market_snapshot():
    """How each market in MARKET_WATCH has moved, worked out in code so the model doesn't guess or do the sums."""

    def moves(symbol):
        try:
            _, dates, closes, _ = stock_history(symbol)
        except DATA_ERRORS:
            return None  # one market failing shouldn't lose the rest
        return dates[-1], {
            label: (closes[-1] / closes[-1 - days] - 1) * 100
            for label, days in (("1 day", 1), ("1 week", 5), ("1 month", 21))
            if days < len(closes)
        }

    with ThreadPoolExecutor(8) as pool:
        rows = dict(zip(MARKET_WATCH, pool.map(moves, MARKET_WATCH), strict=False))
    overall = rows.get("^GSPC")
    lines = []
    for symbol, row in rows.items():
        if row is None:
            continue
        changes = ", ".join(f"{label} {change:+.1f}%" for label, change in row[1].items())
        line = f"{MARKET_WATCH[symbol]} [{symbol}]: {changes} (to {row[0]:%Y-%m-%d})"
        if (
            overall
            and symbol != "^GSPC"
            and symbol.startswith("XL")
            and "1 month" in row[1]
            and "1 month" in overall[1]
        ):
            line += f"; {row[1]['1 month'] - overall[1]['1 month']:+.1f} points against the S&P 500 over 1 month"
        lines.append(line)
    return "\n".join(lines)


def price_on(history, day):
    """The first closing price on or after an ISO date. Raises ValueError if there isn't one yet."""
    _, dates, closes, _ = history
    for when, close in zip(dates, closes, strict=False):
        if when.date().isoformat() >= day:
            return close
    raise ValueError(f"no price for {day}")


def stock_report(details, dates, closes, volumes):
    """The numbers worked out in code, so the model reads them instead of doing the arithmetic itself."""
    last = closes[-1]
    lines = [
        f"{details.get('symbol')} ({details.get('longName') or details.get('shortName') or 'name unknown'}, "
        f"{details.get('fullExchangeName', 'exchange unknown')}, prices in "
        f"{details.get('currency', 'unknown currency')})",
        f"Latest price: {last:,.2f} on {dates[-1]:%Y-%m-%d} (market data can be delayed)",
    ]
    for label, days_back in (("1 day", 1), ("1 month", 21), ("6 months", 126), ("about 1 year", len(closes) - 1)):
        if 0 < days_back < len(closes):
            lines.append(f"Change over {label}: {(last / closes[-1 - days_back] - 1) * 100:+.1f}%")
    lines.append(f"Range over this period: low {min(closes):,.2f}, high {max(closes):,.2f} (closing prices)")
    for n in (20, 50, 200):
        average = moving_average(closes, n)
        if average:
            lines.append(
                f"{n}-day moving average: {average:,.2f} (the price is {'above' if last > average else 'below'} it)"
            )
    strength = rsi(closes)
    if strength is not None:
        lines.append(f"RSI (14 days): {strength:.0f}")
    usual = moving_average(volumes, 63)
    if usual:
        lines.append(f"Latest volume: {volumes[-1]:,}, {volumes[-1] / usual:.1f} times the 3-month average")
    return "\n".join(lines)


def price_chart_png(details, dates, closes):
    """PNG bytes of a price chart with its 20 and 50 day moving averages."""
    from PIL import Image, ImageDraw, ImageFont

    width, height, left, right, top, bottom = 1040, 720, 130, 30, 84, 62
    image = Image.new("RGB", (width, height), "#120a08")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(24)
    low, high = min(closes), max(closes)
    span = (high - low) or 1

    def x(i):
        return left + i * (width - left - right) / max(len(closes) - 1, 1)

    def y(v):
        return top + (high - v) / span * (height - top - bottom)

    for step in range(5):
        value = low + span * step / 4
        draw.line([(left, y(value)), (width - right, y(value))], fill="#33241c")
        draw.text((left - 12, y(value)), f"{value:,.2f}", fill="#c9b8a8", font=font, anchor="rm")
    for i in range(0, len(dates), max(len(dates) // 5, 1)):
        draw.text((x(i), height - bottom + 14), f"{dates[i]:%b %y}", fill="#c9b8a8", font=font, anchor="mt")
    legend = left
    for n, color in ((20, "#6fb7d6"), (50, "#c58bd6")):
        points = [(x(i), y(moving_average(closes[: i + 1], n))) for i in range(n - 1, len(closes))]
        if len(points) > 1:
            draw.line(points, fill=color, width=2)
            draw.text((legend + 200, 46), f"{n}-day average", fill=color, font=font)
            legend += 220
    draw.line([(x(i), y(c)) for i, c in enumerate(closes)], fill="#ffb347", width=3, joint="curve")
    draw.text((left, 46), "Closing price", fill="#ffb347", font=font)
    draw.text(
        (left, 10),
        f"{details.get('symbol')}, {details.get('currency', '')}, {dates[0]:%b %Y} to {dates[-1]:%b %Y}",
        fill="#f5e6d8",
        font=font,
    )
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
