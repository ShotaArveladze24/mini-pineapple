#!/usr/bin/env python3
"""A web page for ohlcpattern (https://github.com/tempusoneps/ohlcpattern, MIT licence), a library that finds
candlestick patterns in OHLC price data, for Pineapple Hub.

    <venv>/bin/python serve.py <ohlcpattern checkout> [port]    (port 8006 by default; 127.0.0.1 only)

    /                  the page: load a CSV (or the bundled sample), see the chart with the patterns found
    /patterns          the library's cheat-sheet pictures of the patterns
    /img/<file>        one of those pictures
    /sample.csv        the last 2000 candles of the bundled sample, as an example of the file format
    /api/analyze       POST a CSV (or ?source=sample): candles and patterns as JSON
    /LICENSE           the library's licence

Every page has a top bar with 🍍 Hub (back to the apps page). When the checkout's .env has HUB_SECRET (the hub
writes it), only requests carrying it in X-Hub-Secret are answered. Needs pandas (install.sh makes the venv).
"""
import hmac
import html
import io
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8006
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402
from ohlcpattern.candlestick import CandlestickPatterns  # noqa: E402

IMG_DIR = (ROOT / "src" / "ohlcpattern" / "candlesticks").resolve()
SAMPLE = ROOT / "examples" / "VN30F1M_5minutes.csv"
MAX_UPLOAD = 8 * 1024 * 1024
MAX_CANDLES = 3000
KINDS = {"full": "All patterns", "reversal": "Reversal", "continue": "Continuation"}
DATE_COLUMNS = ("date", "datetime", "time", "timestamp", "open time", "open_time", "day")
WORK = threading.Semaphore(1)  # one analysis at a time: the Pi has few cores


# ---------------------------------------------------------------- access (HUB_SECRET from the hub)

_secret_cache = {"mtime": None, "value": ""}


def hub_secret() -> str:
    env = ROOT / ".env"
    try:
        mtime = env.stat().st_mtime
    except OSError:
        return ""
    if mtime != _secret_cache["mtime"]:
        value = ""
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, val = line.partition("=")
            if sep and key.strip() == "HUB_SECRET":
                value = val.strip().strip('"').strip("'")
        _secret_cache.update(mtime=mtime, value=value)
    return _secret_cache["value"]


# ---------------------------------------------------------------- analysis


def load_frame(raw: bytes) -> pd.DataFrame:
    try:
        df = pd.read_csv(io.BytesIO(raw), sep=None, engine="python")
    except Exception as e:  # pandas raises many kinds
        raise ValueError(f"This file could not be read as CSV ({e.__class__.__name__}).") from None
    cols = {str(c).strip().lower(): c for c in df.columns}
    missing = [n for n in ("open", "high", "low", "close") if n not in cols]
    if missing:
        raise ValueError("The file needs the columns Open, High, Low and Close (missing: "
                         + ", ".join(m.capitalize() for m in missing) + ").")
    out = pd.DataFrame({n.capitalize(): pd.to_numeric(df[cols[n]], errors="coerce")
                        for n in ("open", "high", "low", "close")})
    if "volume" in cols:
        out["Volume"] = pd.to_numeric(df[cols["volume"]], errors="coerce")
    date_col = next((cols[n] for n in DATE_COLUMNS if n in cols), None)
    if date_col is not None:
        dates = df[date_col]
        if pd.api.types.is_numeric_dtype(dates):  # epoch seconds or milliseconds (Binance exports)
            unit = "ms" if dates.dropna().abs().median() > 1e11 else "s"
            dates = pd.to_datetime(dates, unit=unit, errors="coerce").dt.strftime("%Y-%m-%d %H:%M")
        out["Date"] = dates.astype(str)
    else:
        out["Date"] = [str(i + 1) for i in range(len(out))]
    out = out.dropna(subset=["Open", "High", "Low", "Close"]).reset_index(drop=True)
    if len(out) < 6:
        raise ValueError("The file has fewer than 6 usable candles.")
    return out


