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

import bot
import simulator as sim

COLORS = {"main": 1, "cautious": 2, "news": 3, "trend": 4}  # fixed, so a portfolio keeps its color


def page_path():
    return sim.sim_dir() / "dashboard.html"


def random_band(holdings, cash_share, dates, start, bars, count=2000, seed=7):
    """The range holding the middle 90% of random portfolios on each date: [[date, low %, high %], ...]."""
    usable = [s for s in sim.UNIVERSE if sim.price(bars, s, start)]
    if not usable or not dates:
        return []
    rng = np.random.default_rng(seed)
    size = min(max(int(round(holdings)), 1), len(usable))
    picks = np.argsort(rng.random((count, len(usable))), axis=1)[:, :size]
    band = []
    for day in dates:
        changes = np.array([(sim.price(bars, s, day) or sim.price(bars, s, start)) / sim.price(bars, s, start) - 1 for s in usable])
        outcomes = changes[picks].mean(axis=1) * (1 - cash_share) * 100
        band.append([day, float(np.percentile(outcomes, 5)), float(np.percentile(outcomes, 95))])
    return band


def build_data(state, bars, now=None):
    """Everything the page shows. All the numbers come from code; the only model text is reasons and summaries."""
    now = now or datetime.now(sim.NY)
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
        beat = sim.random_percentile(gain, np.mean([r[2] for r in days]), np.mean([r[3] for r in days]), start, days[-1][0], bars) if days else None
        holdings = [
            {"symbol": s, "dollars": n * p["last_price"].get(s, 0), "percent": n * p["last_price"].get(s, 0) / value * 100}
            for s, n in p["shares"].items()
        ]
        own = [f for f in fills if f.get("portfolio") == name]
        what_ifs = []
        for horizon in sim.WHAT_IF_DAYS:
            rows = sim.what_if(own, bars, horizon)
            if rows:
                what_ifs.append({
                    "days": horizon, "count": len(rows), "beat_no_trade": sum(r["actual"] > r["no_trade"] for r in rows),
                    "average": float(np.mean([r["actual"] - r["no_trade"] for r in rows])),
                    "against_opposite": float(np.mean([r["actual"] - r["opposite"] for r in rows])),
                })
        portfolios.append({
            "name": name, "label": sim.STRATEGIES[name]["style"].split(":")[0], "color": COLORS[name], "value": value,
            "gain": gain * 100, "versus": (gain - market) * 100 if market is not None else None, "beat": beat,
            "series": [[r[0], (r[1] / sim.START_CASH - 1) * 100] for r in days],
            "holdings": sorted(holdings, key=lambda h: -h["dollars"]), "cash": p["cash"] / value * 100 if value else 100,
            "pending": sum(len(b["orders"]) for b in p["pending"]), "missed": p["missed_decisions"],
            "stop": market is not None and (gain - market) * 100 <= -sim.STOP_RULE_POINTS,
            "what_if": what_ifs, "confidence": sim.confidence_record(own, bars, sim.WHAT_IF_DAYS[-1]),
        })
    dates = [r[0] for r in state["portfolios"]["main"]["equity"]]
    main = state["portfolios"]["main"]["equity"]
    held = np.mean([r[2] for r in main]) if main else 8
    cash = np.mean([r[3] for r in main]) if main else 0
    return {
        "generated": now.strftime("%A %B %d, %Y at %H:%M") + " New York time", "started": state["started"], "start_cash": sim.START_CASH,
        "benchmark": sim.BENCHMARK, "stop_points": sim.STOP_RULE_POINTS, "random_count": sim.RANDOM_PORTFOLIOS,
        "portfolios": portfolios,
        "market": [[d, (sim.price(bars, sim.BENCHMARK, d) / market_start - 1) * 100] for d in dates if market_start and sim.price(bars, sim.BENCHMARK, d)],
        "band": random_band(held, cash, dates, start, bars),
        "decisions": [
            {k: d.get(k) for k in ("portfolio", "session", "summary", "orders", "refused", "flags", "news")} for d in decisions[-60:]
        ][::-1],
        "lessons": [l for l in sim.load_lessons() if l["status"] != "rejected"][::-1],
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


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="300">
<title>AMOG practice portfolios</title>
<style>
:root{color-scheme:light;--surface:#fcfcfb;--panel:#f3f2ee;--line:#e2e0d9;--text:#0b0b0b;--text2:#52514e;--muted:#6f6e69;
 --s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--s4:#eda100;--band:rgba(82,81,78,.14);--critical:#b3261e;--warn:#8a5a00}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#1a1a19;--panel:#252523;--line:#3a3a37;--text:#f0efec;--text2:#c3c2b7;--muted:#9c9b92;
 --s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#c98500;--band:rgba(195,194,183,.16);--critical:#f2857f;--warn:#e0b050}}
*{box-sizing:border-box}
body{margin:0;background:var(--surface);color:var(--text);font:14px/1.45 "Segoe UI",system-ui,sans-serif}
main{max-width:1180px;margin:auto;padding:24px 20px 56px}
h1{font-size:24px;margin:0 0 2px}h2{font-size:17px;margin:32px 0 2px}
.sub{color:var(--text2);margin:0 0 12px}.small{color:var(--muted);font-size:12.5px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:16px}
.tile,.panel{background:var(--panel);border-radius:10px;padding:14px 16px}
.tile .who{display:flex;align-items:center;gap:8px;font-weight:600}
.dot{width:10px;height:10px;border-radius:50%;flex:none}
.tile .big{font-size:28px;font-weight:600;margin:6px 0 0;font-variant-numeric:tabular-nums}
.tile .row{color:var(--text2);font-variant-numeric:tabular-nums}
.alert{color:var(--critical);font-weight:600;margin-top:6px}
.chart{position:relative;margin-top:8px}.chart svg{display:block;width:100%;height:auto;overflow:visible}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;margin-top:8px;color:var(--text2)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.swatch{width:18px;height:0;border-top:2px solid}.swatch.dash{border-top-style:dashed}.swatch.area{height:10px;border:0;background:var(--band)}
#tip{position:fixed;display:none;pointer-events:none;z-index:9;background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:8px 10px;
 box-shadow:0 4px 16px rgba(0,0,0,.18);font-variant-numeric:tabular-nums;min-width:170px}
#tip .t{display:flex;justify-content:space-between;gap:14px}#tip b{font-weight:600}
.grid4{display:grid;grid-template-columns:repeat(auto-fit,minmax(255px,1fr));gap:12px;margin-top:10px}
.bar{display:grid;grid-template-columns:58px 1fr 46px;gap:8px;align-items:center;margin:5px 0;font-variant-numeric:tabular-nums}
.track{height:8px;background:var(--line);border-radius:4px;overflow:hidden}.fill{height:100%;border-radius:0 4px 4px 0}
.num{text-align:right;color:var(--text2)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}th{color:var(--text2);font-weight:600}
.scroll{overflow-x:auto}details{margin-top:10px}summary{cursor:pointer;color:var(--text2)}
select{font:inherit;padding:5px 8px;background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:6px}
.decision{border-top:1px solid var(--line);padding:12px 2px}.decision .top{display:flex;gap:8px;align-items:center;font-weight:600;flex-wrap:wrap}
.order{margin:6px 0 0 18px}.order b{font-variant-numeric:tabular-nums}
.flag{color:var(--warn);margin:4px 0 0 18px}a{color:inherit}
.lesson{border-top:1px solid var(--line);padding:10px 2px}.tag{font-size:12px;border:1px solid var(--line);border-radius:10px;padding:1px 8px;color:var(--text2);font-weight:400}
.empty{color:var(--text2);background:var(--panel);border-radius:10px;padding:18px;margin-top:8px}
</style></head><body><main>
<h1>AMOG practice portfolios</h1>
<p class="sub" id="meta"></p>
<div class="tiles" id="tiles"></div>
<h2>Performance over time</h2>
<p class="sub" id="perf-note"></p>
<div id="perf"></div>
<h2>What each one holds</h2>
<div class="grid4" id="holdings"></div>
<h2>"What if" branches</h2>
<p class="sub">Did each batch of trades do better than leaving the portfolio alone, or than doing the opposite? Each batch is checked after 5 and 21 trading days.</p>
<div id="whatif"></div>
<h2>Does its confidence mean anything?</h2>
<p class="sub">Orders that did better than the market after 21 trading days (a sell counts as right if the stock did worse). A coin flip gets about 50%. Very small counts mean very little.</p>
<div id="confidence"></div>
<h2>Lessons</h2>
<p class="sub">Drafted monthly from each portfolio's results. Nothing changes its decisions until you approve it, by typing <b>/lessons</b> in AMOG.</p>
<div id="lessons"></div>
<h2>Decisions and reasons</h2>
<p class="sub"><label>Show <select id="pick"><option value="">all portfolios</option></select></label></p>
<div id="decisions"></div>
<p class="small" style="margin-top:28px">Fake money on real prices. Dividends aren't counted, for the portfolios or for the benchmark, and real fills could differ. A short test is mostly luck, and none of this shows it's ready for real money or is financial advice.</p>
</main><div id="tip" role="status"></div>
<script id="payload" type="application/json">__DATA__</script>
<script>
"use strict";
const D = JSON.parse(document.getElementById("payload").textContent);
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(props)) { if (k === "style") e.style.cssText = v; else if (k === "class") e.className = v; else e[k] = v; } for (const k of kids) if (k != null) e.append(k); return e; };
const svg = (tag, attrs = {}) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); return e; };
const pct = v => v == null ? "n/a" : (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(1) + "%";
const pts = v => v == null ? "n/a" : (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(1) + " points";
const money = v => (v < 0 ? "−$" : "$") + Math.abs(v).toLocaleString("en-US", {maximumFractionDigits: 0});
const signedMoney = v => (v >= 0 ? "+" : "") + money(v);
const color = n => `var(--s${n})`;
const name = p => p.label + (p.label.toLowerCase() === p.name ? "" : ` (${p.name})`);
const byName = Object.fromEntries(D.portfolios.map(p => [p.name, p]));
const tip = $("tip");
function showTip(x, y, node) { tip.replaceChildren(node); tip.style.display = "block"; const r = tip.getBoundingClientRect(); tip.style.left = Math.min(x + 14, innerWidth - r.width - 8) + "px"; tip.style.top = Math.min(y + 14, innerHeight - r.height - 8) + "px"; }
const hideTip = () => { tip.style.display = "none"; };

$("meta").textContent = `Started ${D.started} with ${money(D.start_cash)} each in fake money. Updated ${D.generated}.`;

for (const p of D.portfolios) {
  const t = el("div", {class: "tile"}, el("div", {class: "who"}, el("span", {class: "dot", style: `background:${color(p.color)}`}), name(p)),
    el("div", {class: "big"}, money(p.value)), el("div", {class: "row"}, `${pct(p.gain)} overall`),
    el("div", {class: "row"}, `${pts(p.versus)} against ${D.benchmark}`),
    el("div", {class: "row"}, p.beat == null ? "No random comparison yet" : `Beat ${p.beat.toFixed(0)}% of ${D.random_count.toLocaleString("en-US")} random portfolios`));
  if (p.pending) t.append(el("div", {class: "small"}, `${p.pending} order(s) waiting for the next open`));
  if (p.missed) t.append(el("div", {class: "small"}, `${p.missed} decision(s) missed while the PC was off`));
  if (p.stop) t.append(el("div", {class: "alert"}, `⚠ Stop rule: ${D.stop_points}+ points behind ${D.benchmark}`));
  $("tiles").append(t);
}

function perfChart() {
  const lines = D.portfolios.filter(p => p.series.length);
  const box = $("perf");
  if (!lines.length) { box.append(el("div", {class: "empty"}, "No closing values yet. The first point appears after the first full trading day.")); $("perf-note").textContent = ""; return; }
  $("perf-note").textContent = `Percent gained or lost since the start. The dashed line is ${D.benchmark}, the fund that tracks the S&P 500. The shaded area is where the middle 90% of random portfolios ended up, so a line inside it could easily be luck.`;
  const dates = [...new Set([...D.market.map(r => r[0]), ...lines.flatMap(p => p.series.map(r => r[0]))])].sort();
  const index = Object.fromEntries(dates.map((d, i) => [d, i]));
  const W = 1140, H = 420, L = 56, R = 150, T = 14, B = 34;
  const values = [0, ...lines.flatMap(p => p.series.map(r => r[1])), ...D.market.map(r => r[1]), ...D.band.flatMap(r => [r[1], r[2]])];
  let lo = Math.min(...values), hi = Math.max(...values);
  const spread = Math.max(hi - lo, 1); lo -= spread * .08; hi += spread * .08;
  const X = i => L + (dates.length > 1 ? i / (dates.length - 1) : .5) * (W - L - R);
  const Y = v => T + (hi - v) / (hi - lo) * (H - T - B);
  const s = svg("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Portfolio returns over time"});
  const step = [.5, 1, 2, 5, 10, 20, 50, 100].find(v => (hi - lo) / v <= 6) || 200;
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) {
    s.append(svg("line", {x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: "var(--line)", "stroke-width": Math.abs(v) < 1e-9 ? 2 : 1}));
    const t = svg("text", {x: L - 8, y: Y(v) + 4, "text-anchor": "end", fill: "var(--text2)", "font-size": 12}); t.textContent = (v > 0 ? "+" : "") + v.toFixed(step < 1 ? 1 : 0) + "%"; s.append(t);
  }
  const ticks = Math.min(6, dates.length);
  for (let n = 0; n < ticks; n++) {
    const i = ticks > 1 ? Math.round(n * (dates.length - 1) / (ticks - 1)) : 0;
    const t = svg("text", {x: X(i), y: H - 10, "text-anchor": n === 0 && ticks > 1 ? "start" : n === ticks - 1 && ticks > 1 ? "end" : "middle", fill: "var(--text2)", "font-size": 12}); t.textContent = new Date(dates[i] + "T12:00").toLocaleDateString("en-US", {month: "short", day: "numeric"}); s.append(t);
  }
  if (D.band.length > 1) {
    const up = D.band.map(r => `${X(index[r[0]])},${Y(r[2])}`), down = D.band.map(r => `${X(index[r[0]])},${Y(r[1])}`).reverse();
    s.append(svg("polygon", {points: [...up, ...down].join(" "), fill: "var(--band)"}));
  }
  const path = r => r.map(v => `${X(index[v[0]])},${Y(v[1])}`).join(" ");
  if (D.market.length > 1) s.append(svg("polyline", {points: path(D.market), fill: "none", stroke: "var(--text2)", "stroke-width": 2, "stroke-dasharray": "6 5"}));
  for (const p of lines) {
    if (p.series.length > 1) s.append(svg("polyline", {points: path(p.series), fill: "none", stroke: color(p.color), "stroke-width": 2, "stroke-linejoin": "round"}));
    else s.append(svg("circle", {cx: X(index[p.series[0][0]]), cy: Y(p.series[0][1]), r: 5, fill: color(p.color), stroke: "var(--surface)", "stroke-width": 2}));
  }
  // Direct labels at the line ends, pushed apart so they can't overlap.
  const ends = lines.map(p => ({text: p.name, value: p.series.at(-1)[1], x: X(index[p.series.at(-1)[0]])}));
  if (D.market.length) ends.push({text: D.benchmark, value: D.market.at(-1)[1], x: X(index[D.market.at(-1)[0]])});
  ends.sort((a, b) => b.value - a.value);
  let last = -Infinity;
  for (const e of ends) { const y = Math.max(Y(e.value) + 4, last + 17); last = y; const t = svg("text", {x: e.x + 10, y, fill: "var(--text)", "font-size": 13}); t.textContent = `${e.text} ${pct(e.value)}`; s.append(t); }
  const cross = svg("line", {y1: T, y2: H - B, stroke: "var(--text2)", "stroke-width": 1, visibility: "hidden"}); s.append(cross);
  const hit = svg("rect", {x: L, y: T, width: W - L - R, height: H - T - B, fill: "transparent"}); s.append(hit);
  hit.addEventListener("pointermove", ev => {
    const r = s.getBoundingClientRect(); const px = (ev.clientX - r.left) / r.width * W;
    const i = dates.length > 1 ? Math.max(0, Math.min(dates.length - 1, Math.round((px - L) / (W - L - R) * (dates.length - 1)))) : 0;
    const d = dates[i]; cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
    const rows = lines.map(p => [p.name, p.series.find(v => v[0] === d)?.[1], p.color]).filter(r => r[1] != null).sort((a, b) => b[1] - a[1]);
    const out = el("div", {}, el("b", {}, new Date(d + "T12:00").toLocaleDateString("en-US", {year: "numeric", month: "short", day: "numeric"})));
    for (const [n, v, c] of rows) out.append(el("div", {class: "t"}, el("span", {}, el("span", {class: "dot", style: `display:inline-block;margin-right:6px;background:${color(c)}`}), n), el("span", {}, pct(v))));
    const m = D.market.find(v => v[0] === d); if (m) out.append(el("div", {class: "t"}, el("span", {}, D.benchmark), el("span", {}, pct(m[1]))));
    const b = D.band.find(v => v[0] === d); if (b) out.append(el("div", {class: "t small"}, el("span", {}, "Random, middle 90%"), el("span", {}, `${pct(b[1])} to ${pct(b[2])}`)));
    showTip(ev.clientX, ev.clientY, out);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  const legend = el("div", {class: "legend"});
  for (const p of lines) legend.append(el("span", {}, el("span", {class: "swatch", style: `border-color:${color(p.color)}`}), name(p)));
  legend.append(el("span", {}, el("span", {class: "swatch dash", style: "border-color:var(--text2)"}), `${D.benchmark} (the market)`));
  if (D.band.length > 1) legend.append(el("span", {}, el("span", {class: "swatch area"}), "Middle 90% of random portfolios"));
  const table = el("table");
  table.append(el("tr", {}, el("th", {}, "Date"), ...lines.map(p => el("th", {}, p.name)), el("th", {}, D.benchmark)));
  for (const d of dates.slice().reverse()) table.append(el("tr", {}, el("td", {}, d), ...lines.map(p => el("td", {}, pct(p.series.find(v => v[0] === d)?.[1]))), el("td", {}, pct(D.market.find(v => v[0] === d)?.[1]))));
  box.append(el("div", {class: "chart"}, s), legend, el("details", {}, el("summary", {}, "See these numbers as a table"), el("div", {class: "scroll"}, table)));
}
perfChart();

for (const p of D.portfolios) {
  const card = el("div", {class: "panel"}, el("div", {class: "who", style: "display:flex;gap:8px;align-items:center;font-weight:600;margin-bottom:6px"}, el("span", {class: "dot", style: `background:${color(p.color)}`}), name(p)));
  const scale = Math.max(25, p.cash, ...p.holdings.map(h => h.percent));
  const row = (label, share, dollars, fill) => { const r = el("div", {class: "bar"}, el("span", {}, label), el("div", {class: "track"}, el("div", {class: "fill", style: `width:${share / scale * 100}%;background:${fill}`})), el("span", {class: "num"}, share.toFixed(1) + "%")); r.addEventListener("pointermove", ev => showTip(ev.clientX, ev.clientY, el("div", {}, el("b", {}, label), el("div", {}, `${money(dollars)}, ${share.toFixed(1)}% of the portfolio`)))); r.addEventListener("pointerleave", hideTip); return r; };
  for (const h of p.holdings) card.append(row(h.symbol, h.percent, h.dollars, color(p.color)));
  card.append(row("Cash", p.cash, p.cash / 100 * p.value, "var(--text2)"));
  if (!p.holdings.length) card.append(el("div", {class: "small"}, p.pending ? "Its first orders fill at the next open." : "Holding only cash so far."));
  $("holdings").append(card);
}

const fillTable = (box, head, rows, empty) => { if (!rows.length) { box.append(el("div", {class: "empty"}, empty)); return; } const t = el("table"); t.append(el("tr", {}, ...head.map(h => el("th", {}, h)))); for (const r of rows) t.append(el("tr", {}, ...r.map(c => el("td", {}, c)))); box.append(el("div", {class: "scroll"}, t)); };
fillTable($("whatif"), ["Portfolio", "After", "Batches of trades", "Beat not trading", "Average against not trading", "Average against the opposite"],
  D.portfolios.flatMap(p => p.what_if.map(w => [p.name, `${w.days} trading days`, String(w.count), `${w.beat_no_trade} of ${w.count}`, signedMoney(w.average), signedMoney(w.against_opposite)])),
  "Nothing to compare yet. The first results appear 5 trading days after the first trades.");
fillTable($("confidence"), ["Portfolio", "Confidence", "Right", "Share right"],
  D.portfolios.flatMap(p => ["high", "medium", "low"].filter(l => p.confidence[l]).map(l => [p.name, l, `${p.confidence[l][0]} of ${p.confidence[l][1]}`, `${(p.confidence[l][0] / p.confidence[l][1] * 100).toFixed(0)}%`])),
  "Nothing to score yet. The first results appear 21 trading days after the first trades.");

const lessons = $("lessons");
if (!D.lessons.length) lessons.append(el("div", {class: "empty"}, "No lessons yet. The first draft comes after a month, if a portfolio has enough finished trades to learn from."));
for (const l of D.lessons) lessons.append(el("div", {class: "lesson"}, el("div", {}, el("span", {class: "tag"}, l.status === "approved" ? "✓ Approved" : "Waiting for you"), " ", el("b", {}, `${l.portfolio}, #${l.id}: `), l.text), el("div", {class: "small"}, `Evidence: ${l.evidence}`)));

const pick = $("pick");
for (const p of D.portfolios) pick.append(el("option", {value: p.name}, name(p)));
function drawDecisions() {
  const box = $("decisions"); box.replaceChildren();
  const rows = D.decisions.filter(d => !pick.value || d.portfolio === pick.value);
  if (!rows.length) { box.append(el("div", {class: "empty"}, "No decisions yet.")); return; }
  for (const d of rows) {
    const p = byName[d.portfolio];
    const card = el("div", {class: "decision"}, el("div", {class: "top"}, el("span", {class: "dot", style: `background:${color(p ? p.color : 1)}`}), `${d.portfolio}, after the ${d.session} close`, d.orders.length ? null : el("span", {class: "tag"}, "No trades")), el("div", {}, d.summary || ""));
    for (const o of d.orders) {
      const line = el("div", {class: "order"}, el("b", {}, `${o.symbol} to ${o.target}%`), ` (${o.confidence} confidence, `);
      const cited = /news/i.test(o.source) ? (o.source.match(/\d+/g) || []).map(n => d.news?.[+n - 1]).filter(Boolean) : [];
      if (cited.length) cited.forEach((s, i) => { const safe = /^https?:\/\//i.test(s.link || ""); line.append(i ? ", " : "", safe ? el("a", {href: s.link, target: "_blank", rel: "noopener noreferrer"}, s.title) : s.title); });
      else line.append(o.source);
      line.append(`): ${o.reason}`);
      card.append(line);
    }
    for (const r of d.refused || []) card.append(el("div", {class: "flag"}, `⚠ Refused: ${r}`));
    for (const f of d.flags || []) card.append(el("div", {class: "flag"}, `⚠ Flagged: ${f}`));
    box.append(card);
  }
}
pick.addEventListener("change", drawDecisions);
drawDecisions();
</script></body></html>
"""


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(open_page())
