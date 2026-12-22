"""Brew viewer: every recording (JSONL from `coffee record`) in one self-contained HTML page.

Two panels share the time axis: weight (g) on top, flow (g/s) below. Labelled
events (`label` lines appended after the brew) are drawn as bands or lines with
their names; `mark` lines (Enter during recording) as dashed lines. Drag to zoom,
double-click to reset, hover for values. A selector (and the left/right arrow keys)
switches between recordings: all `*.jsonl` under the same `recordings/` folder are
embedded. Recordings made with `--machine` also get a machine strip above the weight: heat-up,
pre-infusion, pause and pump (inferred backwards from the end of `brewing` and the machine
settings), and a dashed line at the pump stop through both panels. No dependencies: the page carries its data and script and works offline.
"""
from __future__ import annotations

import json
import tempfile
import webbrowser
from pathlib import Path


def load(path: Path) -> dict:
    w, labels, marks, meta, k2, k2s = [], [], [], {}, [], []
    for line in path.read_text().splitlines():
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = o.get("type")
        if kind == "w":
            w.append([o["t"], o["g"], o["flow"]])
        elif kind == "label":
            labels.append(o)
        elif kind == "mark":
            marks.append(o)
        elif kind == "k2":
            k2.append([o["t"], o["state"], o.get("temp_c")])
        elif kind == "k2_settings":
            k2s.append({k: v for k, v in o.items() if k != "type"})
        elif kind == "meta" and not meta:
            meta = o
    return {"w": w, "labels": labels, "marks": marks, "meta": meta, "k2": k2, "k2s": k2s}


def recordings_root(path: Path) -> Path:
    """The `recordings/` folder a file sits in, else its own folder."""
    for parent in path.resolve().parents:
        if parent.name == "recordings":
            return parent
    return path.resolve().parent


def collect(root: Path) -> list[dict]:
    recs = []
    for f in root.rglob("*.jsonl"):
        d = load(f)
        if not d["w"]:
            continue
        rel = f.relative_to(root)
        parts = rel.parts[:-1]  # <lot>/<method>
        recs.append({
            "id": rel.as_posix(),
            "lot": parts[0] if parts else "",
            "method": parts[1] if len(parts) > 1 else "",
            "label": d["meta"].get("label", f.stem),
            "started": d["meta"].get("started", f.stem[:19]),
            **d,
        })
    recs.sort(key=lambda r: r["started"], reverse=True)  # newest first
    return recs


def build_html(recs: list[dict], current: str) -> str:
    payload = json.dumps({"current": current, "recs": recs}, ensure_ascii=False,
                         separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.replace("__DATA__", payload)


def plot(path: Path | None, out: Path | None, open_browser: bool) -> Path:
    """Build the viewer with `path` selected (default: the newest recording) and open it."""
    root = recordings_root(path) if path else Path("recordings").resolve()
    recs = collect(root)
    if not recs:
        raise SystemExit(f"no recordings with weight data under {root}")
    current = path.resolve().relative_to(root).as_posix() if path else recs[0]["id"]
    if path and current not in {r["id"] for r in recs}:
        raise SystemExit(f"{path}: no weight samples")
    if out is None:
        out = Path(tempfile.gettempdir()) / "coffee-plots" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_html(recs, current))
    print(f"Plot: {out}")
    if open_browser:
        webbrowser.open(out.resolve().as_uri())
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Brews</title>
<style>
.viz-root {
  color-scheme: light;
  --surface-1: #ffffff;
  --surface-2: #f6f6f6;
  --text-primary: #191919;
  --text-secondary: #666666;
  --grid: #e6e6e6;
  --axis: #b3b3b3;
  --series-1: #257de0;
  --pour-band: rgba(37, 125, 224, 0.10);
  --event-band: rgba(0, 0, 0, 0.05);
  --event-line: #9a9a9a;
  --key-line: #f47230;
  --k2-heat: rgba(0, 0, 0, 0.08);
  --k2-soak: rgba(244, 114, 48, 0.22);
  --k2-pause: rgba(244, 114, 48, 0.10);
  --k2-pump: rgba(244, 114, 48, 0.45);
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) .viz-root {
    color-scheme: dark;
    --surface-1: #191919;
    --surface-2: #222222;
    --text-primary: #efefef;
    --text-secondary: #9c9c9c;
    --grid: #2c2c2c;
    --axis: #555555;
    --series-1: #338ced;
    --pour-band: rgba(51, 140, 237, 0.16);
    --event-band: rgba(255, 255, 255, 0.06);
    --event-line: #6f6f6f;
    --key-line: #e76624;
    --k2-heat: rgba(255, 255, 255, 0.10);
    --k2-soak: rgba(231, 102, 36, 0.28);
    --k2-pause: rgba(231, 102, 36, 0.13);
    --k2-pump: rgba(231, 102, 36, 0.55);
  }
}
html, body { margin: 0; background: var(--surface-1); }
.viz-root { background: var(--surface-1); color: var(--text-primary);
  font: 13px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; padding: 16px 20px 32px; }