def direction(name: str) -> str:
    if any(w in name for w in ("bullish", "rising", "morning", "bottom")):
        return "up"
    if any(w in name for w in ("bearish", "falling", "evening", "dark", "top")):
        return "down"
    return ""


def label(name: str) -> str:
    name = name[3:] if name.startswith("is_") else name
    return name.replace("_", " ").capitalize()


def analyze(raw: bytes, kind: str, last: int) -> dict:
    df = load_frame(raw)
    total = len(df)
    df = df.tail(last).reset_index(drop=True)
    finder = CandlestickPatterns(df[["Date", "Open", "High", "Low", "Close"]])
    finder._add(kind)
    with WORK:
        result = finder.pattern_modeling()
    candles, found, counts = [], [], {}
    for i, row in enumerate(result.itertuples(index=False)):
        candles.append([row.Date, float(row.Open), float(row.High), float(row.Low), float(row.Close),
                        str(row.candlestick or "")])
        names = [n.strip() for n in str(row.model or "").split(",") if n.strip()]
        if names:
            found.append([i, names])
            for n in names:
                counts[n] = counts.get(n, 0) + 1
    patterns = {n: {"label": label(n), "dir": direction(n), "count": c}
                for n, c in sorted(counts.items(), key=lambda kv: -kv[1])}
    return {"candles": candles, "found": found, "patterns": patterns, "total": total, "kind": kind}


def sample_bytes(rows: int | None = None) -> bytes:
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()
    if rows:
        lines = lines[:1] + lines[1:][-rows:]
    return ("\n".join(lines) + "\n").encode()


# ---------------------------------------------------------------- pages

CSS = """
*{box-sizing:border-box} html,body{margin:0;background:#0f1418;color:#e6e9ec;font:15px/1.45 system-ui,sans-serif}
.bar{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:8px;height:44px;padding:0 10px;
background:#0b0e11;border-bottom:1px solid #2c343b;font-weight:600;font-size:14px}
.bar a{color:#eee;text-decoration:none;padding:6px 12px;border-radius:16px;background:#26303a;white-space:nowrap}
.bar a.hub{background:#d97706;color:#fff} .bar a:hover{filter:brightness(1.15)} .bar a.on{background:#3b4a58}
.bar .t{color:#aab;margin-left:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}
main{max-width:1200px;margin:0 auto;padding:14px}
h1{font-size:20px;margin:6px 0 4px} p.lead{color:#9aa6b2;margin:0 0 14px}
.card{background:#151c22;border:1px solid #26313a;border-radius:12px;padding:12px;margin-bottom:14px}
form.ctl{display:flex;flex-wrap:wrap;gap:10px;align-items:end}
form.ctl label{display:flex;flex-direction:column;gap:4px;font-size:12px;color:#9aa6b2}
select,input[type=file],button{font:inherit;color:#e6e9ec;background:#1e272f;border:1px solid #33414d;
border-radius:8px;padding:7px 10px} button{cursor:pointer} button.go{background:#d97706;border-color:#d97706;
color:#fff;font-weight:600} button:disabled{opacity:.6;cursor:wait}
.hint{font-size:12px;color:#7d8a96;margin-top:8px} .hint a{color:#9cc4ff}
.err{color:#ff8a80;margin-top:8px;white-space:pre-wrap}
#chartbox{position:relative;height:440px;touch-action:none;user-select:none}
#chart{width:100%;height:100%;display:block;cursor:grab}
#tip{position:absolute;pointer-events:none;background:#0b0e11ee;border:1px solid #33414d;border-radius:8px;
padding:6px 8px;font-size:12px;display:none;max-width:260px;z-index:5}
.zoom{position:absolute;right:8px;top:8px;display:flex;gap:4px;z-index:4}
.zoom button{padding:3px 10px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 10px}
.chip{border-radius:14px;padding:3px 10px;font-size:13px;background:#1e272f;border:1px solid #33414d;cursor:pointer}
.chip.up{border-color:#1f9d55;color:#7ee2a8} .chip.down{border-color:#c53030;color:#ff9b9b}
.chip.off{opacity:.35} .chip b{font-weight:600;margin-left:4px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #222c34;vertical-align:top}
th{color:#9aa6b2;font-weight:600;position:sticky;top:0;background:#151c22}
tr.row{cursor:pointer} tr.row:hover{background:#1b242c} tr.sel{background:#26303a}
.tablebox{max-height:420px;overflow:auto}
.num{font-variant-numeric:tabular-nums}
.stats{display:flex;gap:16px;flex-wrap:wrap;color:#9aa6b2;font-size:13px;margin-bottom:6px}
.stats b{color:#e6e9ec}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px}
.gallery figure{margin:0;background:#151c22;border:1px solid #26313a;border-radius:12px;padding:8px}
.gallery img{width:100%;height:auto;border-radius:6px;background:#fff;display:block}
.gallery figcaption{font-size:13px;color:#9aa6b2;margin-top:6px}
"""


