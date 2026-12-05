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
from datetime import datetime, timezone
from pathlib import Path

import requests

import bot

MAX_SYMBOLS = 5


def fetch_rows(symbol, intraday=None):
    """(details, rows) with rows as [time, open, high, low, close, volume]. Times are the exchange's own local time."""
    if intraday:
        params = {"range": intraday[0], "interval": intraday[1]}
    else:  # explicit dates: asking for range=max at 1d silently returns monthly data instead
        params = {"period1": 0, "period2": int(time.time()), "interval": "1d"}
    r = requests.get(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(symbol)}",
        params=params, timeout=30, headers={"User-Agent": bot.USER_AGENT},
    )
    if r.status_code == 404:
        raise ValueError(f"no market data for '{symbol}'")
    r.raise_for_status()
    result = r.json()["chart"]["result"][0]
    details, row = result["meta"], result["indicators"]["quote"][0]
    offset = details.get("gmtoffset", 0)
    shape = "%Y-%m-%d %H:%M" if intraday else "%Y-%m-%d"
    rows = []
    for stamp, o, h, l, c, v in zip(result.get("timestamp", []), row["open"], row["high"], row["low"], row["close"], row["volume"]):
        if None not in (o, h, l, c):
            when = datetime.fromtimestamp(stamp + offset, timezone.utc).strftime(shape)
            rows.append([when, round(o, 4), round(h, 4), round(l, 4), round(c, 4), v or 0])
    # Yahoo's daily list can leave out the newest session some of the time, while its summary has that session's price.
    newest, stamp = details.get("regularMarketPrice"), details.get("regularMarketTime")
    if not intraday and rows and newest and stamp:
        day = datetime.fromtimestamp(stamp + offset, timezone.utc).strftime("%Y-%m-%d")
        if day > rows[-1][0]:
            high, low = details.get("regularMarketDayHigh") or newest, details.get("regularMarketDayLow") or newest
            rows.append([day, round(details.get("regularMarketOpen") or newest, 4), round(high, 4), round(low, 4), round(newest, 4), details.get("regularMarketVolume") or 0])
    return details, rows