h1 { font-size: 17px; font-weight: 600; margin: 0 0 2px; }
.sub { color: var(--text-secondary); margin-bottom: 12px; }
.bar { display: flex; gap: 8px; align-items: center; margin-bottom: 8px; flex-wrap: wrap; }
.bar button { font: inherit; color: var(--text-primary); background: var(--surface-2);
  border: 1px solid var(--grid); border-radius: 6px; padding: 3px 10px; cursor: pointer; }
.bar button[aria-pressed="true"] { border-color: var(--series-1); }
.bar .hint { color: var(--text-secondary); margin-left: 8px; }
.nav { display: flex; gap: 8px; align-items: center; margin-bottom: 14px; }
.nav select, .nav button { font: inherit; color: var(--text-primary); background: var(--surface-2);
  border: 1px solid var(--grid); border-radius: 6px; padding: 3px 8px; }
.nav button { cursor: pointer; }
.nav button:disabled { opacity: .4; cursor: default; }
#wrap { position: relative; user-select: none; }
svg text { fill: var(--text-secondary); font-size: 11px; }
svg .ev text { fill: var(--text-primary); }
.panel-title { fill: var(--text-primary) !important; font-weight: 600; }
#tip { position: absolute; pointer-events: none; background: var(--surface-2); border: 1px solid var(--grid);
  border-radius: 6px; padding: 6px 8px; font-size: 12px; white-space: nowrap; display: none;
  box-shadow: 0 2px 6px rgba(0,0,0,.12); }