def bar(active: str) -> str:
    links = [("/", "Analyze"), ("/patterns", "Pattern guide")]
    tabs = "".join(f'<a href="{u}"{" class=on" if u == active else ""}>{t}</a>' for u, t in links)
    return ('<nav class="bar"><a class="hub" href="/hub" target="_top" '
            'title="Back to the apps page (Pineapple Hub)">🍍 Hub</a>'
            f'{tabs}<span class="t">🕯 OHLC Patterns</span></nav>')


def page(title: str, active: str, body: str, script: str = "") -> bytes:
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{html.escape(title)} · OHLC Patterns</title><style>{CSS}</style></head>
<body>{bar(active)}<main>{body}</main>{script}</body></html>""".encode()


INDEX_BODY = """
<h1>🕯 Candlestick patterns</h1>
<p class="lead">Load price data (a CSV file with Open, High, Low and Close columns) and see which candlestick
patterns the <a href="https://github.com/tempusoneps/ohlcpattern" style="color:#9cc4ff">ohlcpattern</a> library
finds: reversals like engulfing or morning star, continuations like gaps, necks or three methods.</p>
<div class="card">
<form class="ctl" id="f">
  <label>Data<select id="source"><option value="sample">Sample: VN30 futures, 5-minute candles</option>
    <option value="upload">My CSV file…</option></select></label>
  <label id="filebox" style="display:none">CSV file<input type="file" id="file" accept=".csv,text/csv,text/plain"></label>
  <label>Patterns<select id="kind"><option value="full">All patterns</option><option value="reversal">Reversal</option>
    <option value="continue">Continuation</option></select></label>
  <label>Last candles<select id="last"><option>200</option><option selected>500</option><option>1000</option>
    <option>2000</option><option>3000</option></select></label>
  <button class="go" id="go" type="submit">Find patterns</button>
</form>
<div class="hint">Columns are matched without regard to case; a Date/Time column is optional (Binance millisecond
timestamps work). Example file: <a href="/sample.csv" download>sample.csv</a>. Larger windows take a little longer
(about 3 seconds for 2000 candles on the Pi).</div>
<div class="err" id="err"></div>
</div>
<div id="out" style="display:none">
 <div class="card">
  <div class="stats" id="stats"></div>
  <div class="chips" id="chips"></div>
  <div id="chartbox"><canvas id="chart"></canvas><div id="tip"></div>
   <div class="zoom"><button type="button" data-z="1.4" title="Zoom in">+</button>
   <button type="button" data-z="0.7" title="Zoom out">−</button>
   <button type="button" data-z="0" title="Show everything">⤢</button></div></div>
  <div class="hint">Drag to move, wheel or +/− to zoom. ▲ bullish, ▼ bearish, ● neutral. Tap a row below to jump to it.</div>
 </div>
 <div class="card">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
   <b>Patterns found</b><button type="button" id="dl">⬇ Download CSV</button></div>
  <div class="tablebox"><table><thead><tr><th>#</th><th>Date</th><th>Open</th><th>High</th><th>Low</th>
   <th>Close</th><th>Patterns</th></tr></thead><tbody id="rows"></tbody></table></div>
 </div>