def fetch_symbol(symbol):
    """All of a symbol's prices. Raises ValueError if there's no daily data; missing intraday data just disables 1D and 5D."""
    symbol = symbol.strip().upper()
    if not bot.TICKER.fullmatch(symbol):
        raise ValueError(f"'{symbol}' is not a ticker symbol")
    details, daily = fetch_rows(symbol)
    if not daily:
        raise ValueError(f"no market data for '{symbol}'")
    data = {
        "symbol": details.get("symbol", symbol), "name": details.get("longName") or details.get("shortName") or symbol,
        "exchange": details.get("fullExchangeName", ""), "currency": details.get("currency", ""),
        "price": details.get("regularMarketPrice"), "high52": details.get("fiftyTwoWeekHigh"), "low52": details.get("fiftyTwoWeekLow"),
        "daily": daily, "day": [], "week": [], "previous": None,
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
    return PAGE.replace("__DATA__", json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))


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
    return " ".join(notes + [f"Opened the interactive chart of {', '.join(s['symbol'] for s in stocks)} in your browser."])


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AMOG chart</title>
<style>
:root{color-scheme:light;--surface:#fcfcfb;--panel:#f3f2ee;--line:#e2e0d9;--text:#0b0b0b;--text2:#52514e;--muted:#6f6e69;
 --up:#1baf7a;--down:#e34948;--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--s4:#eda100;--s5:#e87ba4;--on:#2a78d6;--on-text:#fff;--band:rgba(82,81,78,.12)}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#1a1a19;--panel:#252523;--line:#3a3a37;--text:#f0efec;--text2:#c3c2b7;--muted:#9c9b92;
 --up:#199e70;--down:#e66767;--s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;--s5:#d55181;--on:#3987e5;--on-text:#fff;--band:rgba(195,194,183,.13)}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface);color:var(--text);font:14px/1.4 "Segoe UI",system-ui,sans-serif}
main{max-width:1240px;margin:auto;padding:20px 20px 40px}
h1{font-size:20px;margin:0;font-weight:600}.sub{color:var(--text2)}.small{color:var(--muted);font-size:12.5px}
.price{font-size:32px;font-weight:600;font-variant-numeric:tabular-nums;margin-top:2px}
.change{font-size:16px;font-variant-numeric:tabular-nums;margin-left:8px;font-weight:500}
.bar{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;margin-top:14px}
.group{display:inline-flex;flex-wrap:wrap;gap:2px;background:var(--panel);border-radius:8px;padding:3px}
button{font:inherit;border:0;background:none;color:var(--text2);padding:4px 10px;border-radius:6px;cursor:pointer;min-height:30px}
button:hover:not(:disabled){color:var(--text);background:var(--line)}button[aria-pressed=true]{background:var(--on);color:var(--on-text)}
button:disabled{opacity:.4;cursor:not-allowed}button:focus-visible,input:focus-visible,canvas:focus-visible{outline:2px solid var(--on);outline-offset:2px}
label{display:inline-flex;gap:5px;align-items:center;color:var(--text2);cursor:pointer}
.swatch{display:inline-block;width:14px;height:0;border-top:2px solid}
#readout{display:flex;flex-wrap:wrap;gap:2px 16px;min-height:44px;margin-top:12px;font-variant-numeric:tabular-nums;color:var(--text2);align-content:flex-start}
#readout b{color:var(--text);font-weight:600}
#wrap{position:relative;margin-top:4px;height:min(62vh,600px);min-height:360px}
canvas{display:block;width:100%;height:100%;touch-action:none;cursor:crosshair;border-radius:4px}
canvas.dragging{cursor:grabbing}
.legend{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:8px;color:var(--text2)}.legend span{display:inline-flex;align-items:center;gap:6px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{padding:5px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{color:var(--text2);font-weight:600}.scroll{overflow-x:auto}
details{margin-top:12px}summary{cursor:pointer;color:var(--text2)}
</style></head><body><main>
<h1 id="title"></h1><div class="sub" id="where"></div>
<div><span class="price" id="price"></span><span class="change" id="change"></span></div>
<div class="bar"><div class="group" id="ranges" role="group" aria-label="Time range"></div>
 <div class="group" id="types" role="group" aria-label="Chart type"></div>
 <span id="toggles" style="display:inline-flex;flex-wrap:wrap;gap:4px 12px"></span>
 <button id="reset" title="Back to the whole range">Reset zoom</button></div>
<div id="readout" role="status"></div>
<div id="wrap"><canvas id="c" tabindex="0" role="img"></canvas></div>
<div class="legend" id="legend"></div>
<p class="small" style="margin:8px 0 0">Drag to move, scroll to zoom, and double-click to reset. The arrow keys and + and &minus; work too. <span id="note"></span></p>
<details id="tableBox"><summary>See the visible prices as a table</summary><div class="scroll" id="table"></div></details>
<p class="small" id="foot"></p>
</main>
<script id="payload" type="application/json">__DATA__</script>
<script>
"use strict";
const P = JSON.parse(document.getElementById("payload").textContent);
const S = P.stocks, main = S[0], comparing = S.length > 1;
const $ = id => document.getElementById(id);
const RANGES = ["1D", "5D", "1M", "3M", "6M", "YTD", "1Y", "5Y", "Max"];
const AVERAGES = {sma20: [20, "--s2", "20-day average"], sma50: [50, "--s3", "50-day average"], sma200: [200, "--s4", "200-day average"]};
const on = {type: comparing ? "line" : "candles", sma20: false, sma50: false, sma200: false, volume: !comparing, rsi: false, boll: false, macd: false, range: "6M"};
let rows = [], view = [0, 1], hover = null, bucket = "day", intraday = false, drag = null, frame = 0;
const shows = key => on[key] && !intraday;
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const num = (v, d = 2) => v == null ? "n/a" : v.toLocaleString("en-US", {minimumFractionDigits: d, maximumFractionDigits: d});
const dec = v => Math.abs(v) >= 1 ? 2 : 4;
const signed = (v, d = 2) => (v >= 0 ? "+" : "−") + num(Math.abs(v), d);
const shortNum = v => v >= 1e9 ? num(v / 1e9) + "B" : v >= 1e6 ? num(v / 1e6) + "M" : v >= 1e3 ? num(v / 1e3, 1) + "K" : String(v);

// Indicators are worked out on the full daily history, so they're right from the first visible day.
function withIndicators(raw) {
  const out = raw.map(r => ({t: r[0], o: r[1], h: r[2], l: r[3], c: r[4], v: r[5]}));
  for (const [key, [n]] of Object.entries(AVERAGES)) {
    let sum = 0;
    out.forEach((r, i) => { sum += r.c; if (i >= n) sum -= out[i - n].c; if (i >= n - 1) r[key] = sum / n; });
  }
  let gain = 0, loss = 0;
  out.forEach((r, i) => {
    if (!i) return;
    const d = r.c - out[i - 1].c, up = Math.max(d, 0), dn = Math.max(-d, 0);
    if (i <= 14) { gain += up / 14; loss += dn / 14; } else { gain = (gain * 13 + up) / 14; loss = (loss * 13 + dn) / 14; }
    if (i >= 14) r.rsi = loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
  });
  // MACD (12, 26, 9) and Bollinger Bands (20, 2): the same formulas as /ta, so the two always agree.
  let fast, slow, slowSignal;
  out.forEach((r, i) => {
    fast = i ? r.c * 2 / 13 + fast * 11 / 13 : r.c;
    slow = i ? r.c * 2 / 27 + slow * 25 / 27 : r.c;
    r.macd = fast - slow;
    slowSignal = i ? r.macd * 2 / 10 + slowSignal * 8 / 10 : r.macd;
    r.macdSignal = slowSignal;
    if (i >= 19) {
      let mean = 0, spread = 0;
      for (let k = i - 19; k <= i; k++) mean += out[k].c / 20;
      for (let k = i - 19; k <= i; k++) spread += (out[k].c - mean) ** 2 / 20;
      r.bandHigh = mean + 2 * Math.sqrt(spread);
      r.bandLow = mean - 2 * Math.sqrt(spread);
    }
  });
  return out;
}
const dailyOf = S.map(s => withIndicators(s.daily));

function startOfRange(range, last) {
  const d = new Date(last.slice(0, 10) + "T12:00");
  if (range === "YTD") return d.getFullYear() + "-01-01";
  const months = {"1M": 1, "3M": 3, "6M": 6, "1Y": 12, "5Y": 60}[range];
  if (!months) return "";
  d.setMonth(d.getMonth() - months);
  return d.toISOString().slice(0, 10);
}
function weekKey(t) { const d = new Date(t + "T12:00"); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d.toISOString().slice(0, 10); }
// Long ranges use weekly or monthly candles, because thousands of daily ones can't be told apart.
function grouped(list, how) {
  if (how === "day") return list;
  const out = [];
  let key = null;
  for (const r of list) {
    const k = how === "week" ? weekKey(r.t) : r.t.slice(0, 7);
    if (k !== key) { out.push({...r}); key = k; continue; }
    const g = out[out.length - 1];
    Object.assign(g, {...r, t: r.t, o: g.o, h: Math.max(g.h, r.h), l: Math.min(g.l, r.l), v: g.v + r.v});
  }
  return out;
}
function seriesFor(index, range) {
  if (range === "1D" || range === "5D") return withIndicators(range === "1D" ? S[index].day : S[index].week);
  const all = dailyOf[index], from = startOfRange(range, dailyOf[0].at(-1).t);
  return all.filter(r => r.t >= from);
}
function setRange(range) {
  on.range = range; intraday = range === "1D" || range === "5D";
  const first = seriesFor(0, range);
  bucket = intraday ? "day" : first.length > 2600 ? "month" : first.length > 520 ? "week" : "day";
  rows = grouped(first, bucket);
  S.slice(1).forEach((s, i) => {
    const other = new Map(grouped(seriesFor(i + 1, range), bucket).map(r => [bucket === "day" ? r.t : bucket === "week" ? weekKey(r.t) : r.t.slice(0, 7), r.c]));
    rows.forEach(r => { (r.others ||= [])[i] = other.get(bucket === "day" ? r.t : bucket === "week" ? weekKey(r.t) : r.t.slice(0, 7)); });
  });
  view = [0, rows.length]; hover = null;
  syncControls(); schedule();
}

// Everything visible is measured from the first visible value, so zooming re-bases a comparison the way Yahoo's does.
function bases() {
  const start = Math.max(Math.floor(view[0]), 0), end = Math.min(Math.ceil(view[1]), rows.length);
  const base = [rows[start]?.c];
  S.slice(1).forEach((_, i) => { let v; for (let k = start; k < end && v == null; k++) v = rows[k].others?.[i]; base.push(v); });
  return base;
}

const canvas = $("c"), ctx = canvas.getContext("2d");
function schedule() { cancelAnimationFrame(frame); frame = requestAnimationFrame(draw); }
function niceTicks(lo, hi, count) {
  const raw = (hi - lo) / Math.max(count, 1) || 1, mag = 10 ** Math.floor(Math.log10(raw)), norm = raw / mag;
  const step = (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag, ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-6; v += step) ticks.push(+v.toFixed(10));
  return {ticks, step};
}
function layout(W, H) {
  const right = 78, bottom = 26, top = 8, gap = 12, plotW = W - right - 1;
  const rsiH = on.rsi && !comparing ? Math.max(70, H * .15) : 0, volH = on.volume && !comparing ? Math.max(50, H * .13) : 0;
  const macdH = on.macd && !comparing ? Math.max(90, H * .17) : 0;
  const mainH = H - top - bottom - (rsiH ? rsiH + gap : 0) - (volH ? volH + gap : 0) - (macdH ? macdH + gap : 0);
  const volY = top + mainH + gap, rsiY = volY + (volH ? volH + gap : 0), macdY = rsiY + (rsiH ? rsiH + gap : 0);
  return {right, bottom, top, plotW, mainH, volH, volY, rsiH, rsiY, macdH, macdY};
}
function formatTick(t) {
  if (intraday) return on.range === "1D" ? t.slice(11) : new Date(t.slice(0, 10) + "T12:00").toLocaleDateString("en-US", {month: "short", day: "numeric"});
  const d = new Date(t.slice(0, 10) + "T12:00"), span = view[1] - view[0];
  const days = span * (bucket === "month" ? 30 : bucket === "week" ? 7 : 1);
  if (days > 3000) return String(d.getFullYear()); // shorter spans would repeat the same year
  if (days > 300) return d.toLocaleDateString("en-US", {month: "short", year: "2-digit"});
  return d.toLocaleDateString("en-US", {month: "short", day: "numeric"});
}
function draw() {
  const box = canvas.getBoundingClientRect(), ratio = window.devicePixelRatio || 1;
  const W = box.width, H = box.height;
  if (canvas.width !== Math.round(W * ratio) || canvas.height !== Math.round(H * ratio)) { canvas.width = Math.round(W * ratio); canvas.height = Math.round(H * ratio); }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, W, H);
  const C = {line: css("--line"), text2: css("--text2"), text: css("--text"), up: css("--up"), down: css("--down"), s1: css("--s1"), surface: css("--surface"), panel: css("--panel")};
  const L = layout(W, H);
  if (!rows.length) { ctx.fillStyle = C.text2; ctx.font = "14px Segoe UI"; ctx.fillText("No prices for this range.", 20, 40); updateText(); return; }
  const start = Math.max(Math.floor(view[0]), 0), end = Math.min(Math.ceil(view[1]), rows.length);
  const visible = rows.slice(start, end), span = view[1] - view[0];
  const x = i => (i + .5 - view[0]) / span * L.plotW;
  const base = bases();
  const pct = comparing;
  const value = (r, s) => s === 0 ? r.c : r.others?.[s - 1];
  let lo = Infinity, hi = -Infinity;
  const widen = v => { if (v != null && isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); } };
  if (pct) { S.forEach((_, s) => { for (const r of visible) { const v = value(r, s); if (v != null && base[s]) widen((v / base[s] - 1) * 100); } }); widen(0); }
  else {
    for (const r of visible) {
      if (on.type === "candles") { widen(r.h); widen(r.l); } else widen(r.c);
      for (const key in AVERAGES) if (shows(key)) widen(r[key]);
      if (on.boll) { widen(r.bandHigh); widen(r.bandLow); }
    }
    if (on.range === "1D" && main.previous) widen(main.previous);
  }
  if (lo === Infinity) { lo = 0; hi = 1; }
  const pad = (hi - lo) * .06 || Math.abs(hi) * .02 || 1; lo -= pad; hi += pad;
  const y = v => L.top + (hi - v) / (hi - lo) * L.mainH;

  // Grid and price axis
  ctx.font = "12px Segoe UI, system-ui, sans-serif"; ctx.textBaseline = "middle"; ctx.textAlign = "left";
  const {ticks, step} = niceTicks(lo, hi, Math.max(3, Math.round(L.mainH / 62)));
  const places = pct ? (step < 1 ? 1 : 0) : (step < .01 ? 4 : step < 1 ? 2 : step < 10 ? 1 : 0);
  ctx.lineWidth = 1;
  for (const v of ticks) {
    const py = Math.round(y(v)) + .5;
    ctx.strokeStyle = C.line; ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(L.plotW, py); ctx.stroke();
    ctx.fillStyle = C.text2; ctx.fillText(pct ? signed(v, places) + "%" : num(v, places), L.plotW + 8, py);
  }
  // Time axis: evenly spaced labels, on whole candles
  const labels = Math.max(2, Math.floor(L.plotW / 110)), every = Math.max(1, Math.ceil(span / labels));
  ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
  const axisY = H - 8;
  for (let i = Math.ceil(start / every) * every; i < end; i += every) {
    const px = x(i);
    if (px < 24 || px > L.plotW - 24) continue;
    ctx.fillStyle = C.text2; ctx.fillText(formatTick(rows[i].t), px, axisY);
    ctx.strokeStyle = C.line; ctx.beginPath(); ctx.moveTo(Math.round(px) + .5, L.top); ctx.lineTo(Math.round(px) + .5, L.top + L.mainH); ctx.stroke();
  }
  ctx.save(); ctx.beginPath(); ctx.rect(0, 0, L.plotW, H); ctx.clip();

  // Prices
  const trace = (getter, color, width = 2) => {
    ctx.beginPath(); let pen = false;
    for (let i = start; i < end; i++) { const v = getter(rows[i]); if (v == null) { pen = false; continue; } const px = x(i), py = y(v); pen ? ctx.lineTo(px, py) : ctx.moveTo(px, py); pen = true; }
    ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = "round"; ctx.stroke();
  };
  if (on.boll && !pct) {
    ctx.beginPath(); let pen = false, tail = [];
    for (let i = start; i < end; i++) { const r = rows[i]; if (r.bandHigh == null) continue; pen ? ctx.lineTo(x(i), y(r.bandHigh)) : ctx.moveTo(x(i), y(r.bandHigh)); pen = true; tail.push([x(i), y(r.bandLow)]); }
    for (const [px, py] of tail.reverse()) ctx.lineTo(px, py);
    ctx.closePath(); ctx.fillStyle = css("--band"); ctx.fill();
    trace(r => r.bandHigh, C.text2, 1); trace(r => r.bandLow, C.text2, 1);
  }
  if (on.range === "1D" && main.previous && !pct) {
    ctx.setLineDash([4, 4]); ctx.strokeStyle = C.text2; ctx.lineWidth = 1; const py = Math.round(y(main.previous)) + .5; ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(L.plotW, py); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = C.text2; ctx.textAlign = "left"; ctx.textBaseline = "bottom"; ctx.fillText(`Previous close ${num(main.previous, dec(main.previous))}`, 6, py - 2);
  }
  if (pct) {
    S.forEach((_, s) => { if (base[s]) trace(r => { const v = value(r, s); return v == null ? null : (v / base[s] - 1) * 100; }, css(`--s${s + 1}`)); });
  } else if (on.type === "candles") {
    const w = Math.max(1, L.plotW / span * .68);
    for (let i = start; i < end; i++) {
      const r = rows[i], px = x(i), up = r.c >= r.o, color = up ? C.up : C.down;
      ctx.strokeStyle = color; ctx.lineWidth = 1;
      const cx = Math.round(px) + .5;
      ctx.beginPath(); ctx.moveTo(cx, y(r.h)); ctx.lineTo(cx, y(Math.max(r.o, r.c))); ctx.moveTo(cx, y(Math.min(r.o, r.c))); ctx.lineTo(cx, y(r.l)); ctx.stroke();
      const top = y(Math.max(r.o, r.c)), height = Math.max(1, Math.abs(y(r.o) - y(r.c)));
      if (w < 3) { ctx.beginPath(); ctx.moveTo(cx, top); ctx.lineTo(cx, top + height); ctx.lineWidth = Math.max(1, w); ctx.stroke(); }
      else if (up) { ctx.fillStyle = C.surface; ctx.fillRect(px - w / 2, top, w, height); ctx.lineWidth = 1; ctx.strokeRect(Math.round(px - w / 2) + .5, Math.round(top) + .5, Math.round(w) - 1, Math.max(1, Math.round(height))); } // rising candles are hollow, so direction isn't color alone
      else { ctx.fillStyle = color; ctx.fillRect(px - w / 2, top, w, height); }
    }
  } else {
    const grad = ctx.createLinearGradient(0, L.top, 0, L.top + L.mainH);
    grad.addColorStop(0, C.s1 + "40"); grad.addColorStop(1, C.s1 + "00");
    ctx.beginPath(); let first = null, lastX = 0;
    for (let i = start; i < end; i++) { const px = x(i), py = y(rows[i].c); first == null ? (ctx.moveTo(px, py), first = px) : ctx.lineTo(px, py); lastX = px; }
    ctx.lineTo(lastX, L.top + L.mainH); ctx.lineTo(first, L.top + L.mainH); ctx.closePath(); ctx.fillStyle = grad; ctx.fill();
    trace(r => r.c, C.s1);
  }
  if (!pct) for (const key in AVERAGES) if (shows(key)) trace(r => r[key], css(AVERAGES[key][1]));

  // Volume
  if (L.volH) {
    let top = 0; for (const r of visible) top = Math.max(top, r.v);
    const w = Math.max(1, L.plotW / span * .68);
    if (top) for (let i = start; i < end; i++) { const r = rows[i], h = r.v / top * (L.volH - 2); ctx.fillStyle = r.c >= r.o ? C.up : C.down; ctx.globalAlpha = .65; ctx.fillRect(x(i) - w / 2, L.volY + L.volH - h, w, h); }
    ctx.globalAlpha = 1;
  }
  // RSI
  if (L.rsiH) {
    const ry = v => L.rsiY + (100 - v) / 100 * L.rsiH;
    ctx.strokeStyle = C.line; ctx.lineWidth = 1;
    for (const v of [30, 70]) { ctx.setLineDash([3, 3]); const py = Math.round(ry(v)) + .5; ctx.beginPath(); ctx.moveTo(0, py); ctx.lineTo(L.plotW, py); ctx.stroke(); ctx.setLineDash([]); }
    ctx.beginPath(); let pen = false;
    for (let i = start; i < end; i++) { const v = rows[i].rsi; if (v == null) { pen = false; continue; } pen ? ctx.lineTo(x(i), ry(v)) : ctx.moveTo(x(i), ry(v)); pen = true; }
    ctx.strokeStyle = css("--s5"); ctx.lineWidth = 2; ctx.stroke();
  }
  // MACD: its own scale, centred on zero, because it isn't a price
  let macdTop = 1;
  if (L.macdH) {
    for (const r of visible) macdTop = Math.max(macdTop === 1 ? 0 : macdTop, Math.abs(r.macd), Math.abs(r.macdSignal));
    macdTop = macdTop * 1.1 || 1;
    const my = v => L.macdY + (macdTop - v) / (2 * macdTop) * L.macdH, zero = Math.round(my(0)) + .5;
    ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, zero); ctx.lineTo(L.plotW, zero); ctx.stroke();
    const w = Math.max(1, L.plotW / span * .68);
    for (let i = start; i < end; i++) { const gap = rows[i].macd - rows[i].macdSignal; ctx.fillStyle = gap >= 0 ? C.up : C.down; ctx.globalAlpha = .6; ctx.fillRect(x(i) - w / 2, Math.min(my(0), my(gap)), w, Math.max(1, Math.abs(my(gap) - my(0)))); }
    ctx.globalAlpha = 1;
    const panelLine = (key, color) => { ctx.beginPath(); for (let i = start; i < end; i++) { const v = rows[i][key]; i === start ? ctx.moveTo(x(i), my(v)) : ctx.lineTo(x(i), my(v)); } ctx.strokeStyle = color; ctx.lineWidth = 2; ctx.stroke(); };
    panelLine("macd", C.s1); panelLine("macdSignal", css("--s2"));
  }
  ctx.restore();
  ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillStyle = C.text2;
  if (L.volH) { ctx.fillText("Volume", L.plotW + 8, L.volY + 8); }
  if (L.macdH) { ctx.fillText("MACD", L.plotW + 8, L.macdY + 8); ctx.fillText("0", L.plotW + 8, L.macdY + L.macdH / 2); ctx.fillStyle = C.text2; ctx.fillText("\u00B1" + num(macdTop, macdTop < 1 ? 3 : 1), L.plotW + 8, L.macdY + 25); }
  if (L.rsiH) { ctx.fillText("RSI", L.plotW + 8, L.rsiY + 8); const ry = v => L.rsiY + (100 - v) / 100 * L.rsiH; ctx.fillText("70", L.plotW + 8, ry(70)); ctx.fillText("30", L.plotW + 8, ry(30)); }

  // Latest value on the axis, or a label on each line when comparing
  const tag = (py, text, fill, ink) => { const h = 20; ctx.fillStyle = fill; ctx.fillRect(L.plotW + 1, py - h / 2, L.right - 2, h); ctx.fillStyle = ink; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillText(text, L.plotW + 6, py + .5); };
  if (pct) {
    const ends = S.map((st, s) => { for (let k = end - 1; k >= start; k--) { const v = value(rows[k], s); if (v != null && base[s]) return {s, st, change: (v / base[s] - 1) * 100}; } return null; }).filter(Boolean).sort((a, b) => b.change - a.change);
    let last = -Infinity;
    for (const e of ends) { const py = Math.max(y(e.change), last + 21); last = py; tag(py, `${e.st.symbol} ${signed(e.change, 1)}%`.slice(0, 13), css(`--s${e.s + 1}`), "#fff"); }
  } else if (end === rows.length) {
    const r = rows[end - 1]; tag(Math.max(L.top + 10, Math.min(L.top + L.mainH - 10, y(r.c))), num(r.c, dec(r.c)), on.type === "candles" ? (r.c >= r.o ? C.up : C.down) : C.s1, "#fff");
  }
  // Crosshair
  if (hover && hover.i >= start && hover.i < end) {
    const px = x(hover.i);
    ctx.strokeStyle = C.text2; ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(Math.round(px) + .5, L.top); ctx.lineTo(Math.round(px) + .5, H - L.bottom);
    if (hover.y >= L.top && hover.y <= L.top + L.mainH) { ctx.moveTo(0, Math.round(hover.y) + .5); ctx.lineTo(L.plotW, Math.round(hover.y) + .5); }
    ctx.stroke(); ctx.setLineDash([]);
    if (hover.y >= L.top && hover.y <= L.top + L.mainH) { const v = hi - (hover.y - L.top) / L.mainH * (hi - lo); tag(hover.y, pct ? signed(v, 1) + "%" : num(v, dec(v)), C.text, C.surface); }
    const stamp = longDate(rows[hover.i]), tw = ctx.measureText(stamp).width + 14, sx = Math.max(0, Math.min(L.plotW - tw, px - tw / 2));
    ctx.fillStyle = C.text; ctx.fillRect(sx, H - L.bottom + 3, tw, 20); ctx.fillStyle = C.surface; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(stamp, sx + tw / 2, H - L.bottom + 13.5);
    const marker = (mv, color) => { ctx.beginPath(); ctx.arc(px, y(mv), 4, 0, 7); ctx.fillStyle = color; ctx.fill(); ctx.strokeStyle = C.surface; ctx.lineWidth = 2; ctx.stroke(); };
    if (pct) S.forEach((_, s) => { const v = value(rows[hover.i], s); if (v != null && base[s]) marker((v / base[s] - 1) * 100, css(`--s${s + 1}`)); });
    else if (on.type === "line") marker(rows[hover.i].c, C.s1);
  }
  updateText();
}
function longDate(r) {
  if (intraday) return r.t.length > 10 ? new Date(r.t.replace(" ", "T")).toLocaleString("en-US", {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}) : r.t;
  const d = new Date(r.t + "T12:00");
  if (bucket === "month") return d.toLocaleDateString("en-US", {month: "long", year: "numeric"});
  return (bucket === "week" ? "Week to " : "") + d.toLocaleDateString("en-US", {month: "short", day: "numeric", year: "numeric"});
}
function updateText() {
  if (!rows.length) { $("readout").textContent = ""; return; }
  const start = Math.max(Math.floor(view[0]), 0), end = Math.min(Math.ceil(view[1]), rows.length);
  const r = hover && hover.i >= start && hover.i < end ? rows[hover.i] : rows[end - 1];
  const parts = [["", longDate(r)]];
  const put = (k, v) => parts.push([k, v]);
  if (comparing) {
    const base = bases();
    S.forEach((s, i) => { const v = i === 0 ? r.c : r.others?.[i - 1]; put(s.symbol, v == null ? "n/a" : `${num(v, dec(v))} (${signed((v / base[i] - 1) * 100)}%)`); });
  } else {
    put("Open", num(r.o, dec(r.o))); put("High", num(r.h, dec(r.h))); put("Low", num(r.l, dec(r.l))); put("Close", num(r.c, dec(r.c))); put("Volume", shortNum(r.v));
    for (const key in AVERAGES) if (shows(key) && r[key] != null) put(AVERAGES[key][2], num(r[key], dec(r[key])));
    if (on.rsi && r.rsi != null) put("RSI", num(r.rsi, 1));
    if (on.boll && r.bandHigh != null) put("Bollinger", `${num(r.bandLow, dec(r.bandLow))} to ${num(r.bandHigh, dec(r.bandHigh))}`);
    if (on.macd) { put("MACD", num(r.macd, dec(r.macd))); put("Signal", num(r.macdSignal, dec(r.macdSignal))); }
  }
  $("readout").replaceChildren(...parts.map(([k, v]) => { const s = document.createElement("span"); if (k) s.append(k + " "); const b = document.createElement("b"); b.textContent = v; s.append(b); return s; }));
  // The headline change follows what's on screen, or the previous close on 1D.
  const firstRow = rows[start], lastRow = rows[end - 1];
  const from = on.range === "1D" && main.previous && view[0] <= 0 ? main.previous : firstRow.c;
  const change = lastRow.c - from;
  $("price").textContent = `${comparing ? main.symbol + " " : ""}${num(lastRow.c, dec(lastRow.c))} ${main.currency}`;
  $("change").textContent = `${signed(change, dec(change))} (${signed(change / from * 100)}%) ${view[0] <= 0 && view[1] >= rows.length ? "over " + on.range : "on screen"}`;
  $("change").style.color = change >= 0 ? "var(--up)" : "var(--down)";
  canvas.setAttribute("aria-label", `${comparing ? "Comparison" : main.symbol} chart, ${on.range}. Latest ${num(lastRow.c, dec(lastRow.c))}. Change ${signed(change / from * 100)} percent. A table of the prices is below.`);
  if ($("tableBox").open) fillTable(start, end);
}
function fillTable(start, end) {
  const t = document.createElement("table"), head = t.insertRow();
  const cols = comparing ? ["Date", ...S.map(s => s.symbol)] : ["Date", "Open", "High", "Low", "Close", "Volume"];
  cols.forEach(c => { const th = document.createElement("th"); th.textContent = c; head.append(th); });
  for (let i = end - 1; i >= Math.max(start, end - 200); i--) {
    const r = rows[i], tr = t.insertRow();
    const cells = comparing ? [r.t, num(r.c, dec(r.c)), ...(r.others || []).map(v => v == null ? "n/a" : num(v, dec(v)))] : [r.t, num(r.o, dec(r.o)), num(r.h, dec(r.h)), num(r.l, dec(r.l)), num(r.c, dec(r.c)), shortNum(r.v)];
    cells.forEach(c => { tr.insertCell().textContent = c; });
  }
  $("table").replaceChildren(t);
}