#tip b { font-weight: 600; }
table { border-collapse: collapse; margin-top: 20px; font-size: 12px; }
th, td { text-align: left; padding: 3px 12px 3px 0; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { color: var(--text-secondary); font-weight: 500; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
details summary { cursor: pointer; color: var(--text-secondary); margin-top: 16px; }
</style>
</head>
<body>
<div class="viz-root">
  <div class="nav">
    <button id="prev" title="older (←)">← older</button>
    <select id="pick"></select>
    <button id="next" title="newer (→)">newer →</button>
  </div>
  <h1 id="title"></h1>
  <div class="sub" id="file"></div>
  <div class="bar" id="bar"></div>
  <div id="wrap"><svg id="chart"></svg><div id="tip"></div></div>
  <details open><summary>Events</summary><table id="events"></table></details>
</div>
<script>
const ALL = __DATA__;
const RECS = ALL.recs;                // newest first
const SVGNS = "http://www.w3.org/2000/svg";
const svg = document.getElementById("chart");
const tip = document.getElementById("tip");
const pick = document.getElementById("pick");
let D, W, T, T0, cupOff, full, views, view, buttons, idx, K2;

// ---- recording selector -----------------------------------------------------
const nice = s => s.replace("T", " ").slice(0, 16);
(function fillPicker() {
  const groups = {};
  RECS.forEach((r, i) => {
    const key = r.lot || "(no lot)";
    if (!groups[key]) { groups[key] = document.createElement("optgroup"); groups[key].label = key; pick.appendChild(groups[key]); }
    const o = document.createElement("option");
    o.value = i;
    o.textContent = `${nice(r.started)} · ${r.method || r.label}${r.labels.length ? "" : " (no labels)"}`;
    groups[key].appendChild(o);
  });
})();
pick.onchange = () => select(+pick.value);
document.getElementById("prev").onclick = () => select(Math.min(RECS.length - 1, idx + 1));
document.getElementById("next").onclick = () => select(Math.max(0, idx - 1));
addEventListener("keydown", e => {
  if (e.target === pick) return;
  if (e.key === "ArrowLeft") select(Math.min(RECS.length - 1, idx + 1));
  if (e.key === "ArrowRight") select(Math.max(0, idx - 1));
});

function select(i) {
  idx = i;
  D = RECS[i];
  pick.value = i;
  document.getElementById("prev").disabled = i >= RECS.length - 1;
  document.getElementById("next").disabled = i <= 0;
  history.replaceState(null, "", "#" + encodeURIComponent(D.id));
  const title = [D.lot, D.method].filter(Boolean).join(" / ") || D.label;
  document.title = title + " — " + nice(D.started);
  document.getElementById("title").textContent = title + " — " + nice(D.started);
  K2 = machinePhases();
  const s0 = K2.settings;
  document.getElementById("file").textContent = D.id + (s0 ? ` · K2: ${s0.temp_c} °C, flow ${s0.flow}, `
    + `pre-infusion ${s0.soak} s, pause ${s0.pause} s` + (s0.extraction !== undefined ? `, extraction ${s0.extraction} s` : "") : "");

  W = D.w;                             // [t, g, flow]
  T = W.map(r => r[0]);
  const timerStart = find("timer_start");
  T0 = timerStart ? timerStart.t1 : null;   // scale timer zero, recording seconds
  const firstPour = D.labels.filter(l => l.event === "pour")[0];
  const brewStart = timerStart || firstPour || find("first_drop");
  // the cup can be lifted during prep too: the end of the brew is the last cup_off after its start
  const offs = D.labels.filter(l => l.event === "cup_off" && (!brewStart || l.t0 > brewStart.t0));
  cupOff = offs.length ? offs[offs.length - 1] : null;
  full = [T[0], T[T.length - 1]];
  views = [["Whole recording", full]];
  // one zoom button per recording: "Shot" for espresso, "Brew" for everything else
  const drop = find("first_drop");
  if (drop) {                          // espresso: first drop to the end of the drips (or cup off)
    const ends = D.labels.filter(l => l.event === "drip_tail" || l.event === "pump_stop").map(l => l.t1);
    const end = ends.length ? Math.max(...ends) : cupOff && cupOff.t1;
    if (end) views.push(["Shot", [drop.t0 - 10, end + 5]]);
  } else if (K2.brews.length) {        // espresso with the machine log, not labelled yet
    const b = K2.brews[K2.brews.length - 1];
    views.push(["Shot", [b[0] - 5, b[1] + 45]]);
  } else if (brewStart) {              // pour-over: timer start (or first pour) to cup off
    // the scale can be switched off with the cup still on: then the last dripper lift or pour ends it
    const last = ev => D.labels.filter(l => l.event === ev && l.t0 > brewStart.t0).pop();
    const end = cupOff || last("dripper_off") || last("pour");
    if (end) views.push(["Brew", [brewStart.t0 - 5, end.t1 + 5]]);
  }
  views = views.filter(([, r]) => r[1] > r[0]);
  view = (views[1] || views[0])[1].slice();

  const bar = document.getElementById("bar");
  bar.innerHTML = "";
  buttons = views.map(([name, range]) => {
    const b = document.createElement("button");
    b.textContent = name;
    b.onclick = () => { view = range.slice(); render(); };
    bar.appendChild(b);
    return [b, range];
  });
  const hint = document.createElement("span");
  hint.className = "hint";
  hint.textContent = "drag to zoom · double-click to reset · ←/→ other brews · time: "
    + (T0 !== null ? "scale timer (from tare-and-start)" : "from recording start");
  bar.appendChild(hint);
  table();
  render();
}
const find = ev => D.labels.find(l => l.event === ev);

// ---- machine (--machine): state intervals and inferred pump phases ------------------
function machinePhases() {
  const k2 = D.k2 || [], ks = D.k2s || [], end = D.w.length ? D.w[D.w.length - 1][0] : 0;
  const segs = [], brews = [], stops = [];
  const settingsAt = t => { let s = null; for (const x of ks) if (x.t <= t) s = x; return s || ks[0] || null; };
  k2.forEach(([t, state], i) => {
    const t1 = i + 1 < k2.length ? k2[i + 1][0] : end;
    if (state === "standby" || t1 <= t) return;
    if (state !== "brewing") { segs.push([t, t1, state, "var(--k2-heat)"]); return; }
    brews.push([t, t1]);
    stops.push(t1);
    const s = settingsAt(t);
    if (!s || s.extraction === undefined) { segs.push([t, t1, "brewing", "var(--k2-heat)"]); return; }
    const main = Math.max(0, s.extraction - s.soak - s.pause);
    const p2 = Math.max(t, t1 - main), p1 = Math.max(t, p2 - s.pause), p0 = Math.max(t, p1 - s.soak);
    for (const seg of [[t, p0, "heat-up", "var(--k2-heat)"], [p0, p1, "pre-infusion", "var(--k2-soak)"],
                       [p1, p2, "pause", "var(--k2-pause)"], [p2, t1, "pump", "var(--k2-pump)"]])
      if (seg[1] > seg[0]) segs.push(seg);
  });
  return { segs, brews, stops, settings: ks.length ? settingsAt(brews.length ? brews[brews.length - 1][0] : end) : null };
}

// ---- helpers ----------------------------------------------------------------
const el = (name, attrs, parent) => {
  const e = document.createElementNS(SVGNS, name);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
};
const clock = t => {                   // seconds -> m:ss on the timer axis
  const x = T0 !== null ? t - T0 : t;
  const s = Math.round(Math.abs(x));
  return (x < 0 ? "−" : "") + Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
};
function niceTicks(lo, hi, n) {
  const span = hi - lo || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 5, 10].map(m => m * mag).find(s => span / s <= n) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}
function timeTicks(lo, hi, n) {        // ticks at round timer seconds
  const off = T0 !== null ? T0 : 0, span = hi - lo;
  const step = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600].find(s => span / s <= n) || 600;
  const out = [];
  for (let v = Math.ceil((lo - off) / step) * step; v + off <= hi; v += step) out.push(v + off);
  return out;
}
const bisect = t => { let lo = 0, hi = T.length - 1;
  while (lo < hi) { const m = (lo + hi) >> 1; if (T[m] < t) lo = m + 1; else hi = m; } return lo; };