</div>
"""

INDEX_JS = r"""<script>
const $ = s => document.querySelector(s);
let D = null, off = {}, view = {start: 0, n: 100}, sel = -1, hover = -1;
$('#source').onchange = () => { $('#filebox').style.display = $('#source').value === 'upload' ? '' : 'none'; };
$('#f').onsubmit = async e => {
  e.preventDefault(); $('#err').textContent = '';
  const src = $('#source').value, q = `?kind=${$('#kind').value}&last=${$('#last').value}&source=${src}`;
  let body = null;
  if (src === 'upload') {
    const f = $('#file').files[0];
    if (!f) { $('#err').textContent = 'Choose a CSV file first.'; return; }
    if (f.size > 8 * 1024 * 1024) { $('#err').textContent = 'The file is larger than 8 MB: keep only the rows you need.'; return; }
    body = f;
  }
  $('#go').disabled = true; $('#go').textContent = 'Working…';
  try {
    const r = await fetch('/api/analyze' + q, {method: 'POST', body, headers: {'Content-Type': 'text/csv'}});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    D = j; off = {}; sel = -1; show();
  } catch (err) { $('#err').textContent = err.message; }
  finally { $('#go').disabled = false; $('#go').textContent = 'Find patterns'; }
};
const fmt = v => (Math.abs(v) >= 1000 ? v.toFixed(1) : Math.abs(v) >= 1 ? v.toFixed(2) : v.toPrecision(4));
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function active(names) { return names.filter(n => !off[n]); }
function show() {
  $('#out').style.display = '';
  const n = D.candles.length, hits = D.found.length;
  $('#stats').innerHTML = `<span>Candles analysed: <b>${n}</b>${D.total > n ? ` (last of ${D.total})` : ''}</span>
    <span>Candles with a pattern: <b>${hits}</b></span><span>Pattern types: <b>${Object.keys(D.patterns).length}</b></span>`;
  $('#chips').innerHTML = Object.entries(D.patterns).map(([k, p]) =>
    `<span class="chip ${p.dir} ${off[k] ? 'off' : ''}" data-k="${esc(k)}">${p.dir === 'up' ? '▲' : p.dir === 'down' ? '▼' : '●'}
     ${esc(p.label)}<b>${p.count}</b></span>`).join('') || '<span class="hint">No pattern found in this window.</span>';
  document.querySelectorAll('.chip').forEach(c => c.onclick = () => { off[c.dataset.k] = !off[c.dataset.k]; show(); });
  rows();
  view.n = Math.min(n, Math.max(40, Math.round($('#chartbox').clientWidth / 7)));
  view.start = n - view.n; draw();
}
function rows() {
  $('#rows').innerHTML = D.found.filter(([i, ns]) => active(ns).length).map(([i, ns]) => {
    const c = D.candles[i];
    return `<tr class="row ${i === sel ? 'sel' : ''}" data-i="${i}"><td>${i + 1}</td><td>${esc(c[0])}</td>
      <td class="num">${fmt(c[1])}</td><td class="num">${fmt(c[2])}</td><td class="num">${fmt(c[3])}</td>
      <td class="num">${fmt(c[4])}</td><td>${active(ns).map(k => `<span class="chip ${D.patterns[k].dir}"
      style="cursor:default">${esc(D.patterns[k].label)}</span>`).join(' ')}</td></tr>`;
  }).join('') || '<tr><td colspan="7" class="hint">Nothing to show.</td></tr>';
  document.querySelectorAll('tr.row').forEach(r => r.onclick = () => focusOn(+r.dataset.i));
}
function focusOn(i) {
  sel = i; const n = D.candles.length;
  view.start = Math.max(0, Math.min(n - view.n, i - view.n / 2)); draw(); rows();
  $('#chartbox').scrollIntoView({behavior: 'smooth', block: 'nearest'});
}
const cv = $('#chart'), box = $('#chartbox');
function draw() {
  if (!D) return;
  const dpr = window.devicePixelRatio || 1, W = box.clientWidth, H = box.clientHeight;
  cv.width = W * dpr; cv.height = H * dpr; const g = cv.getContext('2d'); g.scale(dpr, dpr);
  const n = D.candles.length, PR = 64, PB = 22, PT = 14, cw = (W - PR) / view.n;
  const s = Math.max(0, Math.floor(view.start)), e = Math.min(n, Math.ceil(view.start + view.n));
  let lo = Infinity, hi = -Infinity;
  for (let i = s; i < e; i++) { lo = Math.min(lo, D.candles[i][3]); hi = Math.max(hi, D.candles[i][2]); }
  if (!isFinite(lo)) return; const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const y = v => PT + (hi - v) / (hi - lo) * (H - PT - PB), x = i => (i - view.start + 0.5) * cw;
  g.fillStyle = '#0f1418'; g.fillRect(0, 0, W, H);
  g.font = '11px system-ui'; g.textBaseline = 'middle';
  for (let k = 0; k <= 5; k++) {
    const v = lo + (hi - lo) * k / 5, yy = y(v);
    g.strokeStyle = '#1e272f'; g.beginPath(); g.moveTo(0, yy); g.lineTo(W - PR, yy); g.stroke();
    g.fillStyle = '#7d8a96'; g.fillText(fmt(v), W - PR + 6, yy);
  }
  const hit = {}; D.found.forEach(([i, ns]) => { const a = active(ns); if (a.length) hit[i] = a; });
  const step = Math.max(1, Math.ceil(90 / cw)); g.fillStyle = '#7d8a96'; g.textAlign = 'center';
  for (let i = s; i < e; i += step) { const d = String(D.candles[i][0]); g.fillText(d.length > 16 ? d.slice(5, 16) : d, x(i), H - 9); }
  g.textAlign = 'left';
  for (let i = s; i < e; i++) {
    const [, o, h, l, c] = D.candles[i], xx = x(i), up = c >= o;
    if (i === sel || i === hover) { g.fillStyle = i === sel ? '#26303a' : '#1b242c'; g.fillRect(xx - cw / 2, PT, cw, H - PT - PB); }
    g.strokeStyle = g.fillStyle = up ? '#26a69a' : '#ef5350';
    g.beginPath(); g.moveTo(xx, y(h)); g.lineTo(xx, y(l)); g.stroke();
    const bw = Math.max(1, cw * 0.7), top = y(Math.max(o, c)), bh = Math.max(1, y(Math.min(o, c)) - top);
    g.fillRect(xx - bw / 2, top, bw, bh);
    if (hit[i]) {
      const dirs = hit[i].map(k => D.patterns[k].dir), m = Math.max(4, Math.min(7, cw * 0.45));
      if (dirs.includes('up')) { const yy = y(l) + 6; g.fillStyle = '#3ddc84';
        g.beginPath(); g.moveTo(xx, yy); g.lineTo(xx - m, yy + m * 1.6); g.lineTo(xx + m, yy + m * 1.6); g.fill(); }
      if (dirs.includes('down')) { const yy = y(h) - 6; g.fillStyle = '#ff6b6b';
        g.beginPath(); g.moveTo(xx, yy); g.lineTo(xx - m, yy - m * 1.6); g.lineTo(xx + m, yy - m * 1.6); g.fill(); }
      if (dirs.includes('')) { g.fillStyle = '#f6c344'; g.beginPath(); g.arc(xx, y(h) - 8, m * 0.7, 0, 7); g.fill(); }
    }
  }
  g.fillStyle = '#0f1418'; g.fillRect(W - PR, 0, PR, H - PB);
  for (let k = 0; k <= 5; k++) { const v = lo + (hi - lo) * k / 5; g.fillStyle = '#7d8a96'; g.fillText(fmt(v), W - PR + 6, y(v)); }
  draw.idx = px => Math.floor(view.start + px / cw);
}
function clampView() { const n = D.candles.length; view.n = Math.max(15, Math.min(n, view.n));
  view.start = Math.max(0, Math.min(n - view.n, view.start)); }