// Controls
function button(label, group, press, disabled) { const b = document.createElement("button"); b.textContent = label; b.disabled = !!disabled; if (disabled) b.title = "No data for this range"; b.addEventListener("click", press); $(group).append(b); return b; }
const rangeButtons = Object.fromEntries(RANGES.map(r => [r, button(r, "ranges", () => setRange(r), (r === "1D" && !main.day.length) || (r === "5D" && !main.week.length))]));
const typeButtons = {candles: button("Candles", "types", () => { on.type = "candles"; syncControls(); schedule(); }, comparing), line: button("Line", "types", () => { on.type = "line"; syncControls(); schedule(); })};
const boxes = {};
function toggle(key, text, color, off) {
  const l = document.createElement("label"), i = document.createElement("input");
  i.type = "checkbox"; i.checked = on[key]; i.disabled = !!off;
  i.addEventListener("change", () => { on[key] = i.checked; syncControls(); schedule(); });
  l.append(i, color ? Object.assign(document.createElement("span"), {className: "swatch", style: `border-color:var(${color})`}) : "", text);
  if (off) { l.style.opacity = .4; l.title = "Not available when comparing"; }
  $("toggles").append(l); boxes[key] = i;
}
toggle("sma20", "20-day", "--s2", comparing); toggle("sma50", "50-day", "--s3", comparing); toggle("sma200", "200-day", "--s4", comparing);
toggle("boll", "Bollinger", "--text2", comparing); toggle("volume", "Volume", null, comparing); toggle("rsi", "RSI", "--s5", comparing); toggle("macd", "MACD", "--s1", comparing);
function syncControls() {
  for (const r in rangeButtons) rangeButtons[r].setAttribute("aria-pressed", r === on.range);
  for (const t in typeButtons) typeButtons[t].setAttribute("aria-pressed", t === on.type);
  $("reset").disabled = view[0] <= 0 && view[1] >= rows.length;
  for (const key in AVERAGES) if (!comparing) { boxes[key].disabled = intraday; boxes[key].parentElement.style.opacity = intraday ? .4 : 1; boxes[key].parentElement.title = intraday ? "Measured in days, so not available on 1D and 5D" : ""; }
  const legend = [];
  if (comparing) S.forEach((s, i) => legend.push([`--s${i + 1}`, s.symbol + " " + s.name]));
  else {
    legend.push(on.type === "candles" ? [null, "Candles: hollow means it closed higher, solid means it closed lower"] : ["--s1", `${main.symbol} closing price`]);
    for (const key in AVERAGES) if (shows(key)) legend.push([AVERAGES[key][1], AVERAGES[key][2]]);
    if (on.boll) legend.push(["--text2", "Bollinger Bands (20 candles, 2 standard deviations)"]);
    if (on.rsi) legend.push(["--s5", "RSI (14), with the common 30 and 70 levels"]);
    if (on.macd) legend.push(["--s1", "MACD (12, 26)"], ["--s2", "Its signal line (9); bars above zero mean MACD is above it"]);
  }
  $("legend").replaceChildren(...legend.map(([c, text]) => { const s = document.createElement("span"); if (c) { const m = document.createElement("span"); m.className = "swatch"; m.style.borderColor = `var(${c})`; s.append(m); } s.append(text); return s; }));
  $("note").textContent = (bucket === "week" ? "This long range shows one candle per week." : bucket === "month" ? "This long range shows one candle per month." : "") + (bucket !== "day" && (on.boll || on.rsi || on.macd) ? " Its indicators are still the daily ones, read at each candle's last day." : "");
  const panels = (on.rsi ? 1 : 0) + (on.macd ? 1 : 0);
  $("wrap").style.height = `calc(min(62vh, 600px) + ${comparing ? 0 : panels * 120}px)`; // extra panels mustn't squeeze the prices
}