function quantile(sorted, q) { return sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))] : 0; }

function labelText(l) {
  const f = v => (v > 0 ? "+" : "") + v.toFixed(1) + " g";
  switch (l.event) {
    case "pour": return (l.note === "bloom" ? "bloom" : "pour " + l.n) + " → " + l.g_to + " g";
    case "dose": case "grounds_in": return l.event.replace("_", " ") + " " + l.g + " g";
    case "cup_on": case "dripper_on": case "filter_on": case "container_on": case "container_off":
      return l.event.replace("_", " ") + (l.g !== undefined ? " " + f(l.g) : "");
    case "cup_off": return "cup off";
    case "level_bed": return "lift + level";
    case "timer_start": return "timer start";
    default: return l.event.replace(/_/g, " ");
  }
}
const KEY = new Set(["first_drop", "cup_off", "timer_start", "pump_stop"]);

// ---- render -----------------------------------------------------------------
function render() {
  for (const [b, r] of buttons) b.setAttribute("aria-pressed", String(r[0] === view[0] && r[1] === view[1]));
  svg.innerHTML = "";
  const width = Math.max(600, document.getElementById("wrap").clientWidth);
  const ml = 64, mr = 16;
  const pw = width - ml - mr;
  const x = t => ml + (t - view[0]) / (view[1] - view[0]) * pw;

  // events in view, labels stacked in rows so they don't overlap
  const evs = D.labels.filter(l => l.t1 >= view[0] && l.t0 <= view[1] && l.event !== "scale_off" || (l.event === "scale_off" && l.t0 >= view[0] && l.t0 <= view[1]));
  const rows = [];
  const placed = evs.map(l => {
    const text = labelText(l);
    const cx = Math.max(ml, x(l.t0));
    const w = text.length * 6.2 + 8;
    let r = rows.findIndex(end => end < cx);
    if (r === -1) { r = rows.length; rows.push(0); }
    rows[r] = cx + w;
    return { l, text, r };
  });
  const marks = D.marks.filter(m => m.t >= view[0] && m.t <= view[1]);
  const labelH = 15, stripH = K2.segs.length ? 18 : 0;
  const yS0 = 8 + Math.max(1, rows.length) * labelH + 6, top = yS0 + stripH + (stripH ? 4 : 0);
  const hW = 300, hF = 150, gap = 34;
  const yW0 = top, yF0 = top + hW + gap, bottom = yF0 + hF;
  const height = bottom + 34;
  svg.setAttribute("width", width);
  svg.setAttribute("height", height);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);

  const i0 = Math.max(0, bisect(view[0]) - 1), i1 = Math.min(W.length - 1, bisect(view[1]) + 1);
  const vis = W.slice(i0, i1 + 1);
  // weight: full visible range; flow: robust range (jumps from lifting things are hundreds of g/s)
  // lifting the cup at the end drops the weight by hundreds of grams: keep it out of the scale
  // (still drawn, clipped) unless the view is only that part
  // (the scale itself lifted after the shot, scale_moved, the same)
  const drop0 = find("first_drop");
  const lifts = D.labels.filter(l => l.event === "scale_moved" && drop0 && l.t0 > drop0.t0).map(l => l.t0);
  // the first cup_off after the first drop ends the shot (later ones are the drink, with add-ins)
  const shotOff = drop0 && D.labels.find(l => l.event === "cup_off" && l.t0 > drop0.t0);
  const off = shotOff || cupOff;
  const cut = Math.min(off ? off.t0 : Infinity, ...lifts);
  const scaleSet = vis.filter(r => r[0] < cut);
  const gs = (scaleSet.length > 10 ? scaleSet : vis).map(r => r[1]);
  let gLo = Math.min(...gs), gHi = Math.max(...gs);
  const gPad = (gHi - gLo) * 0.05 || 1; gLo -= gPad; gHi += gPad;
  const fl = (scaleSet.length > 10 ? scaleSet : vis).map(r => r[2]).sort((a, b) => a - b);
  let fLo = Math.min(0, quantile(fl, 0.01)), fHi = Math.max(1, quantile(fl, 0.99));
  const fPad = (fHi - fLo) * 0.08; fLo -= fPad; fHi += fPad;
  const yW = g => yW0 + (gHi - g) / (gHi - gLo) * hW;
  const yF = f => yF0 + (fHi - f) / (fHi - fLo) * hF;

  const defs = el("defs", {}, svg);
  const cpW = el("clipPath", { id: "cw" }, defs); el("rect", { x: ml, y: yW0, width: pw, height: hW }, cpW);
  const cpF = el("clipPath", { id: "cf" }, defs); el("rect", { x: ml, y: yF0, width: pw, height: hF }, cpF);
  const cpAll = el("clipPath", { id: "ca" }, defs); el("rect", { x: ml, y: 0, width: pw, height: bottom }, cpAll);

  // grid + y axes
  const grid = el("g", {}, svg);
  for (const [lo, hi, y, y0, h, unit] of [[gLo, gHi, yW, yW0, hW, "g"], [fLo, fHi, yF, yF0, hF, "g/s"]]) {
    for (const v of niceTicks(lo, hi, h > 200 ? 6 : 4)) {
      el("line", { x1: ml, x2: ml + pw, y1: y(v), y2: y(v), stroke: v === 0 ? "var(--axis)" : "var(--grid)", "stroke-width": 1 }, grid);
      el("text", { x: ml - 6, y: y(v) + 4, "text-anchor": "end" }, grid).textContent = v;
    }
    el("text", { x: 4, y: y0 + h / 2, class: "panel-title", transform: `rotate(-90 12 ${y0 + h / 2})`, "text-anchor": "middle" }, grid).textContent = unit === "g" ? "Weight, g" : "Flow, g/s";
  }
  // x axis
  for (const t of timeTicks(view[0], view[1], Math.floor(pw / 70))) {
    el("line", { x1: x(t), x2: x(t), y1: bottom, y2: bottom + 4, stroke: "var(--axis)" }, grid);
    el("text", { x: x(t), y: bottom + 16, "text-anchor": "middle" }, grid).textContent = clock(t);
  }
  el("line", { x1: ml, x2: ml + pw, y1: bottom, y2: bottom, stroke: "var(--axis)" }, grid);

  // events: bands (>= 1.5 s) or lines, label on top
  const evG = el("g", { class: "ev", "clip-path": "url(#ca)" }, svg);
  for (const { l, text, r } of placed) {
    const long = l.t1 - l.t0 >= 1.5;
    const ly = 8 + r * labelH + 10;
    if (long) {
      const fill = l.event === "pour" ? "var(--pour-band)" : "var(--event-band)";
      for (const [y0, h] of [[yW0, hW], [yF0, hF]])
        el("rect", { x: x(l.t0), y: y0, width: Math.max(1, x(l.t1) - x(l.t0)), height: h, fill }, evG);
    } else {
      const stroke = KEY.has(l.event) ? "var(--key-line)" : "var(--event-line)";
      const xm = x((l.t0 + l.t1) / 2);
      for (const [y0, h] of [[yW0, hW], [yF0, hF]])
        el("line", { x1: xm, x2: xm, y1: y0, y2: y0 + h, stroke, "stroke-width": KEY.has(l.event) ? 1.5 : 1 }, evG);
    }
    const lx = Math.max(ml, x(l.t0));
    el("line", { x1: lx, x2: lx, y1: ly + 3, y2: yW0, stroke: "var(--grid)" }, evG);
    el("text", { x: lx + 2, y: ly }, evG).textContent = text;
  }
  // machine strip + pump stop
  for (const [a, b, name, fill] of K2.segs) {
    if (b < view[0] || a > view[1]) continue;
    const xa = x(a), w = Math.max(1, x(b) - xa);
    el("rect", { x: xa, y: yS0, width: w, height: stripH, fill }, evG);
    if (w > name.length * 6.2 + 6) el("text", { x: xa + 3, y: yS0 + 13 }, evG).textContent = name;
  }
  for (const t of K2.stops) {
    if (t < view[0] || t > view[1]) continue;
    for (const [y0, h] of [[yW0, hW], [yF0, hF]])
      el("line", { x1: x(t), x2: x(t), y1: y0, y2: y0 + h, stroke: "var(--key-line)", "stroke-width": 1.5, "stroke-dasharray": "5 3" }, evG);
  }
  for (const m of marks) {
    for (const [y0, h] of [[yW0, hW], [yF0, hF]])
      el("line", { x1: x(m.t), x2: x(m.t), y1: y0, y2: y0 + h, stroke: "var(--event-line)", "stroke-dasharray": "3 3" }, evG);
  }

  // series
  const path = (fy) => vis.map((r, i) => (i ? "L" : "M") + x(r[0]).toFixed(1) + " " + fy(r).toFixed(1)).join("");
  el("path", { d: path(r => yW(r[1])), fill: "none", stroke: "var(--series-1)", "stroke-width": 2,
               "stroke-linejoin": "round", "clip-path": "url(#cw)" }, svg);
  el("path", { d: path(r => yF(Math.max(fLo, Math.min(fHi, r[2])))), fill: "none", stroke: "var(--series-1)",
               "stroke-width": 1.5, "stroke-linejoin": "round", "clip-path": "url(#cf)" }, svg);

  // hover + drag-zoom layer
  const hover = el("g", { "pointer-events": "none" }, svg);
  const overlay = el("rect", { x: ml, y: yW0, width: pw, height: bottom - yW0, fill: "transparent", cursor: "crosshair" }, svg);
  const tAt = px => view[0] + (px - ml) / pw * (view[1] - view[0]);
  let drag = null;
  const localX = e => e.clientX - svg.getBoundingClientRect().left;
  overlay.onmousedown = e => { drag = { x0: localX(e), rect: el("rect", { y: yW0, height: bottom - yW0, fill: "var(--pour-band)" }, hover) }; };
  overlay.onmousemove = e => {
    const px = localX(e);
    if (drag) {
      const a = Math.min(drag.x0, px), b = Math.max(drag.x0, px);
      drag.rect.setAttribute("x", a); drag.rect.setAttribute("width", b - a);
    }
    const i = bisect(tAt(px));
    const r = W[Math.min(i, W.length - 1)];
    for (const c of [...hover.querySelectorAll(".hv")]) c.remove();
    const xr = x(r[0]);
    el("line", { class: "hv", x1: xr, x2: xr, y1: yW0, y2: bottom, stroke: "var(--text-secondary)", "stroke-width": 1 }, hover);
    el("circle", { class: "hv", cx: xr, cy: yW(r[1]), r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2 }, hover);
    if (r[2] >= fLo && r[2] <= fHi)
      el("circle", { class: "hv", cx: xr, cy: yF(r[2]), r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2 }, hover);
    const here = D.labels.filter(l => l.t0 - 0.3 <= r[0] && r[0] <= l.t1 + 0.3).map(labelText)
      .concat(K2.segs.filter(([a, b]) => a <= r[0] && r[0] < b).map(sg => "K2 " + sg[2]));
    tip.innerHTML = `<b>${clock(r[0])}</b>${T0 !== null ? ` <span style="color:var(--text-secondary)">(rec ${r[0].toFixed(1)} s)</span>` : ""}<br>`
      + `weight <b>${r[1].toFixed(1)} g</b><br>flow <b>${r[2].toFixed(2)} g/s</b>`
      + (here.length ? "<br>" + here.join(", ") : "");
    tip.style.display = "block";
    const tw = tip.offsetWidth;
    tip.style.left = (xr + 12 + tw > width ? xr - 12 - tw : xr + 12) + "px";
    tip.style.top = (yW0 + 8) + "px";
  };
  overlay.onmouseleave = () => { tip.style.display = "none"; for (const c of [...hover.querySelectorAll(".hv")]) c.remove(); };
  overlay.onmouseup = e => {
    if (!drag) return;
    const a = Math.min(drag.x0, localX(e)), b = Math.max(drag.x0, localX(e));
    drag = null;
    if (b - a > 6) { view = [tAt(a), tAt(b)]; render(); } else render();
  };
  overlay.ondblclick = () => { view = full.slice(); render(); };
}

// ---- events table (the readable version of the labels) -----------------------
function table() {
  const tb = document.getElementById("events");
  if (!D.labels.length) { tb.innerHTML = "<tr><td>No labels in this recording.</td></tr>"; return; }
  tb.innerHTML = "<tr><th>Timer</th><th>Rec, s</th><th>Dur, s</th><th>Event</th><th>Item</th><th>Note</th></tr>"
    + D.labels.map(l => `<tr><td class="num">${clock(l.t0)}</td><td class="num">${l.t0.toFixed(1)}</td>`
      + `<td class="num">${(l.t1 - l.t0).toFixed(1)}</td><td>${labelText(l)}</td><td>${l.item || ""}</td>`
      + `<td>${(l.note || "").replace(/</g, "&lt;")}</td></tr>`).join("");
}

const fromHash = RECS.findIndex(r => r.id === decodeURIComponent(location.hash.slice(1)));
select(fromHash >= 0 ? fromHash : Math.max(0, RECS.findIndex(r => r.id === ALL.current)));
addEventListener("resize", render);
</script>
</body>
</html>
"""