function zoom(f, px) {
  if (!D) return; const W = box.clientWidth - 64, at = view.start + (px ?? W / 2) / W * view.n;
  if (f === 0) { view.n = D.candles.length; view.start = 0; }
  else { view.n = view.n / f; clampView(); view.start = at - (px ?? W / 2) / W * view.n; }
  clampView(); draw();
}
document.querySelectorAll('.zoom button').forEach(b => b.onclick = () => zoom(+b.dataset.z));
box.addEventListener('wheel', e => { if (!D) return; e.preventDefault();
  zoom(e.deltaY < 0 ? 1.15 : 1 / 1.15, e.offsetX); }, {passive: false});
let drag = null;
cv.addEventListener('pointerdown', e => { if (!D) return; drag = {x: e.clientX, s: view.start, moved: false};
  cv.setPointerCapture(e.pointerId); cv.style.cursor = 'grabbing'; });
cv.addEventListener('pointerup', e => { if (drag && !drag.moved) { const i = draw.idx(e.offsetX);
  if (D.found.some(([k]) => k === i)) { sel = i; rows(); draw(); } } drag = null; cv.style.cursor = 'grab'; });
cv.addEventListener('pointermove', e => {
  if (!D) return;
  if (drag) { const W = box.clientWidth - 64, dx = e.clientX - drag.x; if (Math.abs(dx) > 3) drag.moved = true;
    view.start = drag.s - dx / W * view.n; clampView(); }
  const i = draw.idx(e.offsetX), tip = $('#tip');
  hover = i >= 0 && i < D.candles.length ? i : -1; draw();
  if (hover < 0 || drag) { tip.style.display = 'none'; return; }
  const c = D.candles[i], ps = (D.found.find(([k]) => k === i) || [0, []])[1].filter(k => !off[k]);
  tip.innerHTML = `<b>${esc(c[0])}</b><br>O ${fmt(c[1])} · H ${fmt(c[2])}<br>L ${fmt(c[3])} · C ${fmt(c[4])}` +
    (c[5] ? `<br>Candle: ${esc(c[5].replace(/_/g, ' '))}` : '') +
    (ps.length ? '<br>' + ps.map(k => `<span style="color:${D.patterns[k].dir === 'up' ? '#7ee2a8' :
      D.patterns[k].dir === 'down' ? '#ff9b9b' : '#f6c344'}">${esc(D.patterns[k].label)}</span>`).join('<br>') : '');
  tip.style.display = 'block';
  const left = Math.min(e.offsetX + 14, box.clientWidth - tip.offsetWidth - 4);
  tip.style.left = left + 'px'; tip.style.top = Math.max(4, e.offsetY - tip.offsetHeight - 10) + 'px';
});
cv.addEventListener('pointerleave', () => { hover = -1; $('#tip').style.display = 'none'; if (D) draw(); });
window.addEventListener('resize', () => D && draw());
$('#dl').onclick = () => {
  const lines = ['Index,Date,Open,High,Low,Close,Candle,Patterns'];
  D.found.forEach(([i, ns]) => { const c = D.candles[i], a = active(ns); if (!a.length) return;
    lines.push([i + 1, '"' + c[0] + '"', c[1], c[2], c[3], c[4], c[5], '"' + a.join('; ') + '"'].join(',')); });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([lines.join('\n') + '\n'], {type: 'text/csv'}));
  a.download = 'patterns.csv'; a.click(); URL.revokeObjectURL(a.href);
};
</script>"""


def gallery() -> bytes:
    figures = []
    for p in sorted(IMG_DIR.rglob("*")):
        if p.suffix.lower() not in (".png", ".jpg", ".jpeg") or not p.is_file():
            continue
        rel = p.relative_to(IMG_DIR).as_posix()
        name = p.stem.replace("-", " ").replace("_", " ")
        group = p.parent.name if p.parent != IMG_DIR else "overview"
        figures.append((group != "overview", group, name, rel))
    body = ['<h1>📚 Pattern guide</h1><p class="lead">The cheat sheets that come with the ohlcpattern library. '
            'Tap a picture to open it full size.</p><div class="gallery">']
    for _, group, name, rel in sorted(figures):
        url = "/img/" + quote(rel)
        body.append(f'<figure><a href="{url}" target="_blank"><img src="{url}" loading="lazy" '
                    f'alt="{html.escape(name)}"></a><figcaption>{html.escape(name.capitalize())} '
                    f'· {html.escape(group)}</figcaption></figure>')
    body.append('</div><p class="hint">Library: <a href="https://github.com/tempusoneps/ohlcpattern">'
                'tempusoneps/ohlcpattern</a>, MIT licence (<a href="/LICENSE">text</a>).</p>')
    return page("Pattern guide", "/patterns", "".join(body))


# ---------------------------------------------------------------- server

class Handler(BaseHTTPRequestHandler):
    server_version = "ohlcpattern-hub"

    def log_message(self, fmt, *args):  # quiet: the journal only needs errors
        pass

    def allowed(self) -> bool:
        secret = hub_secret()
        if not secret or hmac.compare_digest(self.headers.get("X-Hub-Secret", ""), secret):
            return True
        self.send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8", {"X-Hub-Required": "1"})
        return False

    def send(self, code: int, body: bytes, ctype: str, extra: dict | None = None, cache: bool = False):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, code: int, data: dict):
        self.send(code, json.dumps(data, separators=(",", ":")).encode(), "application/json")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.allowed():
            return
        path = unquote(urlsplit(self.path).path)
        if path in ("/", "/index.html"):
            return self.send(200, page("Analyze", "/", INDEX_BODY, INDEX_JS), "text/html; charset=utf-8")
        if path == "/patterns":
            return self.send(200, gallery(), "text/html; charset=utf-8")
        if path == "/sample.csv":
            return self.send(200, sample_bytes(2000), "text/csv; charset=utf-8",
                             {"Content-Disposition": 'attachment; filename="sample.csv"'}, cache=True)
        if path == "/LICENSE":
            return self.send(200, (ROOT / "LICENSE").read_bytes(), "text/plain; charset=utf-8", cache=True)
        if path.startswith("/img/"):
            rel = path[5:]
            target = (IMG_DIR / rel).resolve()
            if (re.fullmatch(r"[\w\-./ ]+\.(png|jpe?g)", rel, re.I) and IMG_DIR in target.parents
                    and target.is_file()):
                ctype = "image/png" if target.suffix.lower() == ".png" else "image/jpeg"
                return self.send(200, target.read_bytes(), ctype, cache=True)
        self.send(404, b"Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if not self.allowed():
            return
        url = urlsplit(self.path)
        if url.path != "/api/analyze":
            return self.send(404, b"Not found", "text/plain; charset=utf-8")
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        kind = q.get("kind", "full") if q.get("kind") in KINDS else "full"
        try:
            last = max(20, min(MAX_CANDLES, int(q.get("last", "500"))))
        except ValueError:
            last = 500
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_UPLOAD:
            return self.send_json(413, {"error": "The file is larger than 8 MB."})
        raw = self.rfile.read(size) if size else b""
        if q.get("source") == "sample":
            raw = sample_bytes(MAX_CANDLES)
        if not raw.strip():
            return self.send_json(400, {"error": "The file is empty."})
        try:
            return self.send_json(200, analyze(raw, kind, last))
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except Exception as e:  # a bug in the library on odd data: say so instead of a dead page
            print(f"analyze failed: {e!r}", file=sys.stderr, flush=True)
            return self.send_json(500, {"error": f"The analysis failed ({e.__class__.__name__})."})


def main():
    if not (ROOT / "src" / "ohlcpattern" / "candlestick.py").is_file():
        sys.exit(f"{ROOT} is not an ohlcpattern checkout (src/ohlcpattern/candlestick.py is missing).")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"OHLC Patterns on http://127.0.0.1:{PORT} (library in {ROOT})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