// Moving and zooming
function clampView(a, b) {
  const n = rows.length, size = Math.max(Math.min(b - a, n), Math.min(10, n));
  a = Math.max(0, Math.min(a, n - size));
  view = [a, a + size]; $("reset").disabled = view[0] <= 0 && view[1] >= n;
}
function zoomAt(fraction, factor) { const size = view[1] - view[0], next = size * factor, a = view[0] + (size - next) * fraction; clampView(a, a + next); schedule(); }
const plotWidth = () => layout(canvas.getBoundingClientRect().width, canvas.getBoundingClientRect().height).plotW;
function setHover(ev) {
  const b = canvas.getBoundingClientRect(), px = ev.clientX - b.left, W = plotWidth();
  if (px < 0 || px > W) { hover = null; return; }
  const i = Math.floor(view[0] + px / W * (view[1] - view[0]));
  hover = {i: Math.max(0, Math.min(rows.length - 1, i)), y: ev.clientY - b.top};
}
canvas.addEventListener("pointerdown", ev => { canvas.setPointerCapture(ev.pointerId); drag = {x: ev.clientX, view: [...view]}; canvas.classList.add("dragging"); });
canvas.addEventListener("pointermove", ev => {
  if (drag) { const shift = (drag.x - ev.clientX) / plotWidth() * (drag.view[1] - drag.view[0]); clampView(drag.view[0] + shift, drag.view[1] + shift); }
  setHover(ev); schedule();
});
canvas.addEventListener("pointerup", () => { drag = null; canvas.classList.remove("dragging"); });
canvas.addEventListener("pointerleave", () => { if (!drag) { hover = null; schedule(); } });
canvas.addEventListener("wheel", ev => { ev.preventDefault(); const b = canvas.getBoundingClientRect(); zoomAt(Math.min(1, Math.max(0, (ev.clientX - b.left) / plotWidth())), ev.deltaY > 0 ? 1.15 : 1 / 1.15); }, {passive: false});
canvas.addEventListener("dblclick", () => { view = [0, rows.length]; syncControls(); schedule(); });
canvas.addEventListener("keydown", ev => {
  const size = view[1] - view[0], move = Math.max(1, size * .1);
  if (ev.key === "ArrowLeft") clampView(view[0] - move, view[1] - move);
  else if (ev.key === "ArrowRight") clampView(view[0] + move, view[1] + move);
  else if (ev.key === "+" || ev.key === "=") return zoomAt(.5, 1 / 1.2);
  else if (ev.key === "-") return zoomAt(.5, 1.2);
  else return;
  ev.preventDefault(); schedule();
});
$("reset").addEventListener("click", () => { view = [0, rows.length]; syncControls(); schedule(); });
$("tableBox").addEventListener("toggle", schedule);
new ResizeObserver(schedule).observe(canvas);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", schedule);

document.title = S.map(s => s.symbol).join(" vs ") + ", AMOG chart";
$("title").textContent = comparing ? S.map(s => s.symbol).join(" vs ") : `${main.name} (${main.symbol})`;
$("where").textContent = comparing ? "Compared in percent, starting from the first value on screen" : [main.exchange, main.currency].filter(Boolean).join(", ");
const yearRange = main.low52 && main.high52 && !comparing ? ` 52-week range: ${num(main.low52, dec(main.low52))} to ${num(main.high52, dec(main.high52))}.` : "";
$("foot").textContent = `Prices from Yahoo Finance's free feed as of ${P.made}, and they can be delayed. Run /chart again for fresh ones. Prices are adjusted for splits; dividends aren't counted.${yearRange} This shows past prices only and doesn't predict anything.`;
setRange(on.range);
</script></body></html>
"""


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(open_chart(" ".join(sys.argv[1:])))
