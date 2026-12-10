/* ChartLab Workstation page. Served by `python run.py serve`; bars come from /api (priceData only).
 *
 * Clock: every time the page keeps is true UTC (epoch seconds). The chart is handed UTC + the display offset (MYT +8 h
 * by default), so its axis reads in the display zone; anything saved (drawings, layout) goes back to UTC first.
 * Library: lightweight-charts 5.3 + lightweight-charts-drawing 0.11 (docs/WORKSTATION_PLAN.md, "Library decision").
 */
(function () {
  "use strict";
  var L = window.LightweightCharts, DR = window.LightweightChartsDrawing, C = window.CLCore;
  var QS = new URLSearchParams(location.search);
  var WIN = (QS.get("win") || "main").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 24) || "main";
  var PAGE = 3000, PAGE_MAX = 100000, EDGE = 40, MAGNET_PX = 20;
  /** Bars a chart keeps at once (paging drops the far side past it). Auto: by how many charts share the screen; the JS
   *  heap costs about 1 KB a bar (docs/WORKSTATION_PLAN.md §8). */
  var CAPS = { auto: null, "120000": 120000, "250000": 250000, "500000": 500000, "1000000": 1000000, "2000000": 2000000 };
  function capOf() {
    if (S.barsCap && S.barsCap !== "auto" && CAPS[S.barsCap]) return CAPS[S.barsCap];
    var n = cells.length || 1;
    return n <= 1 ? 500000 : n === 2 ? 300000 : n <= 4 ? 200000 : 120000;
  }
  var THEMES = {
    dark: { bg: "#131722", text: "#d1d4dc", grid: "#1b1f2b", border: "#2a2e39", cross: "#758696", label: "#363c4e",
      wm: "rgba(209,212,220,0.07)", line: "#d1d4dc" },
    light: { bg: "#ffffff", text: "#131722", grid: "#eef1f6", border: "#d6dae3", cross: "#9598a1", label: "#4c525e",
      wm: "rgba(19,23,34,0.06)", line: "#131722" }
  };
  var LEVEL_STYLE = { D1: { tag: "PD", color: "#f7a21b" }, W1: { tag: "PW", color: "#e91e63" }, MN: { tag: "PM", color: "#00bcd4" } };
  var LEVEL_MAX_TF = { D1: 4 * 3600, W1: 86400, MN: 7 * 86400 };     // a level shows on timeframes up to this
  var SHOW = [["grid", "Grid"], ["drawings", "Drawings"], ["indicators", "Indicators"], ["sessions", "Session boxes"],
    ["levels", "Previous day / week / month high-low"], ["alerts", "Alert lines"], ["trades", "Practice trades"],
    ["setups", "Setup overlay"], ["watermark", "Watermark"], ["legend", "Legend (OHLC, indicators)"], ["favbar", "Favourite tools bar"],
    ["countdown", "Countdown to the bar's close (live)"]];
  var PAL = ["#2962ff", "#f7a21b", "#e91e63", "#00bcd4", "#9c27b0", "#8bc34a", "#ff5722", "#795548"];
  var STYLES = ["candles", "bars", "hollow", "heikin", "line", "area"];
  /** Chart types (round 7, owner 2026-12-10: "keep candle and line on top as an icon, keep other types in a dropdown"). */
  var SVG = function (body) { return "<svg viewBox='0 0 18 18' width='18' height='18' aria-hidden='true'>" + body + "</svg>"; };
  var STYLE_INFO = {
    candles: { label: "Candles", icon: SVG("<path d='M5 2v3M5 13v3M13 3v3M13 12v3' stroke='currentColor' stroke-width='1.2'/>" +
      "<rect x='3' y='5' width='4' height='8' rx='.6' fill='currentColor'/><rect x='11.1' y='6' width='3.8' height='6' rx='.6' fill='none' stroke='currentColor' stroke-width='1.2'/>") },
    line: { label: "Line (closes only)", icon: SVG("<polyline points='2,13 6,8 10,11 16,4' fill='none' stroke='currentColor' stroke-width='1.6' stroke-linejoin='round' stroke-linecap='round'/>") },
    bars: { label: "Bars (OHLC)", icon: SVG("<path d='M5 3v12M2.5 6H5M5 12h2.5M13 4v11M10.5 7H13M13 13h2.5' stroke='currentColor' stroke-width='1.4' fill='none'/>") },
    hollow: { label: "Hollow candles", icon: SVG("<path d='M5 2v3M5 13v3M13 3v3M13 12v3' stroke='currentColor' stroke-width='1.2'/>" +
      "<rect x='3.1' y='5' width='3.8' height='8' rx='.6' fill='none' stroke='currentColor' stroke-width='1.2'/><rect x='11.1' y='6' width='3.8' height='6' rx='.6' fill='none' stroke='currentColor' stroke-width='1.2'/>") },
    heikin: { label: "Heikin Ashi", icon: SVG("<path d='M4 3v12M9 2v13M14 4v9' stroke='currentColor' stroke-width='1.1' opacity='.7'/>" +
      "<rect x='2.5' y='6' width='3' height='6' fill='currentColor'/><rect x='7.5' y='4' width='3' height='7' fill='currentColor'/><rect x='12.5' y='6' width='3' height='5' fill='currentColor'/>") },
    area: { label: "Area", icon: SVG("<path d='M2 14L6 8l4 3 6-7v12H2z' fill='currentColor' opacity='.3'/><polyline points='2,14 6,8 10,11 16,4' fill='none' stroke='currentColor' stroke-width='1.5' stroke-linejoin='round'/>") }
  };
  var STYLE_TOP = ["candles", "line"];                     // the icons on the top bar; the others are in its ▾ menu
  var SCALE_LABEL = ["Linear", "Logarithmic", "Percent"];
  var LAYOUTS = {
    "1": { cols: "1fr", rows: "1fr", n: 1, label: "1 chart" },
    "2": { cols: "1fr 1fr", rows: "1fr", n: 2, label: "2 side by side" },
    "2v": { cols: "1fr", rows: "1fr 1fr", n: 2, label: "2 stacked" },
    "3": { cols: "2fr 1fr", rows: "1fr 1fr", n: 3, label: "1 large + 2", areas: ['"a b"', '"a c"'] },
    "3c": { cols: "1fr 1fr 1fr", rows: "1fr", n: 3, label: "3 side by side" },
    "4": { cols: "1fr 1fr", rows: "1fr 1fr", n: 4, label: "2 x 2" },
    "6": { cols: "1fr 1fr 1fr", rows: "1fr 1fr", n: 6, label: "3 x 2" },
    "8": { cols: "1fr 1fr 1fr 1fr", rows: "1fr 1fr", n: 8, label: "4 x 2" }
  };
  var TOOLS = [
    { g: "lines", icon: "╱", title: "Lines", kinds: [["trend-line", "Trend line"], ["ray", "Ray"], ["extended-line", "Extended line"],
      ["info-line", "Info line"], ["trend-angle", "Trend angle"], ["horizontal-line", "Horizontal line"], ["horizontal-ray", "Horizontal ray"],
      ["vertical-line", "Vertical line"], ["cross-line", "Cross line"], ["parallel-channel", "Parallel channel"],
      ["regression-trend", "Regression trend"], ["flat-top-bottom", "Flat top / bottom"], ["disjoint-channel", "Disjoint channel"]] },
    { g: "fib", icon: "φ", title: "Fibonacci, Gann, pitchforks", kinds: [["fib-retracement", "Fib retracement"],
      ["trend-based-fib-extension", "Trend-based fib extension"], ["fib-channel", "Fib channel"], ["fib-time-zone", "Fib time zone"],
      ["fib-speed-resistance-fan", "Fib speed resistance fan"], ["trend-based-fib-time", "Trend-based fib time"], ["fib-circles", "Fib circles"],
      ["fib-wedge", "Fib wedge"], ["pitchfork", "Pitchfork"], ["schiff-pitchfork", "Schiff pitchfork"], ["inside-pitchfork", "Inside pitchfork"],
      ["gann-box", "Gann box"], ["gann-fan", "Gann fan"], ["gann-square", "Gann square"]] },
    { g: "patterns", icon: "⋀", title: "Patterns, waves, cycles", kinds: [["xabcd-pattern", "XABCD pattern"], ["cypher-pattern", "Cypher pattern"],
      ["abcd-pattern", "ABCD pattern"], ["head-and-shoulders", "Head and shoulders"], ["triangle-pattern", "Triangle pattern"],
      ["three-drives-pattern", "Three drives"], ["elliott-impulse", "Elliott impulse (12345)"], ["elliott-correction", "Elliott correction (ABC)"],
      ["elliott-triangle", "Elliott triangle"], ["cyclic-lines", "Cyclic lines"], ["time-cycles", "Time cycles"], ["sine-line", "Sine line"]] },
    { g: "measure", icon: "⇅", title: "Positions and measuring", kinds: [["long-position", "Long position"], ["short-position", "Short position"],
      ["position-forecast", "Forecast"], ["price-range", "Price range"], ["date-range", "Date range"], ["date-and-price-range", "Date and price range"],
      ["anchored-vwap", "Anchored VWAP"], ["fixed-range-volume-profile", "Fixed range volume profile"]] },
    { g: "shapes", icon: "▭", title: "Shapes and brushes", kinds: [["rectangle", "Rectangle"], ["rotated-rectangle", "Rotated rectangle"],
      ["circle", "Circle"], ["ellipse", "Ellipse"], ["triangle", "Triangle"], ["arc", "Arc"], ["curve", "Curve"], ["path", "Path"],
      ["polyline", "Polyline"], ["arrow", "Arrow"], ["brush", "Brush"], ["highlighter", "Highlighter"]] },
    { g: "text", icon: "T", title: "Text and marks", kinds: [["text", "Text"], ["note", "Note"], ["callout", "Callout"], ["comment", "Comment"],
      ["price-label", "Price label"], ["price-note", "Price note"], ["signpost", "Signpost"], ["pin", "Pin"], ["flag-mark", "Flag"],
      ["arrow-mark-up", "Arrow up"], ["arrow-mark-down", "Arrow down"], ["arrow-marker", "Arrow marker"]] }
  ];
  var KIND_LABEL = {};
  TOOLS.forEach(function (g) { g.kinds.forEach(function (k) { KIND_LABEL[k[0]] = k[1]; }); });

  // ------------------------------------------------------------------ state
  var INFO = null, SYMS = {}, SYMLIST = [], GROUPS = [];
  var OFF = 0;                                     // display offset (seconds) of the current zone
  var S = defaults();                              // persisted per window (workspace/layout.json)
  var cells = [];
  var R = null;                                    // replay state, null when live
  var SU = null;                                    // the Setups tab (setups.js, round 5 Phase 7)
  var PG = null;                                    // static pages in tabs (pages.js, round 6 Phase 3)
  var bc = ("BroadcastChannel" in window) ? new BroadcastChannel("chartlab-ws") : null;
  var lastTool = {};
  var saveTimer = null, toastTimer = null, syncing = 0;

  function defaults() {
    return { layout: "1", cells: [cellCfg("EURUSD", "H1")], active: 0, tz: "MYT", magnet: "weak", keepDrawing: false,
      sync: { crosshair: true, time: false, symbol: false, replay: true, inds: true }, preClean: false, side: "watch",
      sideOpen: true, look: lookDefaults(), show: showDefaults(), sessions: JSON.parse(JSON.stringify(C.SESSIONS)),
      levels: { D1: true, W1: true, MN: false }, barsCap: "auto", rpSpan: "auto", notify: { desktop: true, sound: true },
      trade: { type: "market", slPips: "", tpPips: "" } };
  }
  function lookDefaults() {
    return { theme: "dark", up: "#26a69a", down: "#ef5350", bg: "", gridV: true, gridH: true, gridColor: "",
      crossStyle: 3, font: 11, scaleSide: "right", drawOrder: "back", indOrder: "front", magnetPx: MAGNET_PX, focusFull: false };
  }
  function showDefaults() {
    return { grid: true, drawings: true, indicators: true, sessions: false, levels: false, alerts: true, trades: true,
      setups: true, watermark: true, legend: true, favbar: true, countdown: true };
  }
  function theme() { return THEMES[S.look.theme] || THEMES.dark; }
  function hexA(hex, a) {
    var m = /^#?([0-9a-f]{6})$/i.exec(hex || ""); if (!m) return hex;
    var n = parseInt(m[1], 16); return "rgba(" + (n >> 16) + "," + ((n >> 8) & 255) + "," + (n & 255) + "," + a + ")";
  }
  function cellCfg(symbol, tf, style) {
    return { symbol: symbol, tf: tf, style: style || "candles", scale: 0,
      inds: [{ id: "EMA", params: { length: 50 }, on: true, color: "#f7a21b" }] };
  }

  // ------------------------------------------------------------------ helpers
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function api(path, opts) {
    return fetch(path, opts).then(function (r) {
      if (r.ok && (r.headers.get("Content-Type") || "").indexOf("application/octet-stream") === 0)
        return r.arrayBuffer().then(C.decodeBin);          // bars as binary (&fmt=bin, round 5)
      return r.json().then(function (j) {
        if (!r.ok) { var e = new Error(j && j.error || ("HTTP " + r.status)); e.status = r.status; e.body = j; throw e; }
        return j;
      });
    });
  }
  function put(path, body, keepalive) {
    var s = JSON.stringify(body);                     // keepalive (a closing tab) carries at most 64 KB
    return api(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: s, keepalive: !!keepalive && s.length < 60000 });
  }
  function post(path, body) { return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  function del(path) { return api(path, { method: "DELETE" }); }
  function toast(msg, warn) {
    var m = $("stMsg"); m.textContent = msg; m.style.color = warn ? "var(--warn)" : "";
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { m.textContent = ""; }, warn ? 9000 : 4000);
  }
  function tfSec(tf) { return C.tfSeconds(tf); }     // any timeframe (round 5: MN3 had read as 60 s)
  function digitsOf(sym) { var s = SYMS[sym]; return s && s.digits != null ? s.digits : 5; }
  function fmtP(v, sym) { return v == null || !isFinite(v) ? "—" : Number(v).toFixed(digitsOf(sym)); }
  function priceFormat(sym) { var d = digitsOf(sym); return { type: "price", precision: d, minMove: Math.pow(10, -d) }; }
  function isTyping(e) { var t = e.target; return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable); }
  /** The layout: kept in this browser at once (the newer copy wins at the next start), written to the server 0.7 s
   *  later; a write that fails is retried (SAVE). */
  function scheduleSave() {
    if (cells.length) S.cells = cells.map(function (c) { return c.cfg; });
    S.t = Date.now();
    try { localStorage.setItem("chartlab.ws." + WIN, JSON.stringify(S)); } catch (e) { /* private mode */ }
    saveState("layout", "pending");
    clearTimeout(saveTimer);
    saveTimer = setTimeout(function () { saveTimer = null; writeLayout(false); }, 700);
  }
  var LAYOUT_LAST = null;                          // the layout file as last read / written (all windows)
  function writeLayout(keepalive) {
    if (cells.length) S.cells = cells.map(function (c) { return c.cfg; });
    var send = function (base) {
      var body = (base && base.windows) ? base : { windows: {} };
      body.windows[WIN] = S; body.favTools = FAV.slice(); body.drawStyles = DRAW_STYLES;
      return put("/api/layout", body, keepalive).then(function () { LAYOUT_LAST = body; saveState("layout", "ok"); });
    };
    if (keepalive && !LAYOUT_LAST) return Promise.resolve();       // never overwrite other windows blind
    SAVE.inflight++; paintSave();
    return (keepalive ? send(LAYOUT_LAST) : api("/api/layout").then(function (j) { return send(j.layout); }))
      .catch(function (e) { saveState("layout", "failed", "layout: " + saveWhy(e), function () { return writeLayout(false); }); })
      .then(function () { SAVE.inflight--; paintSave(); });
  }

  // ------------------------------------------------------------------ saving (owner 2026-12-04: never lose a change)
  // A drawing change is kept in this browser (localStorage) the moment it is made and stays there until the server
  // has confirmed it. A save that fails is retried (after 2, 5, then every 10 s). A tab that closes or hides sends
  // what is pending (keepalive) and asks before leaving when something could not be saved. Reopening the page
  // restores a change the server never got. Status bar: ✓ Saved / Saving… / ⚠ Not saved (click: retry now).
  var SAVE = { pending: {}, failed: {}, inflight: 0, retry: {}, retryT: null, tries: 0, restored: {} };
  var BACKUP = "chartlab.ws.draw.";
  function backupDrawings(sym, list, base) {
    try { localStorage.setItem(BACKUP + sym, JSON.stringify({ drawings: list, base: base || "0", t: Date.now(), win: WIN })); } catch (e) { /* full / private */ }
  }
  function readBackup(sym) { try { return JSON.parse(localStorage.getItem(BACKUP + sym) || "null"); } catch (e) { return null; } }
  function dropBackup(sym, upTo) {
    var b = readBackup(sym);
    if (b && (upTo == null || b.t <= upTo)) { try { localStorage.removeItem(BACKUP + sym); } catch (e) { /* private */ } }
  }
  function saveWhy(e) { return e && e.status ? e.message : "ChartLab is not running (the server did not answer)"; }
  function saveState(key, state, why, retryFn) {
    if (state === "pending") SAVE.pending[key] = true;
    else if (state === "ok") {
      delete SAVE.pending[key]; delete SAVE.failed[key]; delete SAVE.retry[key];
      if (!Object.keys(SAVE.failed).length) SAVE.tries = 0;
    } else if (state === "failed") {
      delete SAVE.pending[key]; SAVE.failed[key] = why || "not saved";
      if (retryFn) { SAVE.retry[key] = retryFn; scheduleRetry(); }
    }
    paintSave();
  }
  function scheduleRetry() {
    if (SAVE.retryT || !Object.keys(SAVE.retry).length) return;
    SAVE.retryT = setTimeout(retryNow, [2, 5, 10][Math.min(SAVE.tries, 2)] * 1000);
  }
  function retryNow() {
    clearTimeout(SAVE.retryT); SAVE.retryT = null; SAVE.tries++;
    var fns = SAVE.retry; SAVE.retry = {};
    Object.keys(fns).forEach(function (k) { fns[k](); });
  }
  function unsavedCount() { return Object.keys(SAVE.failed).length; }
  function paintSave() {
    var b = $("stSave"); if (!b) return;
    var nf = Object.keys(SAVE.failed), np = Object.keys(SAVE.pending).length + SAVE.inflight;
    if (nf.length) {
      b.className = "badge warn"; b.textContent = "⚠ Not saved";
      b.title = nf.map(function (k) { return SAVE.failed[k]; }).join("\n") + "\nKept in this browser and retried by itself; click to retry now.";
    } else if (np) { b.className = "badge"; b.textContent = "Saving…"; b.title = "Saving to workspace/ on this PC"; }
    else { b.className = "badge ok"; b.textContent = "✓ Saved"; b.title = "Every drawing, layout and practice change is saved (workspace/ on this PC)"; }
  }
  /** Save a symbol's drawings again: through a chart that shows them, else from this browser's copy. */
  function retrySym(sym) {
    var c = cells.filter(function (x) { return x.drawSym === sym && !x.conflict; })[0];
    if (c) return c.flushDrawings(true);
    var b = readBackup(sym), key = "d:" + sym;
    if (!b) { saveState(key, "ok"); return Promise.resolve(); }
    SAVE.inflight++; paintSave();
    return put("/api/drawings/" + sym, { drawings: b.drawings, base: b.base }).then(function (j) {
      dropBackup(sym, b.t); saveState(key, "ok"); broadcast({ type: "drawings", symbol: sym, rev: j.rev });
    }).catch(function (e) {
      if (e.status === 409) saveState(key, "failed", sym + " drawings changed elsewhere meanwhile: open " + sym + " to choose (yours are kept in this browser)");
      else saveState(key, "failed", sym + " drawings: " + saveWhy(e), function () { return retrySym(sym); });
    }).then(function () { SAVE.inflight--; paintSave(); });
  }
  /** Before the tab closes or hides: send what is waiting (keepalive). */
  function flushAll(keepalive) {
    cells.forEach(function (c) { if (c.dTimer) c.flushDrawings(true, keepalive); });
    if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; writeLayout(keepalive); }
    if (prSaveTimer) practiceSave(true, keepalive);
    if (WL) WL.flush(keepalive);
  }

  // ------------------------------------------------------------------ favourite tools (owner 2026-12-04)
  var ESSENTIALS = ["trend-line", "horizontal-line", "horizontal-ray", "vertical-line", "rectangle", "fib-retracement",
    "long-position", "short-position", "text", "price-range"];
  var TOOL_KEYS = { "trend-line": "Alt+T", "horizontal-line": "Alt+H", "horizontal-ray": "Alt+J", "vertical-line": "Alt+V",
    "fib-retracement": "Alt+F", "rectangle": "Alt+Shift+R" };
  var TOOL_BY_CODE = { KeyT: "trend-line", KeyH: "horizontal-line", KeyJ: "horizontal-ray", KeyV: "vertical-line",
    KeyF: "fib-retracement", "Shift+KeyR": "rectangle" };
  var TOOL_ICON = { "trend-line": "╱", "ray": "↗", "extended-line": "⟷", "info-line": "ⓘ", "trend-angle": "∠",
    "horizontal-line": "─", "horizontal-ray": "⟶", "vertical-line": "│", "cross-line": "┼", "parallel-channel": "▱",
    "regression-trend": "≈", "flat-top-bottom": "⊓", "disjoint-channel": "⫽", "fib-retracement": "φ", "pitchfork": "Ψ",
    "gann-box": "▦", "long-position": "▲", "short-position": "▼", "position-forecast": "⇢", "price-range": "⇕",
    "date-range": "⇔", "date-and-price-range": "⤢", "rectangle": "▭", "rotated-rectangle": "◇", "circle": "○",
    "ellipse": "⬭", "triangle": "△", "arc": "⌒", "curve": "∿", "path": "⤳", "polyline": "⌇", "arrow": "➚", "brush": "✎",
    "highlighter": "▬", "text": "T", "note": "✉", "callout": "❝", "price-label": "$", "signpost": "⚐", "pin": "⌖",
    "flag-mark": "⚑", "arrow-mark-up": "⬆", "arrow-mark-down": "⬇", "arrow-marker": "➤" };
  function toolIcon(k) {
    return TOOL_ICON[k] || (KIND_LABEL[k] || k).split(/[\s-]+/).map(function (w) { return w.charAt(0); }).join("").slice(0, 2).toUpperCase();
  }
  var FAV = ESSENTIALS.slice();
  function isFav(k) { return FAV.indexOf(k) >= 0; }
  function toggleFav(k) {
    var i = FAV.indexOf(k); if (i >= 0) FAV.splice(i, 1); else FAV.push(k);
    saveFav();
    return isFav(k);
  }
  function saveFav() {
    try { localStorage.setItem("chartlab.ws.favTools", JSON.stringify(FAV)); } catch (e) { /* private */ }
    paintFavBar(); scheduleSave();
  }
  function paintFavBar() {
    var b = $("favBar"); if (!b) return;
    b.classList.toggle("hide", !S.show.favbar || !FAV.length);
    b.innerHTML = "<span class='grip' title='Favourite tools - drag to move'>⋮⋮</span>" + FAV.filter(function (k) { return KIND_LABEL[k]; }).map(function (k) {
      return "<button data-k='" + esc(k) + "' title='" + esc(KIND_LABEL[k] + (TOOL_KEYS[k] ? "  (" + TOOL_KEYS[k] + ")" : "")) + "'>" + esc(toolIcon(k)) + "</button>";
    }).join("") + "<button class='x' title='Hide the favourites bar (★ in the tool strip or View shows it again)'>×</button>";
    Array.prototype.forEach.call(b.querySelectorAll("button[data-k]"), function (x) {
      x.onclick = function () { var c = activeCell(); arm(c && c.dm.tool() === x.dataset.k ? null : x.dataset.k); };
    });
    b.querySelector(".x").onclick = function () { toggleShow("favbar", false); };
    var p = S.favPos;
    if (p) { b.style.left = p.x + "px"; b.style.top = p.y + "px"; }
    else if (!b.classList.contains("hide")) {        // not moved yet: top centre, clear of the first chart's legend
      var mw = $("main").clientWidth, bw = b.offsetWidth;
      b.style.left = Math.max(48, Math.round((mw - bw) / 2)) + "px"; b.style.top = "6px";
    }
    b.querySelector(".grip").onmousedown = function (e) {
      e.preventDefault();
      var m = $("main").getBoundingClientRect(), r = b.getBoundingClientRect(), dx = e.clientX - r.left, dy = e.clientY - r.top;
      var move = function (ev) {
        var x = Math.max(0, Math.min(m.width - r.width, ev.clientX - m.left - dx)), y = Math.max(0, Math.min(m.height - r.height, ev.clientY - m.top - dy));
        b.style.left = x + "px"; b.style.top = y + "px"; S.favPos = { x: Math.round(x), y: Math.round(y) };
      };
      var up = function () { document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up); scheduleSave(); };
      document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
    };
    var c = activeCell(); paintTools(c && c.dm ? c.dm.tool() : null);
  }
  function favMenu(btn) {
    var r = btn.getBoundingClientRect();
    popup(r.right + 4, r.top, FAV.map(function (k) {
      return { label: KIND_LABEL[k] || k, hint: TOOL_KEYS[k], star: true, starRun: function () { return toggleFav(k); }, run: function () { arm(k); } };
    }).concat([{ label: (S.show.favbar ? "Hide" : "Show") + " the favourites bar", run: function () { toggleShow("favbar"); } },
      { label: "Back to the essentials", run: function () { FAV = ESSENTIALS.slice(); saveFav(); } }]),
      "Favourite tools (★ in any tool menu adds one)");
  }
  function broadcast(msg) { if (bc) { msg.win = WIN; try { bc.postMessage(msg); } catch (e) { /* closed */ } } }

  // ------------------------------------------------------------------ chart cell
  function Cell(index, cfg) {
    this.index = index; this.cfg = cfg;
    this.B = { t: [], o: [], h: [], l: [], c: [], v: [] };
    this.moreOld = false; this.moreNew = false; this.busy = 0; this.indSeries = []; this.notes = [];
    this.undo = []; this.redo = []; this.suppress = 0; this.overlay = null; this.setup = null;
    this.root = el("div", "cell"); this.root.dataset.i = index;
    this.chEl = el("div", "ch"); this.root.appendChild(this.chEl);
    this.legend = el("div", "legend"); this.root.appendChild(this.legend);
    this.busyEl = el("div", "busy hide", "loading…"); this.root.appendChild(this.busyEl);
    this.msgEl = el("div", "msg hide"); this.root.appendChild(this.msgEl);
    this.banner = el("div", "banner hide"); this.root.appendChild(this.banner);
    this.presence = el("div", "presence hide"); this.root.appendChild(this.presence);
    this.alertLines = []; this.tradeLines = []; this.lv = { D1: null, W1: null, MN: null }; this.boxes = []; this.segs = [];
    var self = this;
    this.root.addEventListener("pointerdown", function () { setActive(self.index); }, true);
    this.root.addEventListener("pointerenter", function () { self.hover = true; });
    this.root.addEventListener("pointerleave", function () {
      self.hover = false;
      if (S.sync.crosshair) { syncCross(self, null, null); broadcast({ type: "cross", t: null }); }
    });
    this.chEl.addEventListener("contextmenu", function (e) { e.preventDefault(); chartMenu(self, e); });
    this.chart = L.createChart(this.chEl, Object.assign(chartLook(), {
      autoSize: true,
      timeScale: { borderColor: theme().border, timeVisible: true, secondsVisible: false, rightOffset: 8, barSpacing: 7,
        minBarSpacing: 0.001, enableConflation: true, shiftVisibleRangeOnNewBar: true },
      localization: { timeFormatter: function (t) { return C.fmtTime(t, 0); } }
    }));
    this.chart.subscribeCrosshairMove(function (p) { self.onCrosshair(p); });
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(function (r) { self.onRange(r); });
    this.chart.subscribeClick(function (p) { self.onClick(p); });
    this.makeSeries();
    if (AL) AL.attach(this);
    if (MS) MS.attach(this);                         // Shift+click, or the ruler then a click (round 7)
    // a double-click on a selected drawing opens its settings (round 7; a text drawing keeps the plugin's text edit)
    this.chEl.addEventListener("dblclick", function (e) { if (DS && DS.dblclick(self)) { e.preventDefault(); e.stopPropagation(); } });
  }
  /** Chart options from the look settings (theme, grid, crosshair, font, price-scale side). */
  function chartLook() {
    var k = S.look, th = theme(), grid = k.gridColor || th.grid, sw = S.show.grid;
    return {
      // attributionLogo off (owner 2026-12-07: "why is tv icon showing"); the licence's credit is in Help > About
      layout: { background: { type: "solid", color: k.bg || th.bg }, textColor: th.text, fontSize: +k.font || 11, attributionLogo: false,
        fontFamily: '-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
        panes: { separatorColor: th.border, separatorHoverColor: "rgba(41,98,255,.35)", enableResize: true } },
      grid: { vertLines: { visible: sw && k.gridV !== false, color: grid }, horzLines: { visible: sw && k.gridH !== false, color: grid } },
      rightPriceScale: { visible: k.scaleSide !== "left", borderColor: th.border, scaleMargins: { top: 0.08, bottom: 0.08 } },
      leftPriceScale: { visible: k.scaleSide === "left", borderColor: th.border, scaleMargins: { top: 0.08, bottom: 0.08 } },
      timeScale: { borderColor: th.border },
      crosshair: { mode: 0,                         // ChartLab snaps the crosshair itself (Cell.snapAt), weak and strong alike
        vertLine: { color: th.cross, style: +k.crossStyle, labelBackgroundColor: th.label },
        horzLine: { color: th.cross, style: +k.crossStyle, labelBackgroundColor: th.label } }
    };
  }
  function scaleId() { return S.look.scaleSide === "left" ? "left" : "right"; }
  /** The weak magnet's reach in pixels (Settings > Layer order and magnet; one value for the crosshair and the drawings). */
  function magnetPx() { var v = +S.look.magnetPx; return isFinite(v) && v >= 4 && v <= 80 ? v : MAGNET_PX; }
  /** Layer order (round 5, owner 2026-12-07: "by default price always on foreground and drawings on background").
   *  lightweight-charts paints its crosshair BEFORE the "top" layer, so a drawing there covered it (B3): drawings go to
   *  "bottom" (behind the candles, the default) or "normal" (in front of them), both under the crosshair. The drawing
   *  plugin (0.11.2) has no option for it: its one pane view is set here (tests/test_round5_fixes.py fails if a plugin
   *  update renames it). Its hit test keeps "top", so a drawing behind the candles is still easy to pick. */
  function drawLayer() { return S.look.drawOrder === "front" ? "normal" : "bottom"; }
  function setDrawLayer(m) {
    var v = m && m.primitive && m.primitive.view;
    if (v && typeof v.zOrder === "function") v.zOrder = drawLayer;
    else if (m && !setDrawLayer.warned) { setDrawLayer.warned = true; console.warn("ChartLab: the drawing plugin's layer could not be set"); }
  }
  Cell.prototype.applyLook = function () {
    this.chart.applyOptions(chartLook());
    var k = S.look, hollow = this.cfg.style === "hollow";
    if (this.cfg.style === "candles" || hollow || this.cfg.style === "heikin") {
      this.series.applyOptions({ upColor: hollow ? "rgba(0,0,0,0)" : k.up, downColor: k.down, borderUpColor: k.up, borderDownColor: k.down,
        wickUpColor: k.up, wickDownColor: k.down });
    } else if (this.cfg.style === "bars") this.series.applyOptions({ upColor: k.up, downColor: k.down });
    else if (this.cfg.style === "line") this.series.applyOptions({ color: theme().line });
    this.series.applyOptions({ priceScaleId: scaleId() });
    this.paintWatermark();
    this.rebuildInds();
    [this.dm, this.ov].forEach(function (m) { try { if (m) m.redraw(); } catch (e) { /* gone */ } });   // the layer order
    if (this.overlay) this.overlay.redraw();
  };
  Cell.prototype.paintWatermark = function () {
    var on = S.show.watermark, lines = [{ text: this.cfg.symbol, color: theme().wm, fontSize: 56, fontStyle: "bold" },
      { text: this.cfg.tf + (R ? " · replay" : ""), color: theme().wm, fontSize: 22 }];
    try {
      if (!on) { if (this.wm) { this.wm.detach(); this.wm = null; } return; }
      if (this.wm) this.wm.applyOptions({ lines: lines });
      else this.wm = L.createTextWatermark(this.chart.panes()[0], { horzAlign: "center", vertAlign: "center", lines: lines });
    } catch (e) { this.wm = null; }
  };
  Cell.prototype.sym = function () { return this.cfg.symbol; };
  Cell.prototype.makeSeries = function () {
    // baseLineVisible off (owner 2026-12-10: "a white line ... as i scroll it moves accordingly to the first price"):
    // on the % and indexed scales lightweight-charts draws a line at the first visible bar's value (its 0 %) by default
    var st = this.cfg.style, k = S.look, o = { priceFormat: priceFormat(this.cfg.symbol), priceLineVisible: true,
      lastValueVisible: true, priceScaleId: scaleId(), baseLineVisible: false };
    var saved = null;
    if (this.dm) { saved = this.exportDrawings(); this.dm.destroy(); this.dm = null; }
    if (this.ov) { this.ov.destroy(); this.ov = null; }
    if (this.markers) { try { this.markers.detach(); } catch (e) { /* gone */ } this.markers = null; }
    if (this.series) { this.clearLines(); this.dropInds(); this.chart.removeSeries(this.series); }
    if (st === "line") this.series = this.chart.addSeries(L.LineSeries, Object.assign(o, { color: theme().line, lineWidth: 2 }));
    else if (st === "area") this.series = this.chart.addSeries(L.AreaSeries, Object.assign(o, { lineColor: "#2962ff", topColor: "rgba(41,98,255,.35)", bottomColor: "rgba(41,98,255,0)", lineWidth: 2 }));
    else if (st === "bars") this.series = this.chart.addSeries(L.BarSeries, Object.assign(o, { upColor: k.up, downColor: k.down, thinBars: false }));
    else {
      var hollow = st === "hollow";
      this.series = this.chart.addSeries(L.CandlestickSeries, Object.assign(o, {
        upColor: hollow ? "rgba(0,0,0,0)" : k.up, downColor: k.down, borderUpColor: k.up, borderDownColor: k.down,
        wickUpColor: k.up, wickDownColor: k.down, borderVisible: true }));
    }
    this.series.priceScale().applyOptions({ mode: this.cfg.scale || 0 });
    this.overlay = new Overlay(this);
    this.series.attachPrimitive(this.overlay);
    var self = this;
    this.dm = new DR.DrawingManager(this.chart, this.series, {
      magnet: S.magnet === "off" ? "off" : S.magnet, stayInDrawingMode: !!S.keepDrawing, keyboard: false, dragToPlace: true,
      bars: function () { return self.lwc || []; },
      timeInfo: function () { return { timeZone: "UTC", intraday: tfSec(self.cfg.tf) < 86400 }; },
      formatLabel: function (lb) { return self.formatLabel(lb); }
    });
    // The magnet (B2): the plugin asks magnetOf() for every snapped point (preview, placement, handle drags). Ours is
    // the crosshair's rule: the real BID open / high / low / close of the bar under the pointer, the weak reach in
    // ChartLab's pixels (the plugin's own was a fixed 50 px), the bar's exact time, a binary search.
    this.dm.magnetOf = function (pt, mode) {
      if (!pt || typeof pt.time !== "number" || !isFinite(pt.price)) return null;
      var y = self.series.priceToCoordinate(pt.price); if (y === null) return null;
      var r = self.snapAt(pt.time, y, mode);
      return r ? { time: r.time, price: r.price } : null;
    };
    setDrawLayer(this.dm);
    this.dm.on("change", function () {
      if (!self.suppress) { self.stampNew(); self.pushUndo(); self.saveDrawings(); announceEditing(self.drawSym); }
      refreshObjects();
      if (DS) DS.changed(self);
    });
    this.dm.on("tool", function (k) {
      if (activeCell() === self) paintTools(k);
      if (k && MS && MS.armed) MS.arm(false);
      // the style bar is off while a tool places points: it floated over the chart and took the next click
      if (DS) { if (k) DS.hide(); else DS.selection(self); }
    });
    this.dm.on("selection", function () { if (DS) DS.selection(self); });
    this.dm.on("gestureEnd", function () { if (DS) DS.follow(self); });
    this.dm.on("textEdit", function (d, pt) { self.editText(d, pt); });
    // The setup overlay gets bar TIMES only: placement needs nothing else, and the plugin's own outcome walk on BID bars
    // (no spread, no costs) then finds no fill, so it draws no P&L or win / loss colour of its own.
    this.ov = new DR.DrawingManager(this.chart, this.series, { interactive: false, keyboard: false,
      bars: function () { return self.timeBars(); },
      timeInfo: function () { return { timeZone: "UTC", intraday: tfSec(self.cfg.tf) < 86400 }; },
      formatLabel: function (lb) { return self.formatLabel(lb, true); } });
    setDrawLayer(this.ov);
    if (saved) this.importDrawings(saved);
    if (!S.show.drawings) this.dm.setDrawingsVisible(false);
    this.setData(true);
    this.drawSetup();
    this.paintWatermark();
    paintAlertLines(this); paintTradeLines(this);
  };
  /** Rebuild the chart's bar array (kept: the drawing plugin reads it on every frame). */
  Cell.prototype.refreshBars = function () { this.lwc = this.lwcBars(); this.tbars = null; return this.lwc; };
  Cell.prototype.timeBars = function () {
    if (!this.tbars) this.tbars = (this.lwc || []).map(function (b) { return { time: b.time }; });
    return this.tbars;
  };
  /** The loaded bars as the chart wants them (display time), in the current style. */
  Cell.prototype.lwcBars = function () {
    var B = this.B, n = B.t.length, out = new Array(n), st = this.cfg.style, i;
    if (st === "line" || st === "area") { for (i = 0; i < n; i++) out[i] = { time: B.t[i] + OFF, value: B.c[i], open: B.o[i], high: B.h[i], low: B.l[i], close: B.c[i], volume: B.v[i] }; return out; }
    if (st === "heikin") {
      var ha = C.heikinAshi(B.o, B.h, B.l, B.c);
      for (i = 0; i < n; i++) out[i] = { time: B.t[i] + OFF, open: ha.o[i], high: ha.h[i], low: ha.l[i], close: ha.c[i], volume: B.v[i] };
      return out;
    }
    for (i = 0; i < n; i++) out[i] = { time: B.t[i] + OFF, open: B.o[i], high: B.h[i], low: B.l[i], close: B.c[i], volume: B.v[i] };
    return out;
  };
  /** Bar i as the chart wants it, in the current style; Heikin Ashi reads the chart's bar i-1 (this.lwc). */
  Cell.prototype.barAt = function (i) {
    var B = this.B, st = this.cfg.style, t = B.t[i] + OFF;
    if (st === "heikin") {
      var p = i > 0 ? this.lwc[i - 1] : null, hc = (B.o[i] + B.h[i] + B.l[i] + B.c[i]) / 4;
      var ho = p ? (p.open + p.close) / 2 : (B.o[i] + B.c[i]) / 2;
      return { time: t, open: ho, high: Math.max(B.h[i], ho, hc), low: Math.min(B.l[i], ho, hc), close: hc, volume: B.v[i] };
    }
    if (st === "line" || st === "area") return { time: t, value: B.c[i], open: B.o[i], high: B.h[i], low: B.l[i], close: B.c[i], volume: B.v[i] };
    return { time: t, open: B.o[i], high: B.h[i], low: B.l[i], close: B.c[i], volume: B.v[i] };
  };
  /** Bars k0.. changed or were added (a live minute, a replay step): put only those on the chart and its indicators
   *  (round 5: a completed live bar on 100,000 bars took ~410 ms as a full rebuild). Bars before k0 must be the ones
   *  the chart already shows (same times); otherwise, or when bars went away, it rebuilds in full. Indicator values
   *  before k0 cannot change: each reads bars up to its own only (the cut test in workstation_core.test.js). */
  Cell.prototype.applyTail = function (k0) {
    var B = this.B, n = B.t.length, lwc = this.lwc, i;
    if (!lwc || k0 < 0 || k0 > lwc.length || n < lwc.length || n === 0) { this.setData(true); return false; }
    for (i = k0; i < lwc.length; i++) if (lwc[i].time !== B.t[i] + OFF) { this.setData(true); return false; }
    for (i = k0; i < n; i++) { var bar = this.barAt(i); lwc[i] = bar; this.series.update(bar); }
    if (this.tbars) { this.tbars.length = Math.min(this.tbars.length, k0); for (i = this.tbars.length; i < n; i++) this.tbars[i] = { time: lwc[i].time }; }
    if (!this.updateIndsTail(k0)) this.rebuildInds();
    if (!this.hover) this.legendBar(null);
    return true;
  };
  Cell.prototype.setData = function (keepView) {
    var lr = keepView ? this.chart.timeScale().getVisibleLogicalRange() : null;
    this.dropInds();                                        // before the bars change: see dropInds
    this.series.setData(this.refreshBars());
    this.rebuildInds();
    this.computeOverlay();
    if (lr) this.chart.timeScale().setVisibleLogicalRange(lr);
    this.legendBar(null);
  };
  /** Busy while bars load. `what`: the text of a whole load ("Loading XAUUSD H4…", centred, round 7) or "" for a page
   *  of older / newer bars (the small corner text). Shown only past 150 ms, so a fast switch never flickers. */
  Cell.prototype.setBusy = function (on, what) {
    var self = this;
    this.busy += on ? 1 : -1;
    if (on && what !== undefined) this.busyWhat = what;
    if (this.busy <= 0) {
      this.busy = 0; clearTimeout(this.busyT); this.busyT = null; this.busyWhat = "";
      this.busyEl.classList.add("hide"); return;
    }
    var paint = function () {
      var w = self.busyWhat || "";
      self.busyEl.textContent = w || "loading…"; self.busyEl.classList.toggle("center", !!w); self.busyEl.classList.remove("hide");
    };
    if (!this.busyEl.classList.contains("hide")) paint();
    else if (!this.busyT) this.busyT = setTimeout(function () { self.busyT = null; if (self.busy > 0) paint(); }, 150);
  };
  /** The data notes, asked 1 s after the chart settles, and only while it still shows the same symbol and timeframe
   *  (round 7: the server's notes check costs 0.6-1.4 s of CPU the first time a timeframe is opened, and asked at
   *  once it competed with the NEXT switch). The old chart's notes are dropped at once: they no longer apply. */
  var NOTES_DELAY = 1000;
  Cell.prototype.notesSoon = function () {
    var self = this, sym = this.cfg.symbol, tf = this.cfg.tf;
    clearTimeout(this.notesT);
    if (this.notesKey !== sym + " " + tf) { this.notes = []; this.notesKey = null; if (this === activeCell()) paintStatus(); }
    this.notesT = setTimeout(function () {
      self.notesT = null;
      if (self.cfg.symbol !== sym || self.cfg.tf !== tf) return;          // switched again meanwhile: its own timer runs
      if (self.busy > 0 || self.paging) { self.notesSoon(); return; }
      self.fetchNotes();
    }, NOTES_DELAY);
  };
  var SWITCHES = [];                                       // the last 20 chart loads, for WS.debug() (round 7)
  var NOTES_ASKED = [];                                    // "SYM TF" of each notes request (tests: never a stale one)
  Cell.prototype.url = function (extra) {
    return "/api/bars?symbol=" + encodeURIComponent(this.cfg.symbol) + "&tf=" + this.cfg.tf + (S.preClean ? "&pre_clean=1" : "") + "&fmt=bin" + extra;
  };
  /** Load the symbol / timeframe: the latest bars, or a window around UTC time `at`. */
  Cell.prototype.load = function (at, view) {
    var self = this, sec = tfSec(this.cfg.tf), ver = (this.ver = (this.ver || 0) + 1);
    var q = at != null ? "&before=" + (at + 400 * sec) + "&limit=" + PAGE : "&limit=" + PAGE;
    var t0 = performance.now(), rec = { symbol: this.cfg.symbol, tf: this.cfg.tf, at: Date.now() };
    this.setBusy(true, "Loading " + this.cfg.symbol + " " + this.cfg.tf + "…"); this.msgEl.classList.add("hide");
    if (MS) MS.onLoad(this);
    return api(this.url(q)).then(function (j) {
      rec.request_ms = Math.round(performance.now() - t0);
      if (ver !== self.ver) return;
      self.B = { t: j.t, o: j.o, h: j.h, l: j.l, c: j.c, v: j.v }; self.liveForm = null; self.liveRev = j.rev != null ? j.rev : null;
      self.moreOld = j.more; self.moreNew = !!j.newer; self.preUntil = j.pre_clean_until; self.built = j.built; self.src = j.source || "M1";
      self.total = j.total;
      self.series.applyOptions({ priceFormat: priceFormat(self.cfg.symbol) });
      self.lv = { D1: null, W1: null, MN: null };
      self.setData(false);
      self.loadLevels();
      self.paintWatermark(); paintAlertLines(self); paintTradeLines(self);
      if (self.drawSym !== self.cfg.symbol) self.loadDrawings();
      self.drawSetup();
      if (view) self.showRange(view.from, view.to);
      else if (at != null) self.showRange(at - 80 * sec, at + 60 * sec);
      else self.showLatest();
      self.notesSoon();
      paintHeader();
      rec.total_ms = Math.round(performance.now() - t0); rec.bars = j.t.length;
      SWITCHES.push(rec); if (SWITCHES.length > 20) SWITCHES.shift();
    }).catch(function (e) {
      self.msgEl.textContent = e.message; self.msgEl.classList.remove("hide");
    }).then(function () { self.setBusy(false); });
  };
  /** Live mode: this chart follows the newest bars (not in replay, not scrolled back past a newer page). */
  Cell.prototype.isLive = function () { return LIVE.on && !R && !this.moreNew; };
  /** The chart's last COMPLETE bar (the forming one left out), null when it has none. */
  Cell.prototype.lastDone = function () {
    var B = this.B, n = B.t.length, formingShown = this.liveForm != null && n && B.t[n - 1] === this.liveForm;
    return formingShown ? (n > 1 ? B.t[n - 2] : null) : (n ? B.t[n - 1] : null);
  };
  /** One live step: the bars completed since this chart's last complete bar and the bar still forming (/api/live). */
  Cell.prototype.liveStep = function () {
    var self = this, ver = this.ver, lastDone = this.lastDone();
    return api("/api/live?symbol=" + encodeURIComponent(this.cfg.symbol) + "&tf=" + this.cfg.tf +
      (lastDone != null ? "&after=" + lastDone : "")).then(function (j) {
      LIVE.status = j.status;
      if (self.liveTake(j, ver)) self.liveDirty = false;
    });
  };
  /** Take a live answer (/api/live, or a push stream message): false when the chart cannot take it now (another
   *  load, a page of bars coming in, not following the newest bars). A changed `rev` (bars changed behind the end)
   *  reloads the chart. */
  Cell.prototype.liveTake = function (j, ver) {
    if (!j.live || ver !== this.ver || !this.isLive() || this.busy > 0 || this.paging) return false;
    if (j.rev != null && this.liveRev != null && j.rev !== this.liveRev) {
      this.liveRev = j.rev; this.load(null, this.visibleUtc()); return true;
    }
    if (j.rev != null) this.liveRev = j.rev;
    this.liveApply(j);
    return true;
  };
  /** Put a /api/live answer on the chart: complete bars appended, the forming bar replaced in place. */
  Cell.prototype.liveApply = function (j) {
    var B = this.B, keys = ["t", "o", "h", "l", "c", "v"], n0 = B.t.length, added = 0, i;
    var formingShown = this.liveForm != null && n0 && B.t[n0 - 1] === this.liveForm;
    if (formingShown) keys.forEach(function (k) { B[k].pop(); });
    var last = B.t.length ? B.t[B.t.length - 1] : -Infinity;
    for (i = 0; i < (j.t || []).length; i++) {
      if (j.t[i] <= last) continue;
      B.t.push(j.t[i]); B.o.push(j.o[i]); B.h.push(j.h[i]); B.l.push(j.l[i]); B.c.push(j.c[i]); B.v.push(j.v[i]);
      last = j.t[i]; added++;
    }
    var f = j.forming; this.liveForm = null;
    if (f && f.t > last && !j.more) { B.t.push(f.t); B.o.push(f.o); B.h.push(f.h); B.l.push(f.l); B.c.push(f.c); B.v.push(f.v); this.liveForm = f.t; }
    var n1 = B.t.length, k0 = formingShown ? n0 - 1 : n0;
    if (n1 === n0 && !formingShown && !this.liveForm) return;            // nothing new
    if (n1 < n0) this.setData(true);                                      // a bar went away: rebuild
    else this.applyTail(k0);                                              // the forming bar and any new bars only
    if (added) { this.computeOverlay(); this.loadLevels(); paintStatus(); }
  };
  Cell.prototype.showLatest = function () {
    var n = this.B.t.length;
    this.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 160), to: n + 8 });
  };
  /** Show the UTC window [a, b] (the bars that contain its ends). */
  Cell.prototype.showRange = function (a, b) {
    var t = this.B.t; if (!t.length) return;
    var i0 = Math.max(0, C.lastAtOrBefore(t, a)), i1 = C.lastAtOrBefore(t, b);
    if (i1 < 0) i1 = t.length - 1;
    if (i1 - i0 < 20) { var m = (i0 + i1) / 2; i0 = m - 10; i1 = m + 10; }
    this.chart.timeScale().setVisibleLogicalRange({ from: i0, to: i1 });
  };
  Cell.prototype.visibleUtc = function () {
    var r = this.chart.timeScale().getVisibleRange();
    return r ? { from: r.from - OFF, to: r.to - OFF } : null;
  };
  Cell.prototype.onRange = function (r) {
    if (!r) return;
    var n = this.B.t.length;
    if (r.from < EDGE && this.moreOld && !this.paging) this.page(-1, r);
    else if (!R && r.to > n - EDGE && this.moreNew && !this.paging) this.page(1, r);
    if (DS) DS.follow(this);
    if (R) return;
    if (S.sync.time && !syncing && activeCell() === this) syncTime(this);
  };
  /** Page older (-1) or newer (+1) bars in, keeping the view on the same bars; drop the far side past the cap. The
   *  page grows with the zoom (1.5 x the bars on screen, 3,000 .. 100,000), so a zoomed-out chart fills in fast. */
  Cell.prototype.page = function (dir, r, size) {
    var self = this, B = this.B, ver = this.ver;
    if (!B.t.length) return Promise.resolve();
    if (this.paging) return this.pagingP.then(function () { return self.page(dir, r, size); });
    var lim = size || Math.min(PAGE_MAX, Math.max(PAGE, Math.round(r ? (r.to - r.from) * 1.5 : PAGE)));
    this.paging = true; this.setBusy(true, this.busy > 0 ? undefined : "");
    var q = dir < 0 ? "&before=" + B.t[0] + "&limit=" + lim : "&after=" + (B.t[B.t.length - 1] + 1) + "&limit=" + lim;
    return (this.pagingP = api(this.url(q)).then(function (j) {
      if (ver !== self.ver || !j.t.length) { if (dir < 0) self.moreOld = false; else self.moreNew = false; return; }
      var ts = self.chart.timeScale(), lr = ts.getVisibleLogicalRange(), k = j.t.length, keys = ["t", "o", "h", "l", "c", "v"], shift = 0;
      keys.forEach(function (key) { B[key] = dir < 0 ? j[key].concat(B[key]) : B[key].concat(j[key]); });
      if (dir < 0) { self.moreOld = j.more; shift = k; } else self.moreNew = !!j.newer;
      self.total = j.total;
      var extra = R ? 0 : B.t.length - capOf();
      if (extra > 0) {
        keys.forEach(function (key) { B[key] = dir < 0 ? B[key].slice(0, B.t.length - extra) : B[key].slice(extra); });
        if (dir < 0) self.moreNew = true; else { self.moreOld = true; shift -= extra; }
      }
      self.dropInds();                                      // before the bars change: see dropInds
      self.series.setData(self.refreshBars());
      self.rebuildInds();
      self.computeOverlay();
      if (lr) ts.setVisibleLogicalRange({ from: lr.from + shift, to: lr.to + shift });
      self.drawSetup();
      self.loadLevels();
      paintStatus();
    }).catch(function (e) { toast(e.message, true); }).then(function () { self.paging = false; self.setBusy(false); }));
  };
  /** Load the whole history of this symbol / timeframe when it fits under the cap (newest first, 100,000 a request). */
  Cell.prototype.loadAll = function () {
    var self = this;
    if (R) { toast("leave replay to load the whole history", true); return Promise.resolve(); }
    if (this.total > capOf()) { toast(this.cfg.symbol + " " + this.cfg.tf + " has " + this.total.toLocaleString() + " bars, over the " + capOf().toLocaleString() + " a chart keeps (Settings > Data)", true); return Promise.resolve(); }
    var ver = this.ver;
    function step() {
      if (ver !== self.ver || !self.moreOld) { paintStatus(); return null; }
      return self.page(-1, null, PAGE_MAX).then(step);
    }
    return Promise.resolve(step());
  };
  Cell.prototype.fetchNotes = function () {
    var self = this, sym = this.cfg.symbol, tf = this.cfg.tf;
    NOTES_ASKED.push(sym + " " + tf); if (NOTES_ASKED.length > 40) NOTES_ASKED.shift();
    api("/api/notes?symbol=" + sym + "&tf=" + tf + (S.preClean ? "&pre_clean=1" : "")).then(function (j) {
      if (self.cfg.symbol === sym && self.cfg.tf === tf) { self.notes = j.notes || []; self.notesKey = sym + " " + tf; paintStatus(); }
    }).catch(function () { /* the badge stays empty */ });
  };

  // -------------------------------------------------------------- indicators
  /** Remove the indicator series. Called BEFORE the price series' bars are replaced or the series is removed
   *  (v0.14.1): lightweight-charts 5.3.0 re-indexes a line series when the time scale shifts (older bars prepended,
   *  another timeframe) but keeps its cached CONFLATED rows at the old indices; the hover hit test that runs inside
   *  setData when the crosshair is on the chart (and on every later mouse move) then read them and threw
   *  "Value is null" from the series bar colourer. The throw aborted the load before the indicators were rebuilt,
   *  so the stale line stayed and each mouse move threw again (677 throws in 200 fast timeframe switches; the flaky
   *  test_typed_timeframe_on_a_chart). With no indicator line alive while the bars change, nothing is stale. */
  Cell.prototype.dropInds = function () {
    var ch = this.chart;
    this.indSeries.forEach(function (o) { o.series.forEach(function (s) { try { ch.removeSeries(s); } catch (e) { /* gone */ } }); });
    this.indSeries = [];
  };
  Cell.prototype.rebuildInds = function () {
    var self = this, ch = this.chart;
    this.dropInds();
    var B = this.B, pane = 1, sid = scaleId();
    if (!B.t.length || !S.show.indicators) { this.legendBar(null); return; }
    this.cfg.inds.forEach(function (ind, k) {
      var def = C.INDICATORS[ind.id]; if (!def) return;
      var outs = def.calc(B, ind.params), own = def.pane === "own", pi = own ? pane++ : 0, list = [];
      outs.forEach(function (o, j) {
        var col = j === 0 ? (ind.color || PAL[k % PAL.length]) : PAL[(k + j + 2) % PAL.length], s;
        var fmt = def.digits != null ? { type: "price", precision: def.digits, minMove: Math.pow(10, -def.digits) } : priceFormat(self.cfg.symbol);
        if (o.histogram) {
          s = ch.addSeries(L.HistogramSeries, { priceFormat: fmt, priceLineVisible: false, lastValueVisible: false, base: 0, priceScaleId: sid,
            baseLineVisible: false }, pi);
          var data = [];
          for (var i = 0; i < B.t.length; i++) if (o.values[i] !== null && o.values[i] !== undefined && isFinite(o.values[i])) data.push(self.histPoint(o, i));
          s.setData(data);
        } else {
          s = ch.addSeries(L.LineSeries, { color: col, lineWidth: own ? 1.5 : (ind.id === "EMA" || ind.id === "SMA" ? 2 : 1),
            lineStyle: o.dash ? 2 : 0, priceFormat: fmt, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false,
            priceScaleId: sid, baseLineVisible: false }, pi);
          s.setData(self.points(o.values));
        }
        if (j === 0 && own && def.levels) def.levels.forEach(function (lv) {
          s.createPriceLine({ price: lv, color: "rgba(120,123,134,.5)", lineStyle: 2, lineWidth: 1, axisLabelVisible: false });
        });
        if (!ind.on) s.applyOptions({ visible: false });
        list.push(s);
      });
      self.indSeries.push({ ind: ind, def: def, series: list, outs: outs });
    });
    var panes = ch.panes();
    for (var p = 1; p < panes.length; p++) { try { panes[p].setStretchFactor(0.28); } catch (e) { /* older pane api */ } }
    if (panes[0]) try { panes[0].setStretchFactor(1); } catch (e) { /* idem */ }
    // Layer order: indicator lines over the price (the default) or the price over them (Settings > Layer order)
    try { this.series.setSeriesOrder(S.look.indOrder === "back" ? 1e6 : 0); } catch (e) { /* older chart library */ }
    this.legendBar(null);
  };
  /** A histogram point of indicator output `o` at bar i (its colour from the value, or the bar's direction). */
  Cell.prototype.histPoint = function (o, i) {
    var B = this.B, v = o.values[i];
    return { time: B.t[i] + OFF, value: v, color: o.updown ? (B.c[i] >= B.o[i] ? "rgba(38,166,154,.55)" : "rgba(239,83,80,.55)")
      : (v >= 0 ? "rgba(38,166,154,.6)" : "rgba(239,83,80,.6)") };
  };
  /** The indicators after bars k0.. changed: recompute (O(n), causal) and put only values k0.. on their series.
   *  False when the shape changed (the caller rebuilds). */
  Cell.prototype.updateIndsTail = function (k0) {
    var B = this.B, n = B.t.length, self = this, ok = true;
    this.indSeries.forEach(function (o) {
      if (!ok) return;
      var outs = o.def.calc(B, o.ind.params);
      if (outs.length !== o.series.length) { ok = false; return; }
      outs.forEach(function (out, j) {
        var s = o.series[j];
        for (var i = Math.max(0, k0); i < n; i++) {
          var v = out.values[i];
          if (v === null || v === undefined || !isFinite(v)) continue;
          s.update(out.histogram ? self.histPoint(out, i) : { time: B.t[i] + OFF, value: v });
        }
      });
      o.outs = outs;
    });
    return ok;
  };
  Cell.prototype.points = function (vals) {
    var B = this.B, o = [];
    for (var i = 0; i < vals.length; i++) if (vals[i] !== null && vals[i] !== undefined && isFinite(vals[i])) o.push({ time: B.t[i] + OFF, value: vals[i] });
    return o;
  };

  // -------------------------------------------------------------- legend / crosshair
  Cell.prototype.legendBar = function (idx) {
    var B = this.B, n = B.t.length, sym = this.cfg.symbol, self = this;
    var i = idx == null ? n - 1 : idx;
    var h = "<div class='l1'><span class='sy' title='Change symbol'>" + esc(sym) + "</span><span class='tf' title='Change timeframe'>" + esc(this.cfg.tf) +
      "</span><span class='src'>" + (this.built ? "built from " + esc(this.src || "M1") + " · " : "") + "FTMO BID" + (R ? " · REPLAY" : this.isLive() ? " · <b class='lv'>LIVE</b>" : "") + "</span>" +
      (cells.length > 1 ? "<a class='mx' title='Maximise / restore this chart (Alt+Enter)'>" + (S.max === this.index ? "❐" : "⛶") + "</a>" : "") + "</div>";
    if (!S.show.legend) i = -1;
    if (i >= 0 && i < n) {
      var ch = B.c[i] - B.o[i], pc = B.o[i] ? ch / B.o[i] * 100 : 0, cls = ch >= 0 ? "up" : "dn";
      h += "<div class='ohlc'><span>O <b class='" + cls + "'>" + fmtP(B.o[i], sym) + "</b></span><span>H <b class='" + cls + "'>" + fmtP(B.h[i], sym) +
        "</b></span><span>L <b class='" + cls + "'>" + fmtP(B.l[i], sym) + "</b></span><span>C <b class='" + cls + "'>" + fmtP(B.c[i], sym) +
        "</b></span><span class='" + cls + "'>" + (ch >= 0 ? "+" : "") + pc.toFixed(2) + "%</span></div>";
    }
    if (S.show.legend) this.indSeries.forEach(function (o, k) {
      var p = o.ind.params, args = Object.keys(p).map(function (key) { return p[key]; }).join(" ");
      var vals = o.outs.map(function (s) {
        var v = i >= 0 ? s.values[i] : null;
        return v === null || v === undefined ? "—" : (o.def.digits != null ? Number(v).toFixed(o.def.digits) : fmtP(v, sym));
      }).join(" ");
      h += "<div class='ind" + (o.ind.on ? "" : " off") + "' data-k='" + k + "'><i style='background:" + (o.ind.color || PAL[k % PAL.length]) +
        "'></i><span class='nm'>" + esc(o.def.name + " " + args) + "</span><span>" + vals +
        "</span><a data-a='vis' title='Show / hide'>◎</a><a data-a='edit' title='Settings'>⚙</a><a data-a='del' title='Remove'>✕</a></div>";
    });
    this.legend.innerHTML = h;
    this.legend.querySelector(".sy").onclick = function () { setActive(self.index); $("symIn").focus(); $("symIn").select(); };
    this.legend.querySelector(".tf").onclick = function (e) { setActive(self.index); DESK.tfMenu(e.target); };
    if (DESK && this === activeCell()) DESK.dataWindow(this, idx);
    var mx = this.legend.querySelector(".mx"); if (mx) mx.onclick = function () { toggleMax(self.index); };
    Array.prototype.forEach.call(this.legend.querySelectorAll(".ind a"), function (a) {
      a.onclick = function () {
        var k = +a.parentNode.dataset.k, ind = self.cfg.inds[k];
        if (a.dataset.a === "del") { self.cfg.inds.splice(k, 1); self.rebuildInds(); syncLook(self, "inds"); }
        else if (a.dataset.a === "vis") { ind.on = !ind.on; self.rebuildInds(); syncLook(self, "inds"); }
        else editIndicator(self, k);
        scheduleSave();
      };
    });
  };
  /** The magnet's one rule (B2), for the crosshair and the drawing plugin alike: the bar containing chart time t, its
   *  real BID open / high / low / close nearest pixel y (Heikin Ashi and line charts snap to real prices too), within
   *  the weak reach or always (strong). Returns {time (chart time of the bar's open), price, i} or null. */
  Cell.prototype.snapAt = function (t, y, mode) {
    var s = this.series, r = C.snapBar(this.B, t - OFF, y, function (v) { return s.priceToCoordinate(v); }, tfSec(this.cfg.tf),
      mode === "strong" ? null : magnetPx());
    return r ? { time: this.B.t[r.i] + OFF, price: r.price, i: r.i } : null;
  };
  /** The magnet the drawing plugin applies right now (Ctrl flips it, Shift turns it off while placing), else ours. */
  Cell.prototype.magnetNow = function () {
    try { if (this.dm && typeof this.dm.magnet === "function") return this.dm.magnet(); } catch (e) { /* plugin internals */ }
    return { enabled: S.magnet !== "off", mode: S.magnet === "strong" ? "strong" : "weak" };
  };
  Cell.prototype.onCrosshair = function (p) {
    if (MS) MS.onMove(this, p);
    if (!p || p.time === undefined || !p.point) {
      this.crossPrice = null; if (AL) AL.onCross(this, null);
      if (this.snapPt) { this.snapPt = null; this.overlay.redraw(); }
      if (this.hover) { this.legendBar(null); $("stBar").textContent = ""; }
      return;
    }
    if (!this.hover) return;                                   // a crosshair put here by another chart
    var tu = p.time - OFF, i = C.lastAtOrBefore(this.B.t, tu);
    this.legendBar(i);
    var price = this.series.coordinateToPrice(p.point.y), m = this.magnetNow(), drawing = !!this.dm.tool(), snap = null;
    if (m.enabled && !syncing) {
      snap = this.snapAt(p.time, p.point.y, m.mode);
      if (snap) { syncing++; try { this.chart.setCrosshairPosition(snap.price, snap.time, this.series); } finally { syncing--; } price = snap.price; }
    }
    // with a tool armed, a dot marks the price the point will take (before the first click too)
    var dot = drawing && snap ? { time: snap.time - OFF, price: snap.price } : null;
    if ((dot && (!this.snapPt || this.snapPt.time !== dot.time || this.snapPt.price !== dot.price)) || (!dot && this.snapPt)) {
      this.snapPt = dot; this.overlay.redraw();
    }
    $("stBar").innerHTML = "<b>" + C.fmtTime(tu, OFF) + "</b> " + S.tz + " · <b>" + fmtP(price, this.cfg.symbol) + "</b>";
    this.crossPrice = price;
    if (AL) AL.onCross(this, price, snap ? this.series.priceToCoordinate(snap.price) : p.point.y);
    if (S.sync.crosshair && !syncing) { syncCross(this, tu, price); broadcast({ type: "cross", t: tu, price: price, symbol: this.cfg.symbol }); }
  };
  /** Put the other charts' crosshairs on the bar that contains UTC time t. */
  function syncCross(src, t, price) {
    syncing++;
    try {
      cells.forEach(function (c) {
        if (c === src) return;
        if (t === null) { c.chart.clearCrosshairPosition(); return; }
        var i = C.lastAtOrBefore(c.B.t, t); if (i < 0) { c.chart.clearCrosshairPosition(); return; }
        var px = (src && c.cfg.symbol === src.cfg.symbol && price != null) ? price : c.B.c[i];
        c.chart.setCrosshairPosition(px, c.B.t[i] + OFF, c.series);
        c.legendBar(i);
      });
    } finally { syncing--; }
  }
  function syncTime(src) {
    var v = src.visibleUtc(); if (!v) return;
    syncing++;
    try { cells.forEach(function (c) { if (c !== src && c.B.t.length) c.showRange(v.from, v.to); }); } finally { syncing--; }
  }
  Cell.prototype.onClick = function (p) {
    if (R && R.picking && p && p.time !== undefined) { R.picking = false; $("rpPick").classList.remove("armed"); replayStart(p.time - OFF); return; }
  };

  // -------------------------------------------------------------- drawings (saved per symbol, in UTC)
  function shiftDrawing(d, by) {
    var o = JSON.parse(JSON.stringify(d));
    (o.points || []).forEach(function (pt) { if (typeof pt.time === "number") pt.time += by; });
    return o;
  }
  Cell.prototype.exportDrawings = function () {
    try { return JSON.parse(this.dm.exportJSON()).map(function (d) { return shiftDrawing(d, -OFF); }); } catch (e) { return []; }
  };
  Cell.prototype.importDrawings = function (list) {
    this.suppress++;
    try { this.dm.importJSON((list || []).map(function (d) { return shiftDrawing(d, OFF); })); } finally { this.suppress--; }
    var known = this.knownIds = {};                  // loaded, undone or redone: not drawn now, never stamped
    (list || []).forEach(function (d) { if (d && d.id) known[d.id] = 1; });
    refreshObjects();
  };
  /** Round 8 (owner 2026-12-10: "when i draw something make sure to add the timeframe it was drawn on"): a drawing the
   *  owner has just placed gets `tf` (this chart's timeframe) and `at` (UTC epoch seconds), in the same change, so the
   *  same undo step. A loaded drawing never does (one from before 0.20.0 says "not recorded"), nor one another window
   *  drew (it arrives as an import with its own). The plugin keeps both fields through update, export and import. */
  Cell.prototype.stampNew = function () {
    var self = this, known = this.knownIds || (this.knownIds = {}), todo = [];
    this.dm.drawings().forEach(function (d) {
      if (known[d.id]) return;
      known[d.id] = 1;
      if (!d.tf) todo.push(d.id);
    });
    if (!todo.length) return;
    var at = Math.floor(Date.now() / 1000);
    this.suppress++;
    try {
      todo.forEach(function (id) { var g = self.dm.get(id); if (g) self.dm.update(Object.assign({}, g, { tf: self.cfg.tf, at: at })); });
    } finally { this.suppress--; }
  };
  /** The drawings in this cell belong to `drawSym` (null while another symbol's are loading). */
  Cell.prototype.loadDrawings = function () {
    var self = this, sym = this.cfg.symbol;
    this.flushDrawings();
    if (this.drawSym !== sym) { this.drawSym = null; this.importDrawings([]); }
    return api("/api/drawings/" + sym).then(function (j) {
      if (self.cfg.symbol !== sym) return;
      self.importDrawings(j.drawings); self.drawSym = sym; self.drawRev = j.rev; self.undo = [JSON.stringify(j.drawings)]; self.redo = [];
      self.hideBanner();
      self.restoreBackup(j);
    }).catch(function (e) { toast("drawings: " + e.message, true); });
  };
  Cell.prototype.saveDrawings = function () {
    var self = this;
    if (this.drawSym) { backupDrawings(this.drawSym, this.exportDrawings(), this.drawRev); saveState("d:" + this.drawSym, "pending"); }
    clearTimeout(this.dTimer);
    this.dTimer = setTimeout(function () { self.flushDrawings(); }, 400);
  };
  /** Save the drawings with the revision they were loaded at: if the file changed since (another window, another
   *  browser, a script), the server refuses with 409 and the banner offers keep mine / load theirs / merge. */
  Cell.prototype.flushDrawings = function (force, keepalive) {
    if (!this.dTimer && !force) return Promise.resolve();
    clearTimeout(this.dTimer); this.dTimer = null;
    var self = this, sym = this.drawSym, list = this.exportDrawings(), key = "d:" + sym, sent = Date.now();
    if (!sym || this.conflict) return Promise.resolve();
    SAVE.inflight++; paintSave();
    return put("/api/drawings/" + sym, { drawings: list, base: this.drawRev || "0" }, keepalive).then(function (j) {
      self.drawRev = j.rev;
      dropBackup(sym, sent);
      if (!self.dTimer) saveState(key, "ok");
      cells.forEach(function (c) { if (c !== self && c.drawSym === sym) { c.importDrawings(list); c.drawRev = j.rev; } });
      broadcast({ type: "drawings", symbol: sym, rev: j.rev });
      if (AL && AL.followsDrawingOn(sym)) refreshAlerts();   // the server moved them
    }).catch(function (e) {
      if (e.status === 409 && e.body && e.body.conflict) {
        self.showConflict(e.body);
        saveState(key, "failed", sym + " drawings changed elsewhere: choose in the banner on the chart (yours are kept in this browser)");
      } else saveState(key, "failed", sym + " drawings: " + saveWhy(e), function () { return retrySym(sym); });
    }).then(function () { SAVE.inflight--; paintSave(); });
  };
  /** After loading a symbol's drawings: a change this window made that the server never got (the tab closed, the
   *  server was down) comes back from this browser's copy and is saved; if the file changed meanwhile, the banner
   *  lets the owner choose. */
  Cell.prototype.restoreBackup = function (j) {
    var self = this, sym = this.drawSym, b = readBackup(sym);
    if (!b || b.win !== WIN || SAVE.restored[sym]) return;
    if (cells.some(function (c) { return c !== self && c.drawSym === sym && (c.dTimer || SAVE.pending["d:" + sym]); })) return;
    if (JSON.stringify(b.drawings) === JSON.stringify(j.drawings)) { dropBackup(sym); return; }
    SAVE.restored[sym] = true;
    this.importDrawings(b.drawings); this.pushUndo();
    if (b.base === j.rev) {
      this.flushDrawings(true);
      toast("restored " + sym + " drawing changes that had not been saved (kept in this browser)");
    } else {
      this.showConflict({ symbol: sym, drawings: j.drawings, rev: j.rev });
      saveState("d:" + sym, "failed", sym + " drawings: unsaved changes from this browser and a newer file - choose in the banner");
    }
  };
  Cell.prototype.hideBanner = function () { this.conflict = null; this.banner.classList.add("hide"); this.banner.innerHTML = ""; };
  Cell.prototype.showConflict = function (body) {
    var self = this, sym = body.symbol, mine = this.exportDrawings(), theirs = body.drawings || [];
    this.conflict = body;
    this.banner.innerHTML = "<b>⚠ " + esc(sym) + " drawings changed elsewhere</b> (another window, browser or script) since this chart loaded them. " +
      "Yours: " + mine.length + ", theirs: " + theirs.length + ". <button class='tb' data-a='mine'>Keep mine</button>" +
      "<button class='tb' data-a='theirs'>Load theirs</button><button class='tb' data-a='merge'>Merge both</button>";
    this.banner.classList.remove("hide");
    Array.prototype.forEach.call(this.banner.querySelectorAll("button"), function (b) {
      b.onclick = function () {
        var a = b.dataset.a, list = a === "mine" ? mine : a === "theirs" ? theirs : mergeDrawings(theirs, mine);
        self.conflict = null; self.drawRev = body.rev; self.banner.classList.add("hide");
        self.importDrawings(list); self.pushUndo();
        if (a === "theirs") { dropBackup(sym); saveState("d:" + sym, "ok"); }
        if (a !== "theirs") self.flushDrawings(true);
        else { cells.forEach(function (c) { if (c !== self && c.drawSym === sym) { c.importDrawings(list); c.drawRev = body.rev; } }); }
        toast(a === "mine" ? "kept your drawings" : a === "theirs" ? "loaded the other drawings" : "merged: " + list.length + " drawings");
      };
    });
  };
  /** Theirs plus mine; the same drawing (same id) on both sides: mine. */
  function mergeDrawings(theirs, mine) {
    var ids = {}, out = [];
    mine.forEach(function (d) { ids[d.id] = true; });
    theirs.forEach(function (d) { if (!ids[d.id]) out.push(d); });
    return out.concat(mine);
  }
  var lastAnnounce = 0;
  /** Tell the other windows this one is editing a symbol's drawings (they show a notice on that symbol's charts). */
  function announceEditing(sym) {
    if (!sym || Date.now() - lastAnnounce < 1500) return;
    lastAnnounce = Date.now();
    broadcast({ type: "editing", symbol: sym });
  }
  function showPresence(sym, win) {
    cells.forEach(function (c) {
      if (c.cfg.symbol !== sym) return;
      c.presence.textContent = "✎ " + sym + " drawings are being edited in window " + win + "; saves are checked, so nothing is lost silently";
      c.presence.classList.remove("hide");
      clearTimeout(c.presTimer); c.presTimer = setTimeout(function () { c.presence.classList.add("hide"); }, 6000);
    });
  }
  Cell.prototype.pushUndo = function () {
    var cur = JSON.stringify(this.exportDrawings());
    if (this.undo[this.undo.length - 1] !== cur) { this.undo.push(cur); if (this.undo.length > 200) this.undo.shift(); this.redo = []; }
    // (an import from undo / redo runs with suppress > 0, so it never lands here)
  };
  /** undo: the stack's top is the current state; step back to the one below it. redo: re-apply the last undone state. */
  Cell.prototype.undoStep = function (back) {
    var state;
    if (back) { if (this.undo.length < 2) return; this.redo.push(this.undo.pop()); state = this.undo[this.undo.length - 1]; }
    else { if (!this.redo.length) return; state = this.redo.pop(); this.undo.push(state); }
    this.importDrawings(JSON.parse(state)); this.saveDrawings();
  };
  Cell.prototype.editText = function (d, pt) {
    var self = this, box = el("input", "txted"), r = this.chEl.getBoundingClientRect();
    box.value = d.text || ""; box.style.left = (pt.x) + "px"; box.style.top = (pt.y) + "px";
    this.root.appendChild(box); box.focus(); box.select();
    function done(ok) {
      if (ok) { var nd = Object.assign({}, d, { text: box.value }); self.dm.update(nd); }
      box.remove();
    }
    box.onkeydown = function (e) { if (e.key === "Enter") done(true); else if (e.key === "Escape") done(false); e.stopPropagation(); };
    box.onblur = function () { done(true); };
    void r;
  };
  /** Position tools: ChartLab's own labels. Target / stop: the distance in price, % and pips. Middle: the planned RR and
   *  the net R after priceData's FTMO costs (market entry: the target pays 1 market fill, the stop 2). The plugin's own
   *  open / closed P&L (a walk on BID bars without spread or costs) and its Qty / Amount (a made-up $1,000 account) are
   *  left out: they would contradict the setup's own exit and costs. */
  Cell.prototype.formatLabel = function (lb) {
    if (lb.id !== "position-middle" && lb.id !== "position-target" && lb.id !== "position-stop") return undefined;
    var sym = this.cfg.symbol, info = SYMS[sym];
    if (!info || !info.pip) return undefined;
    if (lb.id !== "position-middle") {
      var dist = Math.abs(+lb.distance);
      return (lb.id === "position-target" ? "Target " : "Stop ") + dist.toFixed(digitsOf(sym)) + " (" + (+lb.percent).toFixed(2) + "%) " +
        (dist / info.pip).toFixed(1) + " pips";
    }
    var d = (this.dm && this.dm.get(lb.drawingId)) || (this.ov && this.ov.get(lb.drawingId));
    var risk = d && d.style ? d.style.stopLevel : null, reward = d && d.style ? d.style.profitLevel : null;
    if (!(risk > 0) || !(reward > 0)) return "";
    var text = "RR " + (reward / risk).toFixed(2), cost = COSTS[sym];
    if (cost && cost.pending) return text + "  ·  no FTMO cost model yet";
    if (cost) {
      var rp = risk / info.pip, wp = reward / info.pip;
      var win = (wp - cost.all_in_pips["1"]) / rp, loss = -(rp + cost.all_in_pips["2"]) / rp;
      text += "  \u00b7  net " + (win >= 0 ? "+" : "") + win.toFixed(2) + "R / " + loss.toFixed(2) + "R after FTMO costs";
    }
    return text;
  };
  var COSTS = {};
  function loadCosts(sym) {
    if (COSTS[sym]) return;
    COSTS[sym] = null;
    api("/api/costs?symbol=" + sym).then(function (j) { COSTS[sym] = j; cells.forEach(function (c) { if (c.dm) c.dm.redraw(); }); })
      .catch(function () { delete COSTS[sym]; });
  }

  // -------------------------------------------------------------- setups on the chart
  Cell.prototype.snap = function (t) {
    var i = C.lastAtOrBefore(this.B.t, t);
    return i < 0 ? t : this.B.t[i];
  };
  /** Draw the shown setup (zones, the trade, entry / exit marks) with the view-only manager. In replay only what is
   *  known at the replay time: nothing before its trigger, no exit or result before the exit. */
  Cell.prototype.drawSetup = function () {
    if (!this.ov) return;
    this.ov.clear();
    this.setupMarks = [];
    this.paintMarkers();
    var s = this.setup, B = this.B; if (!s || !B.t.length || s.symbol && s.symbol !== this.cfg.symbol || !S.show.setups) return;
    var now = R ? R.cursor : Infinity, sec = tfSec(this.cfg.tf), self = this;
    if (s.trigger_time > now) return;
    (s.zones || []).forEach(function (z) {
      if (z.start > now) return;
      var end = Math.min(z.end, now);
      var col = z.color || (s.dir === "long" ? "#26a69a" : "#ef5350");
      self.ov.add({ kind: "rectangle", points: [{ time: self.snap(z.start) + OFF, price: z.high }, { time: self.snap(end) + sec + OFF, price: z.low }],
        style: Object.assign(DR.factoryStyleFor("rectangle"), { color: col, backgroundColor: col, transparency: 80, fillBackground: true, width: 1 }),
        text: z.label || "", name: z.label || "zone" });
    });
    if (s.entry_time <= now && s.stop != null) {
      var exitKnown = s.exit_time != null && s.exit_time <= now;
      var end = exitKnown ? s.exit_time : Math.min(now, s.entry_time + 40 * sec);
      if (end <= s.entry_time) end = s.entry_time + sec;
      var target = s.target != null ? s.target : s.entry_price + (s.entry_price - s.stop) * 2;
      var kind = s.dir === "long" ? "long-position" : "short-position";
      this.ov.add({ kind: kind,
        points: [{ time: this.snap(s.entry_time) + OFF, price: s.entry_price }, { time: this.snap(end) + OFF, price: s.entry_price }],
        style: Object.assign(DR.factoryStyleFor(kind), { stopLevel: Math.abs(s.entry_price - s.stop), profitLevel: Math.abs(target - s.entry_price),
          showStats: true }) });
    }
    var mk = [];
    if (s.entry_time <= now) mk.push({ time: this.snap(s.entry_time) + OFF, position: s.dir === "long" ? "belowBar" : "aboveBar",
      color: s.dir === "long" ? "#26a69a" : "#ef5350", shape: s.dir === "long" ? "arrowUp" : "arrowDown", text: s.dir === "long" ? "Buy" : "Sell" });
    if (s.exit_time != null && s.exit_time <= now) mk.push({ time: this.snap(s.exit_time) + OFF, position: s.dir === "long" ? "aboveBar" : "belowBar",
      color: "#d1d4dc", shape: "circle", text: "Exit" + (s.net != null ? " " + fmtNet(s) : "") });
    this.setupMarks = mk;
    this.paintMarkers();
  };
  /** Series markers: the shown setup's entry / exit and the practice trades' fills / exits on this symbol. */
  Cell.prototype.paintMarkers = function () {
    if (!this.series) return;
    var mk = (this.setupMarks || []).concat(S.show.trades ? practiceMarks(this) : []);
    mk.sort(function (a, b) { return a.time - b.time; });
    if (!this.markers) { if (mk.length) this.markers = L.createSeriesMarkers(this.series, mk); }
    else this.markers.setMarkers(mk);
  };

  // -------------------------------------------------------------- overlay: sessions, previous-period levels, alert shapes
  /** One series primitive per chart, painted in the chart's own render pass (so it stays on its prices and times
   *  through zoom, pan, scale drags and timeframe switches). Session fills go under the candles, lines over them. */
  function Overlay(cell) { this.cell = cell; }
  Overlay.prototype.attached = function (p) { this.requestUpdate = p.requestUpdate; };
  Overlay.prototype.detached = function () { this.requestUpdate = null; };
  Overlay.prototype.updateAllViews = function () { };
  Overlay.prototype.paneViews = function () {
    var self = this;
    if (!this.views) this.views = [
      { zOrder: function () { return "bottom"; }, renderer: function () { return { draw: function (t) { self.draw(t, true); } }; } },
      // "normal", not "top": the top layer is painted over the crosshair (B3)
      { zOrder: function () { return "normal"; }, renderer: function () { return { draw: function (t) { self.draw(t, false); } }; } }];
    return this.views;
  };
  Overlay.prototype.redraw = function () { if (this.requestUpdate) this.requestUpdate(); };
  /** The x of UTC time t: a bar's left edge at its open; inside a gap (a weekend) the next bar's edge. */
  Cell.prototype.xOf = function (t) {
    var T = this.B.t, n = T.length, step = tfSec(this.cfg.tf), i = C.lastAtOrBefore(T, t), lg;
    if (!n) return null;
    if (i < 0) lg = (t - T[0]) / step;
    else if (i >= n - 1) lg = n - 1 + (t - T[n - 1]) / step;
    else lg = i + Math.min(1, (t - T[i]) / step);
    // logicalToCoordinate takes whole bars only (LWC 5 answers 0 for a fraction): interpolate between two
    var ts = this.chart.timeScale(), k = Math.floor(lg - 0.5), x0 = ts.logicalToCoordinate(k), x1 = ts.logicalToCoordinate(k + 1);
    if (x0 === null || x1 === null) return null;
    return x0 + (lg - 0.5 - k) * (x1 - x0);
  };
  Overlay.prototype.draw = function (target, under) {
    var c = this.cell;
    if (!c.B.t.length) return;
    target.useMediaCoordinateSpace(function (scope) {
      var ctx = scope.context, W = scope.mediaSize.width, H = scope.mediaSize.height, s = c.series;
      ctx.save();
      ctx.font = "10px -apple-system,Segoe UI,Roboto,sans-serif";
      if (under) {
        var lastEnd = c.B.t[c.B.t.length - 1] + tfSec(c.cfg.tf);
        (c.boxes || []).forEach(function (b) {
          var x0 = c.xOf(b.start), x1 = c.xOf(b.done ? b.end : Math.min(b.end, lastEnd)), y0 = s.priceToCoordinate(b.high), y1 = s.priceToCoordinate(b.low);
          if (x0 === null || x1 === null || y0 === null || y1 === null || x1 < 0 || x0 > W) return;
          ctx.fillStyle = hexA(b.color, 0.09); ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
          ctx.strokeStyle = hexA(b.color, 0.55); ctx.lineWidth = 1; ctx.setLineDash([3, 3]);
          ctx.strokeRect(Math.round(x0) + 0.5, Math.round(y0) + 0.5, Math.round(x1 - x0), Math.round(y1 - y0));
          if (x1 - x0 > 34) { ctx.fillStyle = hexA(b.color, 0.9); ctx.fillText(b.name, x0 + 3, y0 - 3); }
        });
        (c.alertShapes || []).forEach(function (a) {
          if (a.geom.kind !== "zone") return;
          var y0 = s.priceToCoordinate(a.geom.high), y1 = s.priceToCoordinate(a.geom.low), xr = spanX(c, a.geom, W);
          if (y0 === null || y1 === null || !xr) return;
          ctx.fillStyle = "rgba(245,166,35,0.08)"; ctx.fillRect(xr[0], y0, xr[1] - xr[0], y1 - y0);
        });
      } else {
        ctx.setLineDash([5, 4]); ctx.lineWidth = 1;
        (c.segs || []).forEach(function (g) {
          var x0 = c.xOf(g.from), x1 = g.to === null ? W : c.xOf(g.to), st = LEVEL_STYLE[g.kind];
          if (x0 === null || x1 === null || x1 < 0 || x0 > W) return;
          [["H", g.high], ["L", g.low]].forEach(function (p) {
            var y = s.priceToCoordinate(p[1]); if (y === null || y < -2 || y > H + 2) return;
            y = Math.round(y) + 0.5;
            ctx.strokeStyle = hexA(st.color, 0.8); ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(Math.min(x1, W), y); ctx.stroke();
            if (g.last) { ctx.fillStyle = st.color; ctx.fillText(st.tag + p[0] + " " + fmtP(p[1], c.cfg.symbol), Math.max(x0, 4) + 3, y - 3); }
          });
        });
        (c.alertShapes || []).forEach(function (a) {
          var g = a.geom; ctx.strokeStyle = a.status === "active" ? "#f5a623" : "rgba(245,166,35,0.4)"; ctx.setLineDash([6, 4]);
          if (g.kind === "line") {
            // the path the server checks: the line's value at each bar's open, linear in TIME (alerts.level_at), so
            // across a weekend it bends away from the drawn line, which is straight in bars
            var ts = c.chart.timeScale(), lr = ts.getVisibleLogicalRange(), T = c.B.t, n = T.length, step = tfSec(c.cfg.tf);
            if (!lr || g.t2 === g.t1) return;
            var i0 = Math.max(0, Math.floor(lr.from) - 1), i1 = Math.ceil(lr.to) + 1, first = true, lab = null;
            ctx.beginPath();
            for (var i = i0; i <= i1; i++) {
              var t = i < n ? T[i] : T[n - 1] + (i - n + 1) * step, x = ts.logicalToCoordinate(i);
              var y = s.priceToCoordinate(g.p1 + (g.p2 - g.p1) * (t - g.t1) / (g.t2 - g.t1));
              if (x === null || y === null) continue;
              if (first) { ctx.moveTo(x, y); first = false; } else ctx.lineTo(x, y);
              if (lab === null && x > 40) lab = [x, y];
            }
            ctx.stroke();
            if (lab) { ctx.fillStyle = "#f5a623"; ctx.fillText("🔔 " + a.name, lab[0], Math.max(12, Math.min(H - 4, lab[1] - 5))); }
          } else if (g.kind === "zone") {
            var xr = spanX(c, g, W); if (!xr) return;
            [g.high, g.low].forEach(function (p) {
              var y = s.priceToCoordinate(p); if (y === null) return;
              ctx.beginPath(); ctx.moveTo(xr[0], Math.round(y) + 0.5); ctx.lineTo(xr[1], Math.round(y) + 0.5); ctx.stroke();
            });
            var yt = s.priceToCoordinate(g.high); if (yt !== null) { ctx.fillStyle = "#f5a623"; ctx.fillText("🔔 " + a.name, xr[0] + 6, yt - 4); }
          }
        });
        if (MS) MS.draw(c, ctx, W, H);                     // the measure (round 7)
        if (c.snapPt) {                                    // the magnet's target while a tool is armed (B2)
          var sx = c.chart.timeScale().timeToCoordinate(c.snapPt.time + OFF), sy = s.priceToCoordinate(c.snapPt.price);
          if (sx !== null && sy !== null) {
            ctx.setLineDash([]); ctx.beginPath(); ctx.arc(sx, sy, 4, 0, 2 * Math.PI);
            ctx.fillStyle = theme().bg; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = "#2962ff"; ctx.stroke();
          }
        }
      }
      ctx.restore();
    });
  };
  /** Session boxes and level segments for the bars on the chart (and, in replay, only from what is revealed). */
  Cell.prototype.computeOverlay = function () {
    var step = tfSec(this.cfg.tf), B = this.B, n = B.t.length;
    this.boxes = S.show.sessions && step <= 3600 && n ? C.sessionBoxes(B, S.sessions, step) : [];
    var segs = [], now = R && R.cursor != null ? R.cursor : (n ? B.t[n - 1] + step : 0), first = n ? B.t[0] : 0, self = this;
    if (S.show.levels && n) ["D1", "W1", "MN"].forEach(function (kind) {
      var P = self.lv[kind];
      if (!S.levels[kind] || !P || step > LEVEL_MAX_TF[kind]) return;
      var list = C.periodLevels(P, kind, now).filter(function (g) { return g.to === null || g.to > first; });
      if (list.length) list[list.length - 1].last = true;
      segs = segs.concat(list);
    });
    this.segs = segs;
    this.alertShapes = AL ? AL.shapes(this.cfg.symbol) : [];
    if (this.overlay) this.overlay.redraw();
  };
  /** The D1 / W1 / MN bars behind the previous-period levels. In replay only those that opened before the cursor are
   *  fetched, and the prices of one still forming at the cursor are blanked here, so they cannot be drawn. */
  Cell.prototype.loadLevels = function () {
    var self = this, B = this.B, step = tfSec(this.cfg.tf);
    if (!S.show.levels || !B.t.length) return;
    ["D1", "W1", "MN"].forEach(function (kind) {
      if (!S.levels[kind] || step > LEVEL_MAX_TF[kind] || SYMS[self.cfg.symbol].timeframes.indexOf(kind) < 0) return;
      var have = self.lv[kind], cur = R && R.cursor != null ? R.cursor : null, need = B.t[0] - (kind === "MN" ? 70 : kind === "W1" ? 16 : 5) * 86400;
      // live: fetched once (older history pages in -> fetched again); replay: again once the cursor completes a period
      if (have && have.from <= need && (cur === null ? have.cursor === null : have.cursor !== null && cur >= have.cursor && cur < have.nextEnd)) return;
      if (have && have.pending === (cur === null ? "live" : cur)) return;
      var key = cur === null ? "live" : cur;
      self.lv[kind] = Object.assign(have || { t: [], h: [], l: [], from: Infinity, cursor: -1, nextEnd: 0 }, { pending: key });
      var q = cur !== null ? "&before=" + cur + "&limit=" + PAGE_MAX : "&after=" + need + "&limit=" + PAGE_MAX;
      api("/api/bars?symbol=" + self.cfg.symbol + "&tf=" + kind + (S.preClean ? "&pre_clean=1" : "") + q).then(function (j) {
        var P = { t: j.t, h: j.h.slice(), l: j.l.slice(), from: need, cursor: cur, nextEnd: Infinity };
        if (cur !== null) {
          var a = C.lowerBound(P.t, need), forming = false;
          P.t = P.t.slice(a); P.h = P.h.slice(a); P.l = P.l.slice(a);
          for (var i = 0; i < P.t.length; i++) if (C.periodEnd(kind, P.t[i]) > cur) { P.h[i] = NaN; P.l[i] = NaN; forming = true; P.nextEnd = Math.min(P.nextEnd, C.periodEnd(kind, P.t[i])); }
          if (!forming) P.nextEnd = cur + 3600;                   // between periods (a weekend): look again in an hour
        }
        if (!(R && R.cursor != null ? R.cursor === cur : cur === null)) { if (self.lv[kind]) self.lv[kind].pending = null; return; }
        self.lv[kind] = P; self.computeOverlay();
      }).catch(function () { if (self.lv[kind]) self.lv[kind].pending = null; });
    });
  };
  Cell.prototype.showSetup = function (s) {
    this.setup = s;
    var sec = tfSec(this.cfg.tf), a = Math.min(s.trigger_time, s.entry_time) - 60 * sec;
    var b = Math.max(s.exit_time || s.entry_time, s.entry_time) + 40 * sec;
    var inWindow = this.B.t.length && a >= this.B.t[0] && b <= this.B.t[this.B.t.length - 1] + sec;
    if (s.symbol && s.symbol !== this.cfg.symbol) { this.cfg.symbol = s.symbol; inWindow = false; }
    if (inWindow) { this.drawSetup(); this.showRange(a, b); paintHeader(); return Promise.resolve(); }
    return this.load(b, { from: a, to: b });
  };
  function fmtNet(s) {
    var u = s.net_unit || "$", n = +s.net, sg = n >= 0 ? "+" : "−", a = Math.abs(n);
    return u === "R" ? sg + a.toFixed(2) + "R" : u === "pips" ? sg + a.toFixed(1) + " pips" : sg + "$" + a.toFixed(0);
  }

  Cell.prototype.setSymbol = function (sym) {
    if (!SYMS[sym]) { toast("unknown symbol " + sym, true); return; }
    if (!DESK.allowed(sym, this.cfg.tf)) this.cfg.tf = "H1";
    this.cfg.symbol = sym; this.setup = this.setup && this.setup.symbol === sym ? this.setup : null;
    loadCosts(sym);
    if (R) { replayAddCell(this); } else this.load(null);
    scheduleSave(); paintHeader();
  };
  Cell.prototype.setTF = function (tf) {
    if (!DESK.allowed(this.cfg.symbol, tf)) { toast(this.cfg.symbol + " has no " + tf, true); return; }
    var v = this.visibleUtc(); this.cfg.tf = tf;
    if (R) { replayAddCell(this); }
    else if (v) { var mid = (v.from + v.to) / 2, half = Math.max((v.to - v.from) / 2, 30 * tfSec(tf));
      this.load(Math.min(mid + half, this.B.t.length ? this.B.t[this.B.t.length - 1] : mid), { from: mid - half, to: mid + half }); }
    else this.load(null);
    scheduleSave(); paintHeader();
  };
  Cell.prototype.destroy = function () {
    try { if (this.dm) this.dm.destroy(); if (this.ov) this.ov.destroy(); this.chart.remove(); } catch (e) { /* gone */ }
    this.root.remove();
  };

  // ------------------------------------------------------------------ layout
  function activeCell() { return cells[Math.min(S.active, cells.length - 1)] || cells[0]; }
  function setActive(i) {
    if (S.active === i && cells[i] && cells[i].root.classList.contains("active")) return;
    S.active = i;
    cells.forEach(function (c, k) { c.root.classList.toggle("active", k === i); });
    paintHeader(); paintStatus(); refreshObjects(); paintTools(activeCell() && activeCell().dm ? activeCell().dm.tool() : null);
    scheduleSave();
  }
  /** A copy of a chart's settings (round 5, B1): symbol, chart type, scale and its indicators (settings, colours,
   *  on / off); `tf` replaces the timeframe when given. */
  function cloneCfg(src, tf) {
    return { symbol: src.symbol, tf: tf || src.tf, style: src.style || "candles", scale: src.scale || 0,
      inds: JSON.parse(JSON.stringify(src.inds || [])) };
  }
  var TF_SEQ = ["H4", "H1", "M15", "D1", "M5", "W1", "M30", "M1"];
  /** The next timeframe of the layout sequence that no chart of this symbol shows yet. */
  function nextTF(symbol, have) {
    var used = have.filter(function (c) { return c.symbol === symbol; }).map(function (c) { return c.tf; });
    for (var k = 0; k < TF_SEQ.length; k++) { var tf = TF_SEQ[(have.length + k) % TF_SEQ.length]; if (used.indexOf(tf) < 0) return tf; }
    return TF_SEQ[have.length % TF_SEQ.length];
  }
  /** Lay the charts out. A chart the layout ADDS is a copy of the active chart with the next timeframe (owner
   *  2026-12-07: changes made on one chart were missing on the charts a layout change added; old hidden charts came
   *  back with their old settings). At page start the saved charts are used as saved. */
  function buildGrid() {
    var lay = LAYOUTS[S.layout] || LAYOUTS["1"], g = $("grid");
    var src = activeCell() ? cloneCfg(activeCell().cfg) : null, growing = cells.length > 0;
    g.style.gridTemplateColumns = lay.cols; g.style.gridTemplateRows = lay.rows;
    g.style.gridTemplateAreas = lay.areas ? lay.areas.join(" ") : "";
    while (cells.length > lay.n) cells.pop().destroy();
    if (growing) S.cells = S.cells.slice(0, cells.length);       // a hidden chart's old settings never come back
    while (S.cells.length < lay.n) {
      var base = src || S.cells[S.cells.length - 1] || cellCfg("EURUSD", "H1");
      S.cells.push(cloneCfg(base, nextTF(base.symbol, S.cells)));
    }
    for (var i = 0; i < lay.n; i++) {
      if (!cells[i]) {
        var c = new Cell(i, S.cells[i]); cells[i] = c; g.appendChild(c.root);
        if (lay.areas) c.root.style.gridArea = "abcdefgh".charAt(i);
        loadCosts(c.cfg.symbol);
        if (R) replayAddCell(c); else c.load(null);
      } else if (lay.areas) cells[i].root.style.gridArea = "abcdefgh".charAt(i); else cells[i].root.style.gridArea = "";
    }
    S.cells = S.cells.slice(0, Math.max(lay.n, 1));
    if (S.active >= lay.n) S.active = 0;
    setActive(S.active);
    cells.forEach(function (c, k) { c.root.classList.toggle("active", k === S.active); });
    paintMax();                                       // a chart maximised in the old layout is not left maximised
  }
  /** Sync > Indicators & chart type (round 5, B1; on by default): a change to the indicators, the chart type or the
   *  scale of one chart is made on every chart of this window. `what`: "inds", "style", "scale" or all three. */
  function syncLook(src, what) {
    if (!S.sync.inds || !src) return;
    cells.forEach(function (c) { if (c !== src) copyLook(c, src.cfg, what); });
  }
  function copyLook(c, cfg, what) {
    if (!what || what === "inds") { c.cfg.inds = JSON.parse(JSON.stringify(cfg.inds)); c.rebuildInds(); }
    if ((!what || what === "style") && c.cfg.style !== cfg.style) { c.cfg.style = cfg.style; c.makeSeries(); }
    if ((!what || what === "scale") && c.cfg.scale !== cfg.scale) {
      c.cfg.scale = cfg.scale; c.series.priceScale().applyOptions({ mode: c.cfg.scale || 0 });
    }
  }
  /** The active chart's indicators (and, with `all`, chart type and scale) onto every chart of the window. */
  function copyToAll(all) {
    var src = activeCell(); if (!src) return;
    cells.forEach(function (c) { if (c !== src) copyLook(c, src.cfg, all ? null : "inds"); });
    scheduleSave();
  }

  // ------------------------------------------------------------------ header / tools / side
  function paintHeader() {
    var c = activeCell(); if (!c) return;
    if (document.activeElement !== $("symIn")) $("symIn").value = c.cfg.symbol;
    DESK.paintTfBar(c);
    seg("styleSeg", "style", c.cfg.style); paintStyleMore(c.cfg.style);
    paintStatus();
    var wl = document.querySelectorAll(".wl");
    for (var i = 0; i < wl.length; i++) wl[i].classList.toggle("cur", wl[i].dataset.s === c.cfg.symbol);
  }
  function seg(id, key, val) {
    var b = $(id).querySelectorAll("button");
    for (var i = 0; i < b.length; i++) b[i].classList.toggle("on", b[i].dataset[key] === val);
  }
  /** The ▾ button: the chart type's icon when the chart shows one of the menu's types (highlighted), else only ▾. */
  function paintStyleMore(st) {
    var b = $("styleMore"); if (!b) return;
    var inMenu = STYLE_TOP.indexOf(st) < 0 && STYLE_INFO[st];
    b.innerHTML = (inMenu ? STYLE_INFO[st].icon : "") + "<span class='dd'>▾</span>";
    b.classList.toggle("on", !!inMenu);
    b.title = inMenu ? STYLE_INFO[st].label + " (more chart types)" : "More chart types: bars, hollow candles, Heikin Ashi, area";
  }
  /** The chart type of the active chart (and, with Sync > Indicators & chart type, of every chart of the window). */
  function setStyle(st) {
    var c = activeCell(); if (!c || STYLES.indexOf(st) < 0) return;
    if (c.cfg.style !== st) { c.cfg.style = st; c.makeSeries(); }
    syncLook(c, "style"); paintHeader(); scheduleSave();
  }
  function styleMenu(btn) {
    var r = btn.getBoundingClientRect(), cur = activeCell() ? activeCell().cfg.style : "";
    popup(r.left, r.bottom + 4, STYLES.map(function (st) {
      return { html: "<div class='it sty" + (st === cur ? " on" : "") + "' data-style='" + st + "'>" + STYLE_INFO[st].icon +
        "<span class='lb'>" + esc(STYLE_INFO[st].label) + "</span></div>", bind: function (w) {
          w.firstChild.onclick = function () { hidePop(); setStyle(st); };
        } };
    }), "Chart type");
  }
  /** The price scale (Linear / Logarithmic / Percent) of every chart of this window (round 7: in Settings and the
   *  chart menu, no longer on the top bar; Linear by default). */
  function setScaleAll(mode) {
    mode = [0, 1, 2].indexOf(+mode) >= 0 ? +mode : 0;
    cells.forEach(function (c) { c.cfg.scale = mode; c.series.priceScale().applyOptions({ mode: mode }); });
    paintHeader(); scheduleSave();
  }
  function paintStatus() {
    var c = activeCell(); if (!c) return;
    $("stCell").innerHTML = "<b>" + esc(c.cfg.symbol) + " " + esc(c.cfg.tf) + "</b> · " + c.B.t.length.toLocaleString() + " bars loaded" +
      (c.moreOld ? "" : " · start of " + (c.preUntil ? "pre-clean" : "clean") + " data");
    var n = c.notes || [], w = n.filter(function (x) { return x.level === "warn"; }).length, b = $("stNotes");
    b.classList.toggle("hide", !n.length);
    b.className = "badge" + (n.length ? "" : " hide") + (w ? " warn" : " ok");
    b.textContent = w ? "⚠ Data: " + w + " warning" + (w > 1 ? "s" : "") : "✓ Data";
    b.title = n.map(function (x) { return (x.level === "warn" ? "⚠ " : "✓ ") + x.text; }).join("\n");
  }
  function paintTools(kind) {
    var bs = $("tools").querySelectorAll("button[data-g]");
    for (var i = 0; i < bs.length; i++) {
      var g = bs[i].dataset.g, on = g === "cursor" ? !kind : !!(kind && TOOLS.some(function (t) { return t.g === g && t.kinds.some(function (k) { return k[0] === kind; }); }));
      bs[i].classList.toggle("on", on);
    }
    var mg = $("tools").querySelector("[data-act=magnet]");
    if (mg) { mg.title = "Magnet: " + S.magnet + " (click to change)"; mg.classList.toggle("on", S.magnet !== "off"); mg.textContent = S.magnet === "strong" ? "⌖" : "⊙"; }
    var kd = $("tools").querySelector("[data-act=keep]"); if (kd) kd.classList.toggle("on", !!S.keepDrawing);
    var fv = $("tools").querySelector("[data-act=fav]"); if (fv) fv.classList.toggle("on", !!S.show.favbar);
    var fb = $("favBar");
    if (fb) Array.prototype.forEach.call(fb.querySelectorAll("button[data-k]"), function (x) { x.classList.toggle("on", x.dataset.k === kind); });
  }
  function arm(kind) {
    var c = activeCell(); if (!c) return;
    if (kind && MS && MS.armed) MS.arm(false);
    cells.forEach(function (x) { if (x !== c && x.dm.tool()) x.dm.setTool(null); });
    c.dm.setTool(kind); paintTools(kind);
  }
  function buildTools() {
    var t = $("tools"); t.innerHTML = "";
    var cur = el("button", "", "✛"); cur.dataset.g = "cursor"; cur.title = "Cursor (Esc)"; cur.onclick = function () { arm(null); }; t.appendChild(cur);
    TOOLS.forEach(function (g) {
      var b = el("button", "", g.icon + "<span class='more'>◢</span>"); b.dataset.g = g.g; b.title = g.title;
      b.onclick = function () { var k = lastTool[g.g] || g.kinds[0][0]; arm(k); };
      b.oncontextmenu = function (e) { e.preventDefault(); toolMenu(b, g); };
      b.querySelector(".more").onclick = function (e) { e.stopPropagation(); toolMenu(b, g); };
      t.appendChild(b);
    });
    var fv = el("button", "", "★"); fv.dataset.act = "fav"; fv.title = "Favourite tools: show / hide the bar (right-click: the list; ★ in any tool menu adds one)";
    fv.onclick = function () { toggleShow("favbar"); }; fv.oncontextmenu = function (e) { e.preventDefault(); favMenu(fv); }; t.appendChild(fv);
    var ms = el("button", "", "<svg viewBox='0 0 24 24' width='17' height='17' fill='none' stroke='currentColor' stroke-width='1.5' stroke-linejoin='round'><path d='M3.5 16.5 16.5 3.5l4 4-13 13z'/><path d='M7 13l1.8 1.8M9.8 10.2l2.6 2.6M12.6 7.4l1.8 1.8M15.4 4.6l2.6 2.6'/></svg>"); ms.dataset.act = "measure";
    ms.title = "Measure: click A, then B; a third click or Esc clears (or Shift+click the chart)";
    ms.onclick = function () { if (MS) MS.arm(!MS.armed); }; t.appendChild(ms);
    t.appendChild(el("div", "gap"));
    [["magnet", "⊙", "Magnet"], ["keep", "↻", "Keep drawing (stay in the tool)"], ["hide", "◐", "Hide / show all drawings"],
     ["undo", "↶", "Undo (Ctrl+Z)"], ["redo", "↷", "Redo (Ctrl+Y)"], ["clear", "✗", "Remove every drawing on this symbol"]].forEach(function (a) {
      var b = el("button", "", a[1]); b.dataset.act = a[0]; b.title = a[2]; b.onclick = function () { toolAction(a[0]); }; t.appendChild(b);
    });
    paintTools(null);
  }
  function toolMenu(btn, g) {
    var r = btn.getBoundingClientRect();
    popup(r.right + 4, r.top, g.kinds.map(function (k) {
      return { label: k[1], on: lastTool[g.g] === k[0], hint: TOOL_KEYS[k[0]], star: isFav(k[0]), starRun: function () { return toggleFav(k[0]); },
        run: function () { lastTool[g.g] = k[0]; arm(k[0]); } };
    }), g.title);
  }
  function toolAction(a) {
    var c = activeCell(); if (!c) return;
    if (a === "magnet") {
      S.magnet = S.magnet === "weak" ? "strong" : S.magnet === "strong" ? "off" : "weak";
      cells.forEach(function (x) { x.dm.setMagnet(S.magnet); });
      toast("Magnet: " + S.magnet + (S.magnet === "weak" ? " (snaps within " + magnetPx() + " px of an open / high / low / close)"
        : S.magnet === "strong" ? " (always snaps to the nearest open / high / low / close)" : "") + " · hold Ctrl to flip it");
    } else if (a === "keep") { S.keepDrawing = !S.keepDrawing; cells.forEach(function (x) { x.dm.setStayInDrawingMode(S.keepDrawing); }); }
    else if (a === "hide") toggleShow("drawings");
    else if (a === "undo") c.undoStep(true);
    else if (a === "redo") c.undoStep(false);
    else if (a === "clear") { if (confirm("Remove every drawing on " + c.cfg.symbol + "?")) { c.dm.clear(); } }
    paintTools(c.dm.tool()); scheduleSave();
  }
  function popup(x, y, items, head) {
    var p = $("pop"); p.innerHTML = head ? "<div class='hd'>" + esc(head) + "</div>" : "";
    items.forEach(function (it) {
      if (it.html) { var w = el("div", it.cls || "", it.html); p.appendChild(w); if (it.bind) it.bind(w); return; }
      var d = el("div", "it" + (it.on ? " on" : ""), "<span class='lb'>" + esc(it.label) + "</span>" + (it.hint ? "<span class='hint'>" + esc(it.hint) + "</span>" : "") +
        (it.star != null ? "<span class='star" + (it.star ? " on" : "") + "' title='Favourite: show it in the favourites bar'>" + (it.star ? "★" : "☆") + "</span>" : ""));
      d.onclick = function () { hidePop(); it.run(); }; p.appendChild(d);
      var sx = d.querySelector(".star");
      if (sx) sx.onclick = function (e) { e.stopPropagation(); var on = it.starRun(); sx.textContent = on ? "★" : "☆"; sx.classList.toggle("on", on); };
    });
    p.classList.remove("hide");
    var w = p.offsetWidth, h = p.offsetHeight;
    p.style.left = Math.min(x, innerWidth - w - 6) + "px"; p.style.top = Math.min(y, innerHeight - h - 6) + "px";
  }
  function hidePop() { $("pop").classList.add("hide"); }

  // ------------------------------------------------------------------ side panel
  function buildSide() {
    Array.prototype.forEach.call(document.querySelectorAll("#side .tab"), function (t) {
      t.onclick = function () {
        if (t.dataset.side === "close") { S.sideOpen = !S.sideOpen; } else { S.side = t.dataset.side; S.sideOpen = true; }
        paintSide(); scheduleSave();
      };
    });
    bindSideGrip();
    paintSide();
  }
  /** The panel's width (round 7, owner 2026-12-10: "cant resize the right pane"): drag its left edge, 200 px to 60 %
   *  of the window; a double-click gives the default 260 px back. Saved with the window's layout. */
  var SIDE_W = 260, SIDE_MIN = 200;
  function sideMax() { return Math.max(SIDE_MIN, Math.round(innerWidth * 0.6)); }
  function sideWidth() { var w = +S.sideW; return isFinite(w) && w > 0 ? Math.max(SIDE_MIN, Math.min(sideMax(), Math.round(w))) : SIDE_W; }
  function bindSideGrip() {
    var g = $("sideGrip"); if (!g) return;
    g.onpointerdown = function (e) {
      if (!S.sideOpen || e.button !== 0) return;
      e.preventDefault();
      try { g.setPointerCapture(e.pointerId); } catch (x) { /* old browser */ }
      var right = $("side").getBoundingClientRect().right;
      document.body.classList.add("resizing");
      g.onpointermove = function (ev) {
        S.sideW = Math.max(SIDE_MIN, Math.min(sideMax(), Math.round(right - ev.clientX)));
        $("side").style.flexBasis = S.sideW + "px";
      };
      g.onpointerup = g.onpointercancel = function () {
        g.onpointermove = g.onpointerup = g.onpointercancel = null;
        document.body.classList.remove("resizing");
        relayoutCharts(); scheduleSave();
      };
    };
    g.ondblclick = function () { S.sideW = SIDE_W; paintSide(); relayoutCharts(); scheduleSave(); };
  }
  /** The charts size themselves (autoSize); the overlays drawn in their render pass follow at the next frame. */
  function relayoutCharts() { setTimeout(function () { cells.forEach(function (c) { if (c.overlay) c.overlay.redraw(); }); }, 60); }
  function paintSide() {
    $("side").classList.toggle("closed", !S.sideOpen);
    $("side").style.flexBasis = S.sideOpen ? sideWidth() + "px" : "";
    Array.prototype.forEach.call(document.querySelectorAll("#side .tab"), function (t) { t.classList.toggle("on", t.dataset.side === S.side); });
    $("sideWatch").classList.toggle("on", S.side === "watch"); $("sideSetups").classList.toggle("on", S.side === "setups");
    $("sideObjects").classList.toggle("on", S.side === "objects");
    $("sideTrade").classList.toggle("on", S.side === "trade"); $("sideAlerts").classList.toggle("on", S.side === "alerts");
    $("sideData").classList.toggle("on", S.side === "data");
    if (S.side === "data") { var ac = activeCell(); if (ac) DESK.dataWindow(ac, null); }
    else if (S.side === "watch") paintWatch(); else if (S.side === "objects") refreshObjects();
    else if (S.side === "trade") paintPractice(); else if (S.side === "alerts" && AL) { AL.paintSide(true); refreshAlerts(); }
    else if (SU) { SU.paint(); SU.refresh(); }
  }
  /** The watchlist (round 5 Phase 4): assets/workstation/watch.js. */
  function paintWatch() { if (WL) { WL.paint(); WL.quoteTick(); } }
  function quoteTick() { if (WL) WL.quoteTick(true); }
  function pickSymbol(sym) {
    sym = String(sym || "").toUpperCase().trim();
    if (!SYMS[sym]) { toast("unknown symbol " + sym, true); return; }
    if (S.sync.symbol) { cells.forEach(function (c) { c.setSymbol(sym); }); broadcast({ type: "symbol", symbol: sym }); }
    else activeCell().setSymbol(sym);
    if (S.side === "watch" && WL) WL.paint();
  }
  function refreshObjects() {
    if (S.side !== "objects") return;
    var c = activeCell(), w = $("sideObjects"); if (!c || !c.dm) return;
    var list = c.dm.drawings();
    if (!list.length) { w.innerHTML = "<div class='row small muted'>No drawings on " + esc(c.cfg.symbol) + ". They are saved per symbol in workspace/drawings/" + esc(c.cfg.symbol) + ".json (UTC).</div>"; return; }
    w.innerHTML = list.map(function (d) {
      var t = d.points && d.points[0] ? C.fmtTime(d.points[0].time - OFF, OFF) : "";
      var tfc = "<span class='tfc" + (d.tf ? "" : " none") + "' title='" + (d.tf ? "drawn on " + esc(d.tf) + (d.at ? " · " + esc(C.fmtTime(d.at, OFF)) : "") :
        "timeframe not recorded (drawn before ChartLab 0.20.0)") + "'>" + esc(d.tf || "–") + "</span>";
      return "<div class='ob' data-id='" + esc(d.id) + "'><span class='k'>" + esc(d.name || KIND_LABEL[d.kind] || d.kind) + " " + tfc + " <span class='muted'>" + t + "</span></span>" +
        "<a data-a='vis' title='Show / hide'>" + (d.hidden ? "○" : "●") + "</a><a data-a='lock' title='Lock'>" + (d.locked ? "🔒" : "🔓") +
        "</a><a data-a='del' title='Remove'>✕</a></div>";
    }).join("");
    Array.prototype.forEach.call(w.querySelectorAll(".ob"), function (r) {
      var id = r.dataset.id;
      r.querySelector(".k").onclick = function () {
        var d = c.dm.get(id); if (!d) return; c.dm.select([id]);
        var t = d.points[0].time - OFF; c.showRange(t - 60 * tfSec(c.cfg.tf), t + 40 * tfSec(c.cfg.tf));
      };
      Array.prototype.forEach.call(r.querySelectorAll("a"), function (a) {
        a.onclick = function () {
          var d = c.dm.get(id); if (!d) return;
          if (a.dataset.a === "del") c.dm.remove(id);
          else if (a.dataset.a === "vis") c.dm.setHidden(id, !d.hidden);
          else c.dm.update(Object.assign({}, d, { locked: !d.locked }));
        };
      });
    });
  }

  // ------------------------------------------------------------------ setups (round 5 Phase 7: setups.js)
  function openSetupFile(name, focusId) { return SU ? SU.load(name, focusId) : Promise.resolve(); }
  /** One setup on the active chart: its timeframe (unless the chart keeps its own) and its symbol's costs. */
  function showSetup(s) {
    var c = activeCell();
    if (s.tf && SYMS[s.symbol || c.cfg.symbol] && DESK.allowed(s.symbol || c.cfg.symbol, s.tf) && c.cfg.tf !== s.tf && !c.cfg.keepTf) c.cfg.tf = s.tf;
    if (s.symbol) loadCosts(s.symbol);
    return c.showSetup(s).then(function () { scheduleSave(); paintHeader(); });
  }
  function pasteSetups() {
    modal("Paste setup rows", "<p class='muted'>A JSON list of rows (or {clock, symbol, timeframe, rows}). Keys as `run.py rows`: dir, entry_time, entry_price, stop, target, zone, exit_time, exit_price, net, net_unit, label, id, symbol.</p>" +
      "<div class='form'><span>Clock of the times</span><select id='pClock'><option value=''>— required —</option><option value='ftmo'>ftmo (FTMO server time)</option><option value='utc'>utc</option><option value='myt'>myt</option></select>" +
      "<span>Symbol (default)</span><input id='pSym' value='" + esc(activeCell().cfg.symbol) + "'><span>Timeframe</span><input id='pTf' value='" + esc(activeCell().cfg.tf) + "'></div>" +
      "<textarea id='pRows' placeholder='[{\"dir\":\"long\",\"entry_time\":\"2026-11-20 10:15\",\"entry_price\":1.085,\"stop\":1.083,\"target\":1.089}]'></textarea>" +
      "<p><button class='tb on' id='pGo'>Show</button> <span id='pErr' style='color:var(--down)'></span></p>");
    $("pGo").onclick = function () {
      var doc; try { doc = JSON.parse($("pRows").value); } catch (e) { $("pErr").textContent = "not JSON: " + e.message; return; }
      if (Array.isArray(doc)) doc = { rows: doc };
      doc.clock = doc.clock || $("pClock").value; doc.symbol = doc.symbol || $("pSym").value.toUpperCase(); doc.timeframe = doc.timeframe || $("pTf").value.toUpperCase();
      post("/api/setups/parse", doc).then(function (j) {
        closeModal(); S.side = "setups"; S.sideOpen = true; paintSide();
        if (SU) SU.setPasted(j);
      }).catch(function (e) { $("pErr").textContent = e.message; });
    };
  }


  // ------------------------------------------------------------------ indicators UI
  function indicatorsModal() {
    var c = activeCell();
    modal("Indicators · " + c.cfg.symbol + " " + c.cfg.tf, "<div class='cat'>" + Object.keys(C.INDICATORS).map(function (id) {
      var d = C.INDICATORS[id], p = Object.keys(d.params).map(function (k) { return k + " " + d.params[k]; }).join(", ");
      return "<span><b>" + esc(d.name) + "</b> <span class='muted'>" + esc(p) + " · " + (d.pane === "own" ? "own pane" : "on price") + "</span></span><button class='tb' data-id='" + id + "'>Add</button>";
    }).join("") + "</div><p class='muted'>Computed in the page from the bars on the chart (bar i reads bars up to i only; tested). In replay they see only the revealed bars.</p>" +
      (cells.length > 1 ? "<p class='muted'>" + (S.sync.inds ? "Sync &gt; Indicators &amp; chart type is on: every chart of this window gets the same indicators."
        : "Sync &gt; Indicators &amp; chart type is off: this chart only. <button class='tb' id='iAll'>Copy this chart's indicators to all charts</button>") + "</p>" : ""));
    Array.prototype.forEach.call(document.querySelectorAll("#mBody button[data-id]"), function (b) {
      b.onclick = function () { addIndicator(c, b.dataset.id); };
    });
    if ($("iAll")) $("iAll").onclick = function () { copyToAll(false); toast("indicators copied to every chart"); };
  }
  function addIndicator(c, id) {
    var d = C.INDICATORS[id]; if (!d || !c) return;
    c.cfg.inds.push({ id: id, params: JSON.parse(JSON.stringify(d.params)), on: true, color: PAL[c.cfg.inds.length % PAL.length] });
    c.rebuildInds(); syncLook(c, "inds"); scheduleSave(); toast(d.name + " added");
  }
  function editIndicator(c, k) {
    var ind = c.cfg.inds[k], d = C.INDICATORS[ind.id];
    modal(d.name + " settings", "<div class='form'>" + Object.keys(ind.params).map(function (p) {
      return "<span>" + esc(p) + "</span><input data-p='" + p + "' type='number' step='any' value='" + ind.params[p] + "'>";
    }).join("") + "<span>Colour</span><input id='iCol' type='color' value='" + (ind.color || "#2962ff") + "'></div><p><button class='tb on' id='iOk'>Apply</button></p>");
    $("iOk").onclick = function () {
      Array.prototype.forEach.call(document.querySelectorAll("#mBody input[data-p]"), function (i) {
        var v = +i.value; if (isFinite(v) && v > 0) ind.params[i.dataset.p] = Math.round(v * 1000) / 1000;
      });
      ind.color = $("iCol").value; c.rebuildInds(); syncLook(c, "inds"); scheduleSave(); closeModal();
    };
  }
  function modal(title, html) { $("mTitle").textContent = title; $("mBody").innerHTML = html; $("modal").classList.remove("hide"); }
  function closeModal() { if (DS && DS.onModalClose) DS.onModalClose(); $("modal").classList.add("hide"); $("mBody").innerHTML = ""; }

  // ------------------------------------------------------------------ go to / export / layout / sync / windows
  function gotoDate() {
    modal("Go to date", "<div class='form'><span>Date (" + S.tz + ")</span><input id='gDate' placeholder='YYYY-MM-DD HH:MM'></div><p><button class='tb on' id='gGo'>Go</button> <span id='gErr' style='color:var(--down)'></span></p>");
    var i = $("gDate"); i.focus();
    function go() {
      var t = C.parseTime(i.value, OFF); if (!isFinite(t)) { $("gErr").textContent = "use YYYY-MM-DD or YYYY-MM-DD HH:MM"; return; }
      closeModal();
      (S.sync.time ? cells : [activeCell()]).forEach(function (c) { c.load(t); });
    }
    $("gGo").onclick = go; i.onkeydown = function (e) { if (e.key === "Enter") go(); };
  }
  function exportStatic(noOpen) {
    var c = activeCell(), v = c.visibleUtc(); if (!v) return Promise.resolve(null);
    var tfs = [], zones = [], trades = [];
    cells.forEach(function (x) { if (x.cfg.symbol === c.cfg.symbol && tfs.indexOf(x.cfg.tf) < 0) tfs.push(x.cfg.tf); });
    ["H1", "H4", "D1"].forEach(function (tf) { if (tfs.indexOf(tf) < 0) tfs.push(tf); });
    c.exportDrawings().forEach(function (d) {
      var p = d.points || [];
      if (d.kind === "rectangle" && p.length >= 2) zones.push({ start: Math.min(p[0].time, p[1].time), end: Math.max(p[0].time, p[1].time),
        low: Math.min(p[0].price, p[1].price), high: Math.max(p[0].price, p[1].price), label: d.name || d.text || "", color: (d.style && d.style.color) || "#2962ff" });
      else if ((d.kind === "horizontal-line" || d.kind === "horizontal-ray") && p.length) zones.push({ start: v.from, end: v.to, low: p[0].price, high: p[0].price,
        style: "line", label: d.name || d.text || "", color: (d.style && d.style.color) || "#2962ff" });
      else if ((d.kind === "long-position" || d.kind === "short-position") && p.length && d.style) {
        var dir = d.kind === "long-position" ? 1 : -1;
        trades.push({ dir: dir > 0 ? "long" : "short", entryTime: p[0].time, entryPrice: p[0].price,
          sl: p[0].price - dir * d.style.stopLevel, tp: p[0].price + dir * d.style.profitLevel });
      }
    });
    var s = c.setup;
    if (s) {
      (s.zones || []).forEach(function (z) { zones.push(z); });
      trades.push({ dir: s.dir, entryTime: s.entry_time, entryPrice: s.entry_price, sl: s.stop, tp: s.target, exitTime: s.exit_time,
        exitPrice: s.exit_price, net: s.net, netUnit: s.net_unit || undefined });
    }
    var name = c.cfg.symbol + "_" + c.cfg.tf + "_" + C.fmtTime(v.from, OFF).replace(/[^0-9]/g, "").slice(0, 12);
    toast("exporting…");
    return post("/api/export", { symbol: c.cfg.symbol, timeframes: tfs, default_tf: c.cfg.tf, from: Math.round(v.from), to: Math.round(v.to), zones: zones,
      trades: trades.map(function (t) { var o = {}; Object.keys(t).forEach(function (k) { if (t[k] != null) o[k] = t[k]; }); return o; }),
      name: name, tz: S.tz, title: c.cfg.symbol + " " + c.cfg.tf, pre_clean: S.preClean }).then(function (j) {
      toast("static page: " + j.path + (j.skipped.length ? " (built timeframes left out: " + j.skipped.join(", ") + ")" : ""));
      if (noOpen !== true) { if (PG) PG.open({ id: "export_" + j.name, name: j.name, url: j.url }); else window.open(j.url, "_blank"); }
      return j;
    }).catch(function (e) { toast("export: " + e.message, true); throw e; });
  }
  function layoutMenu(btn) {
    var r = btn.getBoundingClientRect();
    popup(r.left, r.bottom + 4, Object.keys(LAYOUTS).map(function (k) {
      return { label: LAYOUTS[k].label, on: S.layout === k, run: function () { S.layout = k; buildGrid(); scheduleSave(); } };
    }).concat([{ label: "Triad D1 · H4 · H1 (this symbol)", run: function () { triad(["D1", "H4", "H1"]); } },
      { label: "Triad H4 · H1 · M15 (this symbol)", run: function () { triad(["H4", "H1", "M15"]); } },
      { label: "Triad W1 · D1 · H4 (this symbol)", run: function () { triad(["W1", "D1", "H4"]); } }]), "Charts on this screen");
  }
  function triad(tfs) {
    var sym = activeCell().cfg.symbol;
    var src = cloneCfg(activeCell().cfg);
    S.layout = "3c"; S.cells = tfs.map(function (tf) { var o = cloneCfg(src, tf); o.symbol = sym; return o; });
    cells.forEach(function (c) { c.destroy(); }); cells = [];
    S.sync.crosshair = true; buildGrid(); scheduleSave();
  }
  function syncMenu(btn) {
    var r = btn.getBoundingClientRect(), k = [["crosshair", "Crosshair (by time, every chart and window)"], ["time", "Scroll / zoom (same time window)"],
      ["symbol", "Symbol (all charts follow the symbol you pick)"], ["replay", "Replay time (every chart and window)"],
      ["inds", "Indicators & chart type (every chart of this window)"]];
    popup(r.left, r.bottom + 4, k.map(function (x) {
      return { label: (S.sync[x[0]] ? "☑ " : "☐ ") + x[1], run: function () {
        S.sync[x[0]] = !S.sync[x[0]];
        if (x[0] === "inds" && S.sync.inds) copyToAll(true);          // on: every chart takes the active chart's
        scheduleSave(); syncMenu(btn);
      } };
    }).concat([{ label: (S.preClean ? "☑ " : "☐ ") + "Show pre-clean years (FX 2020-21, context only)", run: function () {
      S.preClean = !S.preClean; cells.forEach(function (c) { c.load(null); }); scheduleSave(); } }]), "Sync and data");
  }
  function openWindow() {
    var n = 2; while (localStorage.getItem("chartlab.ws.w" + n + ".open") === "1" && n < 9) n++;
    window.open("/?win=w" + n, "chartlab_w" + n, "width=1400,height=850");
  }
  function onBroadcast(m) {
    if (!m || m.win === WIN) return;
    if (m.type === "cross" && S.sync.crosshair) { syncCross(null, m.t, m.symbol ? m.price : null); }
    else if (m.type === "symbol" && S.sync.symbol) cells.forEach(function (c) { c.setSymbol(m.symbol); });
    else if (m.type === "drawings") cells.forEach(function (c) {
      if (c.drawSym === m.symbol && !c.dTimer && !c.conflict && c.drawRev !== m.rev) { c.drawSym = null; c.loadDrawings(); }
    });
    else if (m.type === "editing") showPresence(m.symbol, m.win);
    else if (m.type === "alerts") refreshAlerts();
    else if (m.type === "watch" && WL) WL.onBroadcast(m);
    else if (m.type === "look") {
      S.look = Object.assign(lookDefaults(), m.look); S.sessions = m.sessions || S.sessions; S.levels = m.levels || S.levels;
      applyLookAll(); scheduleSave();
    }
    else if (m.type === "replay" && S.sync.replay) {
      if (m.cursor == null) { if (R) replayExit(true); }
      else if (!R || R.cursor == null) replayTo(m.cursor, true);
      else if (R.cursor !== m.cursor) replayStep(m.cursor, true);
    }
  }
  function help() {
    modal("ChartLab Workstation", "<div class='keys'>" + [["Alt+G", "go to a date"], ["Alt+R", "back to the latest bars"], ["Esc", "cursor; cancel a drawing"],
      ["Del / Backspace", "remove the selected drawing"], ["Ctrl+Z / Ctrl+Y", "undo / redo drawings"], ["/", "indicators"], ["Shift+R", "replay"],
      ["Shift+B / Shift+S", "replay: practice buy / sell (Trade tab)"], ["Alt+A", "new alert"], ["Alt+Enter", "maximise / restore the active chart"],
      ["Right-click", "alert at a price, line, orders in replay, screenshot, show / hide"],
      ["Space", "replay: play / pause"], ["Shift+→", "replay: one step"], ["[ and ]", "previous / next setup"], ["← →", "pan one bar"],
      ["+ / −", "zoom"], ["Shift (drawing)", "45° / square, magnet off"], ["Ctrl (drawing)", "invert the magnet; Ctrl+drag clones"],
      ["a digit", "the timeframe box: 90, 4h, 2d, 3w, 3mn, 1y (Enter)"], ["a letter", "symbol search (arrows, Enter)"],
      ["Shift+F", "Focus mode: only the charts (Esc leaves; full screen in Settings)"]].map(function (k) {
      return "<b>" + k[0] + "</b><span>" + k[1] + "</span>"; }).join("") + "</div>" +
      "<p class='muted'>Bars: priceData only (FTMO BID, server clock converted to UTC), the verified-clean years from 2022. Built timeframes (M2..H12, and any " +
      "typed one: M7, H5, D2, W2, MN3, Y1, ...) are binned from priceData's M1 / D1 / W1 / MN on the FTMO server clock, on fixed anchors. A chart is a picture, not evidence: nothing here checks a system for look-ahead.</p>" +
      "<p class='muted'>Drawings: workspace/drawings/&lt;SYMBOL&gt;.json (UTC). Setups: workspace/setups/*.json. Exports: workspace/exports/. " +
      "Position tools add the net R after priceData's FTMO costs (market entry: the target pays 1 market fill, the stop 2).</p>" +
      "<p class='muted'>Alerts are checked by the server on priceData M1 BID bars, so they fire when priceData gets the bar " +
      "(update_data.py), with this page closed too. Practice trades: workspace/practice/. Alert settings: workspace/alerts/ (git-ignored).</p>" +
      // The chart library's licence asks for its NOTICE and a link to tradingview.com where users can see them; the
      // logo on every chart was one way, this About line is the other (owner 2026-12-07: the logo off).
      "<p class='muted about'>Charts: <b>TradingView Lightweight Charts™</b> 5.3, Copyright (c) 2025 TradingView, Inc., " +
      "<a href='https://www.tradingview.com/' target='_blank' rel='noopener'>https://www.tradingview.com/</a> (Apache-2.0, lib/NOTICE-lightweight-charts.txt). " +
      "Drawing tools: lightweight-charts-drawing 0.11.2 (MIT).</p>");
  }

  // ------------------------------------------------------------------ replay (one UTC cursor for every chart)
  /*
   * R.cursor = the replay time (UTC, minute aligned): every M1 bar that OPENS before it is revealed (it has closed by
   * then). Each chart shows its timeframe's bars that opened before the bar still forming (fetched with before=), plus
   * that forming bar, folded from the revealed M1 by the server's bins (cut on the FTMO server clock). Nothing at or
   * after the cursor is put on a chart. One M1 buffer per symbol is shared by its charts and only grows IN PLACE
   * (C.Folder keeps references to its arrays).
   */
  var BUF_MAX = 150000, DAY = 86400;
  function replayToggle() {
    if (R) { replayExit(); return; }
    R = { cursor: null, picking: true, playing: false, buf: {}, timer: null, gen: 0 };
    $("replayBar").classList.remove("hide"); $("rpPick").classList.add("armed");
    toast("Replay: click a bar to start there, or type a date");
    cells.forEach(function (c) { c.legendBar(null); });
  }
  function replayStart(t) {
    var p = replayTo(Math.floor(t / 60) * 60, false);
    R.anchor = R.cursor; R.win = null; paintReplay();             // the scrub slider centres on the start
    return p;
  }
  /** Jump every chart to cursor t (UTC seconds, minute aligned): fresh buffers, every chart rebuilt. Practice trades
   *  walk the skipped bars (forward) or start a new session (backward). */
  function replayTo(t, fromRemote) {
    if (!R) { R = { cursor: null, picking: false, playing: false, buf: {}, timer: null, gen: 0 }; $("replayBar").classList.remove("hide"); }
    replayPause();
    R.cursor = Math.floor(t / 60) * 60; R.buf = {}; R.gen++; R.picking = false;
    $("rpPick").classList.remove("armed");
    var jobs = cells.map(function (c) { return replayAddCell(c); });
    if (PR) jobs.push(practiceJump(R.cursor));
    paintReplay();
    if (!fromRemote && S.sync.replay) broadcast({ type: "replay", cursor: R.cursor });
    return Promise.all(jobs);
  }
  function replayTfs(sym) {
    var o = []; cells.forEach(function (c) { if (c.cfg.symbol === sym && o.indexOf(c.cfg.tf) < 0) o.push(c.cfg.tf); }); return o;
  }
  function binsUrl(sym, tfs, from, to) {
    return "/api/bins?symbol=" + sym + "&tfs=" + tfs.join(",") + "&from=" + from + "&to=" + to + (S.preClean ? "&pre_clean=1" : "") + "&fmt=bin";
  }
  function pushAll(dst, src) { for (var i = 0; i < src.length; i += 8192) Array.prototype.push.apply(dst, src.slice(i, i + 8192)); }
  /** The symbol's M1 buffer, reaching back past the start of every forming bar of its charts. One fetch at a time. */
  function replayBuffer(sym) {
    var b = R.buf[sym], tfs = replayTfs(sym), cur = R.cursor, gen = R.gen;
    if (b && b.then) return b.then(function () { return R && R.gen === gen ? replayBuffer(sym) : null; });
    var back = Math.min(Math.max.apply(null, tfs.map(tfSec).concat([DAY])), 32 * DAY) + DAY;
    if (b && tfs.every(function (tf) { return b.bins[tf]; }) && b.from <= cur - back && b.to >= cur + DAY) return Promise.resolve(b);
    var from = cur - back, to = cur + 7 * DAY;
    var p = api(binsUrl(sym, tfs, from, to)).then(function (j) {
      var nb = { sym: sym, tfs: tfs, from: from, to: to, m: { t: j.t, o: j.o, h: j.h, l: j.l, c: j.c, v: j.v }, bins: j.bins,
        heads: j.heads || {} };
      if (R && R.gen === gen) R.buf[sym] = nb;
      return nb;
    }, function (e) { if (R && R.buf[sym] === p) delete R.buf[sym]; throw e; });
    R.buf[sym] = p;
    return p;
  }
  /** Grow a buffer forward to `until` (at most 35 days a request), in place. */
  function extendBuffer(b, until) {
    if (b.to >= until) return Promise.resolve(b);
    var to = Math.min(Math.max(until, b.to + 7 * DAY), b.to + 35 * DAY);
    return api(binsUrl(b.sym, b.tfs, b.to, to)).then(function (j) {
      ["t", "o", "h", "l", "c", "v"].forEach(function (k) { pushAll(b.m[k], j[k]); });
      b.tfs.forEach(function (tf) { pushAll(b.bins[tf], j.bins[tf]); });
      b.to = to;
      return b.to >= until ? b : extendBuffer(b, until);
    });
  }
  /** (Re)build one chart at the cursor: closed bars from the feed + the forming bar folded from revealed M1. */
  function replayAddCell(c) {
    if (!R || R.cursor == null) return Promise.resolve();
    var tf = c.cfg.tf, cur = R.cursor, ver = (c.ver = (c.ver || 0) + 1);
    c.setBusy(true);
    return replayBuffer(c.cfg.symbol).then(function (b) {
      if (!b || ver !== c.ver) return;
      var m = b.m, bins = b.bins[tf], k = C.lastAtOrBefore(m.t, cur - 60);      // the last revealed M1
      var formingOpen = k >= 0 ? bins[k] : cur;
      return api(c.url("&before=" + formingOpen + "&limit=" + PAGE)).then(function (j) {
        if (ver !== c.ver) return;
        c.B = { t: j.t, o: j.o, h: j.h, l: j.l, c: j.c, v: j.v }; c.moreOld = j.more; c.moreNew = false;
        var first = k;
        while (first > 0 && bins[first - 1] === formingOpen) first--;
        // a bar that began before the buffer (MN3, Y1: longer than its 33 days) starts from the server's head of it
        c.fold = { folder: new C.Folder(m, bins, first <= 0 ? b.heads[tf] : null), next: first < 0 ? 0 : first, buf: b };
        replayAdvanceCell(c, cur);
        c.series.applyOptions({ priceFormat: priceFormat(c.cfg.symbol) });
        c.setData(false); c.drawSetup(); c.showLatestReplay();
        c.loadLevels(); c.paintWatermark(); paintAlertLines(c); paintTradeLines(c);
        if (c.drawSym !== c.cfg.symbol) c.loadDrawings();
        c.notesSoon(); paintHeader();
      });
    }).catch(function (e) { toast("replay: " + e.message, true); }).then(function () { c.setBusy(false); });
  }
  Cell.prototype.showLatestReplay = function () {
    var n = this.B.t.length;
    this.chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - 120), to: n + 25 });
  };
  /** Fold the cell's M1 that open before `cursor` into its bars; returns how many M1 were folded. */
  function replayAdvanceCell(c, cursor) {
    var f = c.fold; if (!f) return 0;
    var m = f.buf.m, B = c.B, changed = 0;
    while (f.next < m.t.length && m.t[f.next] < cursor) {
      var fb = f.folder.push(f.next++).forming, n = B.t.length;
      if (n && B.t[n - 1] === fb.time) {
        B.o[n - 1] = fb.open; B.h[n - 1] = fb.high; B.l[n - 1] = fb.low; B.c[n - 1] = fb.close; B.v[n - 1] = fb.volume;
      } else if (!n || fb.time > B.t[n - 1]) {
        B.t.push(fb.time); B.o.push(fb.open); B.h.push(fb.high); B.l.push(fb.low); B.c.push(fb.close); B.v.push(fb.volume);
      }
      changed++;
    }
    return changed;
  }
  /** The cursor after one step (null at the end of the data): with "1 bar", the bar holding the next unrevealed M1 of
   *  the active chart is completed (cursor = the open of the M1 after it); otherwise a fixed number of minutes. */
  function replayNext() {
    var unit = $("rpUnit").value, a = activeCell(), b = R.buf[a.cfg.symbol];
    if (!b || b.then || !b.bins[a.cfg.tf]) return R.cursor + (unit === "tf" ? tfSec(a.cfg.tf) : +unit);
    var m = b.m, i = C.lastAtOrBefore(m.t, R.cursor - 60) + 1;
    if (i >= m.t.length) return null;
    if (unit !== "tf") return R.cursor + (+unit);
    var bins = b.bins[a.cfg.tf], nb = bins[i];
    for (var j = i; j < m.t.length; j++) if (bins[j] !== nb) return m.t[j];
    return m.t[m.t.length - 1] + 60;
  }
  /** Make every symbol's buffer reach `until`; a buffer missing a timeframe is fetched again (its charts rebuild). */
  function ensureBuffers(until) {
    var syms = []; cells.forEach(function (c) { if (syms.indexOf(c.cfg.symbol) < 0) syms.push(c.cfg.symbol); });
    return Promise.all(syms.map(function (sym) {
      return replayBuffer(sym).then(function (b) { return b ? extendBuffer(b, until) : null; });
    }));
  }
  /** One step, or (target given, from another window) straight to that cursor. */
  function replayStep(target, fromRemote) {
    if (!R || R.cursor == null || R.stepping) return Promise.resolve();
    if (target != null && target < R.cursor) return replayTo(target, true);
    R.stepping = true;
    var a = activeCell(), unit = $("rpUnit").value, gen = R.gen;
    var horizon = target != null ? target + DAY : R.cursor + Math.min(2 * (unit === "tf" ? tfSec(a.cfg.tf) : +unit) + 3 * DAY, 35 * DAY);
    return ensureBuffers(horizon).then(function () {
      if (!R || R.gen !== gen) return;
      var next = target != null ? Math.floor(target / 60) * 60 : replayNext();
      if (next == null) { replayPause(); toast("Replay: end of the data"); return; }
      R.cursor = next;
      cells.forEach(function (c) {
        if (!c.fold || c.fold.buf !== R.buf[c.cfg.symbol]) { replayAddCell(c); return; }   // its buffer was replaced
        var n0 = c.B.t.length;
        if (!replayAdvanceCell(c, R.cursor)) return;
        if (c.B.t.length - n0 > 50) c.setData(true);
        else c.applyTail(Math.max(0, n0 - 1));               // the forming bar and the bars it completed only
        c.drawSetup(); c.computeOverlay(); c.loadLevels();
      });
      var big = Object.keys(R.buf).some(function (k) { var b = R.buf[k]; return b && !b.then && b.m.t.length > BUF_MAX; });
      paintReplay();
      if (!fromRemote && S.sync.replay) broadcast({ type: "replay", cursor: R.cursor });
      var cur = R.cursor;
      return (PR ? practiceAdvance(cur) : Promise.resolve()).then(function () {
        if (big && R && R.cursor === cur) return replayTo(cur, true);   // start a fresh, small buffer
      });
    }).catch(function (e) { toast("replay: " + e.message, true); replayPause(); })
      .then(function () { if (R) R.stepping = false; });
  }
  function replayPlay() {
    if (!R || R.cursor == null) return;
    if (R.playing) { replayPause(); return; }
    R.playing = true; $("rpPlay").innerHTML = "&#10074;&#10074;";
    (function tick() {
      if (!R || !R.playing) return;
      var t0 = Date.now();
      replayStep().then(function () {
        if (R && R.playing) R.timer = setTimeout(tick, Math.max(0, 1000 / (+$("rpSpeed").value || 1) - (Date.now() - t0)));
      });
    })();
  }
  function replayPause() { if (!R) return; R.playing = false; clearTimeout(R.timer); $("rpPlay").innerHTML = "&#9654;"; }
  function replayExit(fromRemote) {
    if (!R) return;
    replayPause(); R = null;
    if (PR) {                                                       // practice lives only in replay: save and close it
      if (PR.seq) { practiceSave(true); toast("practice session saved: workspace/practice/" + PR.name + ".json"); }
      PR = null; paintPractice();
    }
    $("replayBar").classList.add("hide");
    cells.forEach(function (c) { c.fold = null; c.load(null); });
    if (!fromRemote && S.sync.replay) broadcast({ type: "replay", cursor: null });
  }
  function paintReplay() {
    $("rpTime").textContent = R && R.cursor != null ? "at " + C.fmtTime(R.cursor, OFF) + " " + S.tz + " (bars opening before it are shown)" : "";
    if (R) paintScrub();
    paintPractice();
  }

  // ------------------------------------------------------------------ replay scrub slider
  /** The slider spans a window around where the replay started (a quarter before, three quarters after): 500 bars of
   *  the active chart, or the span picked. Dragging jumps the cursor there: forward up to two days by folding the M1
   *  bars in (practice trades walk them too), further or backwards by rebuilding every chart at the new cursor. */
  function scrubWindow() {
    if (!R || R.cursor == null) return null;
    var span = S.rpSpan && S.rpSpan !== "auto" ? +S.rpSpan : Math.max(6 * 3600, 500 * tfSec(activeCell().cfg.tf));
    if (R.win && R.win.span === span && R.cursor >= R.win.from && R.cursor <= R.win.to) return R.win;
    var a = R.win ? R.cursor : (R.anchor != null ? R.anchor : R.cursor);
    R.win = { from: Math.floor((a - span * 0.25) / 60) * 60, to: Math.floor((a + span * 0.75) / 60) * 60, span: span };
    return R.win;
  }
  function paintScrub() {
    var w = scrubWindow(), s = $("rpScrub");
    s.disabled = !w; if (!w) { $("rpWin").textContent = ""; return; }
    if (!R.scrubbing) s.value = String(Math.round((R.cursor - w.from) / (w.to - w.from) * 1000));
    $("rpWin").textContent = C.fmtTime(w.from, OFF) + " … " + C.fmtTime(w.to, OFF);
  }
  function paintScrubLabel() {
    if (R && R.scrubbing && scrubWindow()) $("rpTime").textContent = "to " + C.fmtTime(scrubTarget(), OFF) + " " + S.tz + " …";
  }
  function scrubTarget() {
    var w = scrubWindow(); return Math.floor((w.from + (+$("rpScrub").value) / 1000 * (w.to - w.from)) / 60) * 60;
  }
  function scrubApply(t, done) {
    if (!R) return;
    R.scrubPending = t; if (done) R.scrubDone = true;
    if (R.scrubBusy) return;
    (function next() {
      if (!R) return;
      if (R.scrubPending == null) { if (R.scrubDone) { R.scrubbing = false; R.scrubDone = false; paintReplay(); } return; }
      var target = R.scrubPending; R.scrubPending = null; R.scrubBusy = true;
      var p = target === R.cursor ? Promise.resolve() : (target > R.cursor && target - R.cursor <= 2 * DAY ? replayStep(target) : replayTo(target));
      p.then(function () { if (R) R.scrubBusy = false; next(); }, function () { if (R) R.scrubBusy = false; next(); });
    })();
  }

  // ------------------------------------------------------------------ practice trades (replay only)
  /*
   * PR = the practice session: one C.Practice book per symbol (each with that symbol's priceData costs), PR.at = the
   * cursor up to which every book has been walked (all M1 bars opening before it). An order placed at cursor T acts
   * from the M1 bar opening at T, the first one not shown yet. Going back in time archives the session (its journal
   * is saved in workspace/practice) and starts a new one: a trade cannot be taken twice.
   */
  var PR = null;
  function practiceNew(reason) {
    if (PR && PR.seq) practiceSave(true);
    var d = new Date(), name = "practice_" + d.getFullYear() + p2(d.getMonth() + 1) + p2(d.getDate()) + "_" + p2(d.getHours()) + p2(d.getMinutes()) + p2(d.getSeconds());
    PR = { name: name, created: Math.floor(Date.now() / 1000), books: {}, seq: 0, at: R && R.cursor != null ? R.cursor : null, costs: {} };
    if (reason) toast("practice: " + reason + "; a new session starts (the last one is saved in workspace/practice)", true);
    paintPractice(); cells.forEach(function (c) { paintTradeLines(c); c.paintMarkers(); });
  }
  function p2(n) { return n < 10 ? "0" + n : "" + n; }
  function liveOrder(o) { return o.status === "pending" || o.status === "open" || o.status === "closing"; }
  function practiceOrders() {
    var out = []; if (!PR) return out;
    Object.keys(PR.books).forEach(function (s) { out = out.concat(PR.books[s].orders); });
    return out.sort(function (a, b) { return a.id - b.id; });
  }
  function book(sym) {
    if (PR.books[sym]) return PR.books[sym];
    var c = COSTS[sym], info = SYMS[sym];
    var cost = { pip: info.pip, spread: c.spread_pip, slip: c.slippage_pip_per_fill || 0, comm: c.commission_line || [c.commission_pip, 0] };
    PR.costs[sym] = cost;
    return (PR.books[sym] = new C.Practice(cost));
  }
  /** The last revealed BID close of `sym` (from the replay buffer, else the chart). */
  function lastPrice(sym) {
    var b = R && R.buf[sym];
    if (b && !b.then && R.cursor != null) { var i = C.lastAtOrBefore(b.m.t, R.cursor - 60); if (i >= 0) return b.m.c[i]; }
    for (var k = 0; k < cells.length; k++) if (cells[k].cfg.symbol === sym && cells[k].B.t.length) return cells[k].B.c[cells[k].B.c.length - 1];
    return null;
  }
  function atrPips(c) {
    var B = c.B, n = B.t.length, pip = (SYMS[c.cfg.symbol] || {}).pip; if (n < 20 || !pip) return null;
    var a = C.atr(B.h.slice(-200), B.l.slice(-200), B.c.slice(-200), 14), v = a[a.length - 1];
    return v ? Math.max(1, Math.round(2 * v / pip * 10) / 10) : null;
  }
  function placeOrder(side, type, price, opt) {
    if (!R || R.cursor == null) { toast("practice trades run in replay: start one first (Shift+R)", true); return null; }
    var c = activeCell(), sym = c.cfg.symbol;
    if (COSTS[sym] && COSTS[sym].pending) { toast("practice trades need priceData's FTMO costs: " + COSTS[sym].why, true); return null; }
    if (!COSTS[sym] || !COSTS[sym].commission_line) { loadCosts(sym, true); toast("loading " + sym + " costs, try again in a moment", true); return null; }
    if (!PR) practiceNew();
    if (PR.walking) { toast("practice: still walking the last step, try again in a moment", true); return null; }
    if (PR.at == null || PR.at < R.cursor) PR.at = R.cursor;          // nothing live (or nothing walked yet)
    type = type || ($("trType") && $("trType").value) || "market";
    var slP = opt && opt.slPips != null ? +opt.slPips : parseFloat($("trSl") ? $("trSl").value : "");
    var tpP = opt && opt.tpPips != null ? +opt.tpPips : parseFloat($("trTp") ? $("trTp").value : "");
    if (!(slP > 0)) slP = atrPips(c);
    var o = { id: PR.seq + 1, symbol: sym, side: side, type: type, slPips: slP, tpPips: tpP > 0 ? tpP : null, at: R.cursor };
    if (type !== "market") o.price = price != null ? +price : parseFloat($("trPrice") ? $("trPrice").value : "");
    try { book(sym).place(o); } catch (e) { toast("practice: " + e.message, true); return null; }
    PR.seq = o.id;
    if ($("trType")) { S.trade = { type: $("trType").value, slPips: $("trSl").value, tpPips: $("trTp").value }; scheduleSave(); }
    toast("#" + o.id + " " + (side > 0 ? "buy" : "sell") + " " + type + (type !== "market" ? " at " + fmtP(o.price, sym) : "") +
      " placed: it acts from the next M1 bar (" + C.fmtTime(R.cursor, OFF) + ")");
    practiceChanged();
    return o.id;
  }
  function practiceChanged() {
    paintPractice(); cells.forEach(function (c) { paintTradeLines(c); c.paintMarkers(); }); practiceSave();
  }
  /** Walk every book's live orders over the M1 bars opening in [PR.at, to). Walks run one after another (each reads
   *  PR.at when it starts), so overlapping steps and jumps never walk a bar twice. */
  function practiceAdvance(to) {
    if (!PR) return Promise.resolve();
    var pr = PR;
    pr.walking = (pr.walking || 0) + 1;
    pr.chain = (pr.chain || Promise.resolve()).then(function () { return walk(pr, to); })
      .catch(function (e) { toast("practice: " + e.message, true); })
      .then(function () { pr.walking--; });
    return pr.chain;
  }
  function walk(pr, to) {
    if (PR !== pr || pr.at == null || to <= pr.at) return null;
    var from = pr.at, syms = Object.keys(pr.books).filter(function (s) { return pr.books[s].orders.some(liveOrder); });
    if (!syms.length) { pr.at = to; paintPractice(); return null; }
    return Promise.all(syms.map(function (sym) {
      return practiceBars(sym, from, to).then(function (m) {
        if (PR !== pr) return 0;
        var bk = pr.books[sym], ev = [];
        for (var i = 0; i < m.t.length; i++) if (m.t[i] >= from && m.t[i] < to) ev = ev.concat(bk.bar(sym, { t: m.t[i], o: m.o[i], h: m.h[i], l: m.l[i], c: m.c[i] }));
        ev.forEach(function (e) { practiceToast(sym, bk.get(e.id), e); });
        return ev.length;
      });
    })).then(function (n) {
      if (PR !== pr) return;
      pr.at = to;
      if (n.some(function (x) { return x; })) practiceChanged(); else paintPractice();
    });
  }
  function practiceBars(sym, a, b) {
    var buf = R && R.buf[sym];
    if (buf && !buf.then && buf.from <= a && buf.to >= b) {
      var m = buf.m, i = C.lowerBound(m.t, a), j = C.lowerBound(m.t, b);
      return Promise.resolve({ t: m.t.slice(i, j), o: m.o.slice(i, j), h: m.h.slice(i, j), l: m.l.slice(i, j), c: m.c.slice(i, j) });
    }
    var out = { t: [], o: [], h: [], l: [], c: [] };
    function chunk(from) {
      if (from >= b) return Promise.resolve(out);
      var to = Math.min(b, from + 60 * DAY);
      return api("/api/range?symbol=" + sym + "&tf=M1&from=" + from + "&to=" + to + (S.preClean ? "&pre_clean=1" : "") + "&fmt=bin").then(function (j) {
        ["t", "o", "h", "l", "c"].forEach(function (k) { pushAll(out[k], j[k]); });
        return chunk(to);
      });
    }
    return chunk(a);
  }
  function practiceToast(sym, od, e) {
    var name = "#" + od.id + " " + (od.side > 0 ? "long" : "short") + " " + sym;
    if (e.type === "fill") toast(name + " filled at " + fmtP(e.price, sym) + " (" + C.fmtTime(e.t, OFF) + ")");
    else if (e.type === "exit") toast(name + " " + e.reason + " at " + fmtP(e.price, sym) + ": " + (od.netR >= 0 ? "+" : "") + od.netR.toFixed(2) + "R net", od.netR < 0);
    else toast(name + " rejected: " + e.reason, true);
  }
  /** Jumps: forward = walk the bars skipped; back before the walked time = archive the session. */
  function practiceJump(to) {
    if (!PR) return Promise.resolve();
    var pr = PR;
    return (pr.chain || Promise.resolve()).then(function () {      // after any walk still running
      if (PR !== pr || pr.at == null || to === pr.at) return null;
      if (to < pr.at) {
        if (practiceOrders().length) practiceNew("replay went back before " + C.fmtTime(pr.at, OFF));
        else pr.at = to;
        return null;
      }
      return practiceAdvance(to);
    });
  }
  function practiceStats() { return C.Practice.prototype.stats.call({ orders: practiceOrders() }); }
  var prSaveTimer = null;
  function practiceSave(now, keepalive) {
    if (!PR || !PR.seq) return;
    clearTimeout(prSaveTimer); prSaveTimer = null;
    var go = function () {
      prSaveTimer = null;
      var st = practiceStats(), snap = PR;
      SAVE.inflight++; paintSave();
      return put("/api/practice/" + snap.name, { name: snap.name, created: snap.created, walked_to: snap.at,
        costs: snap.costs, note: "Practice in replay on priceData M1 BID bars with priceData costs (ChartLab workstation). " +
          "Times UTC epoch seconds.", orders: practiceOrders(), stats: { n: st.n, wins: st.wins, win_rate: st.winRate,
          net_r: st.netR, net_pips: st.netPips, pf: isFinite(st.pf) ? st.pf : null, max_dd_r: st.maxDD } }, keepalive)
        .then(function () { saveState("practice", "ok"); })
        .catch(function (e) { saveState("practice", "failed", "practice journal: " + saveWhy(e), function () { practiceSave(true); }); })
        .then(function () { SAVE.inflight--; paintSave(); });
    };
    saveState("practice", "pending");
    if (now) go(); else prSaveTimer = setTimeout(go, 800);
  }
  function paintPractice() {
    var w = $("sideTrade"); if (!w || S.side !== "trade" || !S.sideOpen) return;
    var f = document.activeElement;                                 // typing in the ticket: repaint when it is left
    if (f && w.contains(f) && (f.tagName === "INPUT" || f.tagName === "SELECT")) {
      if (!f.dataset.repaint) { f.dataset.repaint = "1"; f.addEventListener("blur", function () { setTimeout(paintPractice, 0); }, { once: true }); }
      return;
    }
    var c = activeCell(), sym = c ? c.cfg.symbol : "", live = R && R.cursor != null, px = lastPrice(sym), cost = COSTS[sym];
    if (cost && cost.pending) cost = null;                       // no FTMO cost model yet: no ask, no fill (placeOrder says why)
    var sp = cost && SYMS[sym] ? cost.spread_pip * SYMS[sym].pip : 0, dflt = c ? atrPips(c) : null;
    var h = "<div class='row small'>" + (live ? "<b>" + esc(sym) + "</b>&nbsp;bid " + fmtP(px, sym) + " · ask " + (cost ? fmtP(px != null ? px + sp : null, sym) : "?") +
      " <span class='muted'>(spread " + (cost ? cost.spread_pip + " pips" : (SYMS[sym] || {}).costs_pending ? "unknown: no FTMO cost model yet" : "? pips") + ")</span>" : "<span class='muted'>Practice trades run in replay (Shift+R). Orders fill on the next M1 bar with priceData's FTMO costs.</span>") + "</div>";
    h += "<div class='ticket'><select id='trType'><option value='market'>Market</option><option value='limit'>Limit</option><option value='stop'>Stop</option></select>" +
      "<input id='trPrice' placeholder='price' title='Limit / stop price'>" +
      "<label>SL <input id='trSl' placeholder='" + (dflt ? dflt : "pips") + "' title='Stop, pips from the fill (empty: 2 x ATR14)'></label>" +
      "<label>TP <input id='trTp' placeholder='pips' title='Target, pips from the fill (empty: none)'></label></div>" +
      "<div class='row'><button class='tb buy' id='trBuy'" + (live ? "" : " disabled") + ">Buy</button><button class='tb sell' id='trSell'" + (live ? "" : " disabled") + ">Sell</button></div>";
    var orders = practiceOrders(), open = orders.filter(liveOrder), done = orders.filter(function (o) { return !liveOrder(o); }).reverse();
    if (open.length) h += "<div class='hd'>Open and pending</div>" + open.map(function (o) {
      var f = o.status === "open" || o.status === "closing", m = f && lastPrice(o.symbol) != null ? PR.books[o.symbol].mark(o, lastPrice(o.symbol)) : null;
      return "<div class='po' data-id='" + o.id + "'><span class='d " + (o.side > 0 ? "long" : "short") + "'>" + (o.side > 0 ? "L" : "S") + "</span>#" + o.id + " " + esc(o.symbol) +
        " " + (f ? "@ " + fmtP(o.fill.price, o.symbol) : o.type + " " + fmtP(o.price, o.symbol)) +
        (m ? " <b class='" + (m.r >= 0 ? "up" : "dn") + "'>" + (m.r >= 0 ? "+" : "") + m.r.toFixed(2) + "R</b>" : " <span class='muted'>" + o.status + "</span>") +
        "<div class='pe'>SL <input data-k='sl' value='" + (o.sl != null ? fmtP(o.sl, o.symbol) : o.slPips + "p") + "'" + (o.sl == null ? " disabled" : "") + ">" +
        " TP <input data-k='tp' value='" + (o.tp != null ? fmtP(o.tp, o.symbol) : (o.tpPips ? o.tpPips + "p" : "")) + "'" + (o.sl == null ? " disabled" : "") + ">" +
        (f ? "<a data-a='be' title='Stop to the fill price'>BE</a>" : "") + "<a data-a='x'>" + (f ? "Close" : "Cancel") + "</a></div></div>";
    }).join("");
    var st = practiceStats();
    if (st.n) h += "<div class='hd'>Closed: " + st.n + " · win " + Math.round(st.winRate * 100) + "% · <b class='" + (st.netR >= 0 ? "up" : "dn") + "'>" +
      (st.netR >= 0 ? "+" : "") + st.netR.toFixed(2) + "R</b> · " + st.netPips.toFixed(1) + " pips · PF " + (st.pf === Infinity ? "∞" : st.pf != null ? st.pf.toFixed(2) : "—") +
      " · max DD " + st.maxDD.toFixed(2) + "R</div>";
    h += done.slice(0, 60).map(function (o) {
      var r = o.status === "closed" ? (o.netR >= 0 ? "+" : "") + o.netR.toFixed(2) + "R" : o.status;
      return "<div class='pc'><span class='d " + (o.side > 0 ? "long" : "short") + "'>" + (o.side > 0 ? "L" : "S") + "</span>#" + o.id + " " + esc(o.symbol) + " " +
        (o.exit ? o.exit.reason + " " + C.fmtTime(o.exit.t, OFF) : "") + "<span class='flex'></span><b class='" + (o.netR >= 0 ? "up" : "dn") + "'>" + r + "</b></div>";
    }).join("");
    h += "<div class='row small muted'>" + (PR ? "Journal: workspace/practice/" + esc(PR.name) + ".json" : "") + "</div>" +
      "<div class='row'><button class='tb' id='trNew'>New session</button><span class='flex'></span><span class='muted small'>Shift+B buy · Shift+S sell</span></div>";
    var keep = { type: S.trade.type, sl: S.trade.slPips, tp: S.trade.tpPips };
    var prev = $("trType") ? { type: $("trType").value, sl: $("trSl").value, tp: $("trTp").value, price: $("trPrice").value } : null;
    w.innerHTML = h;
    $("trType").value = prev ? prev.type : keep.type || "market"; $("trSl").value = prev ? prev.sl : keep.sl || ""; $("trTp").value = prev ? prev.tp : keep.tp || "";
    if (prev) $("trPrice").value = prev.price; else if (px != null) $("trPrice").value = fmtP(px, sym);
    $("trPrice").classList.toggle("hide", $("trType").value === "market");
    $("trType").onchange = function () { $("trPrice").classList.toggle("hide", $("trType").value === "market"); if (!$("trPrice").value && px != null) $("trPrice").value = fmtP(px, sym); };
    $("trBuy").onclick = function () { placeOrder(1); };
    $("trSell").onclick = function () { placeOrder(-1); };
    $("trNew").onclick = function () { if (!PR || !practiceOrders().length || confirm("Start a new practice session? This one is saved.")) practiceNew(); };
    Array.prototype.forEach.call(w.querySelectorAll(".po"), function (r) {
      var id = +r.dataset.id, o = practiceOrders().filter(function (x) { return x.id === id; })[0]; if (!o) return;
      Array.prototype.forEach.call(r.querySelectorAll("input"), function (inp) {
        inp.onchange = function () {
          var v = inp.value.trim() === "" ? null : parseFloat(inp.value);
          if (inp.dataset.k === "sl" && !(v > 0)) { toast("a stop is required", true); paintPractice(); return; }
          if (inp.dataset.k === "sl") PR.books[o.symbol].modify(id, v); else PR.books[o.symbol].modify(id, null, v);
          practiceChanged();
        };
      });
      Array.prototype.forEach.call(r.querySelectorAll("a"), function (a) {
        a.onclick = function () {
          if (a.dataset.a === "be") PR.books[o.symbol].modify(id, o.fill.price);
          else PR.books[o.symbol].close(id);
          if (a.dataset.a === "x" && o.status === "closing") toast("#" + id + " closes at the next M1 open (step the replay)");
          practiceChanged();
        };
      });
    });
  }
  /** Entry / stop / target lines of this symbol's live orders. */
  function paintTradeLines(c) {
    (c.tradeLines || []).forEach(function (pl) { try { c.series.removePriceLine(pl); } catch (e) { /* gone */ } });
    c.tradeLines = [];
    if (!PR || !S.show.trades) return;
    practiceOrders().forEach(function (o) {
      if (o.symbol !== c.cfg.symbol || !liveOrder(o)) return;
      var f = o.fill ? o.fill.price : o.price, tag = "#" + o.id + " " + (o.side > 0 ? "Buy" : "Sell");
      if (f != null) c.tradeLines.push(c.series.createPriceLine({ price: f, color: o.side > 0 ? "#2962ff" : "#e91e63", lineWidth: 1, lineStyle: o.fill ? 0 : 2, axisLabelVisible: true, title: tag + (o.fill ? "" : " " + o.type) }));
      if (o.sl != null) c.tradeLines.push(c.series.createPriceLine({ price: o.sl, color: "#ef5350", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "SL #" + o.id }));
      if (o.tp != null) c.tradeLines.push(c.series.createPriceLine({ price: o.tp, color: "#26a69a", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "TP #" + o.id }));
    });
  }
  function practiceMarks(c) {
    var mk = [], now = R && R.cursor != null ? R.cursor : Infinity, first = c.B.t.length ? c.B.t[0] : Infinity;
    if (!PR) return mk;
    practiceOrders().forEach(function (o) {
      if (o.symbol !== c.cfg.symbol || !o.fill || o.fill.t >= now || o.fill.t < first) return;
      mk.push({ time: c.snap(o.fill.t) + OFF, position: o.side > 0 ? "belowBar" : "aboveBar", color: o.side > 0 ? "#2962ff" : "#e91e63",
        shape: o.side > 0 ? "arrowUp" : "arrowDown", text: "#" + o.id });
      if (o.exit && o.exit.t < now) mk.push({ time: c.snap(o.exit.t) + OFF, position: o.side > 0 ? "aboveBar" : "belowBar",
        color: o.netR >= 0 ? "#26a69a" : "#ef5350", shape: "circle", text: (o.netR >= 0 ? "+" : "") + o.netR.toFixed(1) + "R" });
    });
    return mk;
  }
  Cell.prototype.clearLines = function () {
    var s = this.series;
    (this.alertLines || []).concat(this.tradeLines || []).forEach(function (pl) { try { s.removePriceLine(pl); } catch (e) { /* gone */ } });
    this.alertLines = []; this.tradeLines = [];
  };

  // ------------------------------------------------------------------ alerts: assets/workstation/alerts.js (round 5 Phase 6)
  var AL = null;
  var DS = null, MS = null;                 // the drawing style bar (drawstyle.js), the measure tool (measure.js); round 7
  var DRAW_STYLES = {};                     // tool -> the style its new drawings start with (kept with the layout)
  function refreshAlerts() { return AL ? AL.refresh() : Promise.resolve(); }
  function alertDialog(pre) { if (AL) AL.dialog(pre); }
  function paintAlertLines(c) { if (AL) AL.paintLines(c); }
  function paintAlerts() { if (AL) AL.paintSide(); }
  /** A horizontal line drawing at price p on chart c, at UTC time t (default: the last bar). */
  function addHLine(c, p, t) {
    var at = t != null ? t : c.B.t[c.B.t.length - 1];
    c.dm.add({ kind: "horizontal-line", points: [{ time: c.snap(at) + OFF, price: p }] });
  }
  /** The active chart on sym / tf around UTC time t: a fired alert's "Show on chart", an alert message's link. */
  function showAt(sym, tf, t) {
    var c = activeCell(); sym = String(sym || "").toUpperCase();
    if (!c || !SYMS[sym]) { toast("unknown symbol " + sym, true); return; }
    if (R) { toast("leave replay first to open the alert's bar", true); return; }
    if (tf && DESK.allowed(sym, tf)) c.cfg.tf = tf; else if (!DESK.allowed(sym, c.cfg.tf)) c.cfg.tf = "H1";
    if (c.cfg.symbol !== sym) { c.cfg.symbol = sym; c.setup = null; loadCosts(sym); }
    c.load(t); scheduleSave(); paintHeader();
  }
  /** A zone alert's x range on chart c: its own time span (a rectangle's), else the whole width; null off screen. */
  function spanX(c, g, W) {
    if (g.t1 == null || g.t2 == null) return [0, W];
    var x0 = c.xOf(g.t1), x1 = c.xOf(g.t2);
    if (x0 === null || x1 === null || x1 < 0 || x0 > W) return null;
    return [Math.max(0, x0), Math.min(W, x1)];
  }

  // ------------------------------------------------------------------ appearance, visibility, context menu, screenshot
  function applyLookAll() {
    document.body.classList.toggle("light", S.look.theme === "light");
    cells.forEach(function (c) { c.applyLook(); c.loadLevels(); c.computeOverlay(); c.legendBar(null); });
  }
  function toggleShow(k, v) {
    S.show[k] = v == null ? !S.show[k] : !!v;
    if (k === "favbar") paintFavBar();
    cells.forEach(function (c) {
      if (k === "grid") c.chart.applyOptions(chartLook());
      else if (k === "drawings") c.dm.setDrawingsVisible(S.show.drawings);
      else if (k === "indicators") c.rebuildInds();
      else if (k === "sessions" || k === "levels") { c.loadLevels(); c.computeOverlay(); }
      else if (k === "alerts") { paintAlertLines(c); c.computeOverlay(); }
      else if (k === "trades") { paintTradeLines(c); c.paintMarkers(); }
      else if (k === "setups") c.drawSetup();
      else if (k === "watermark") c.paintWatermark();
      else if (k === "legend") c.legendBar(null);
    });
    paintTools(activeCell() && activeCell().dm ? activeCell().dm.tool() : null);
    scheduleSave();
  }
  function viewMenu(btn) {
    var r = btn.getBoundingClientRect();
    popup(r.left, r.bottom + 4, SHOW.map(function (x) {
      return { label: (S.show[x[0]] ? "☑ " : "☐ ") + x[1], run: function () { toggleShow(x[0]); viewMenu(btn); } };
    }).concat([{ label: "Sessions and levels…", run: function () { settingsModal("sessions"); } },
      { label: "Chart settings…", run: function () { settingsModal(); } }]), "Show on the charts");
  }
  function settingsModal(focus) {
    var k = S.look, sess = S.sessions, tzs = ["Asia/Tokyo", "Asia/Singapore", "Asia/Hong_Kong", "Australia/Sydney", "Europe/London", "Europe/Frankfurt", "Europe/Zurich",
      "America/New_York", "America/Chicago", "UTC"];
    modal("Chart settings", "<div class='form'>" +
      "<b class='sh'>Appearance</b><span></span>" +
      "<span>Time zone</span><span><select id='sTz'>" + Object.keys(C.TZ).map(function (z) {
        return "<option value='" + z + "'" + (z === S.tz ? " selected" : "") + ">" + esc(z === "MYT" ? "MYT - Malaysia (UTC+8), the default" : z === "UTC" ? "UTC" : z) + "</option>";
      }).join("") + "</select> <span class='muted small'>chart times (the data stays UTC)</span></span>" +
      "<span>Price scale</span><span><select id='sScale'>" + SCALE_LABEL.map(function (l, i) {
        return "<option value='" + i + "'" + (i === (+(activeCell() || { cfg: {} }).cfg.scale || 0) ? " selected" : "") + ">" + l + (i === 0 ? " (default)" : "") + "</option>";
      }).join("") + "</select> <span class='muted small'>every chart of this window (also in the chart's right-click menu)</span></span>" +
      "<span>Theme</span><select id='sTheme'><option value='dark'>Dark</option><option value='light'>Light</option></select>" +
      "<span>Background</span><span><input id='sBg' type='color' value='" + (k.bg || theme().bg) + "'> <a class='lnk' id='sBgR'>theme default</a></span>" +
      "<span>Candles up / down</span><span><input id='sUp' type='color' value='" + k.up + "'> <input id='sDn' type='color' value='" + k.down + "'></span>" +
      "<span>Grid</span><span><label class='ck'><input type='checkbox' id='sGv'" + (k.gridV !== false ? " checked" : "") + "> vertical</label><label class='ck'><input type='checkbox' id='sGh'" + (k.gridH !== false ? " checked" : "") + "> horizontal</label> " +
      "<input id='sGc' type='color' value='" + (k.gridColor || theme().grid) + "'> <a class='lnk' id='sGcR'>theme default</a></span>" +
      "<span>Crosshair</span><select id='sCross'><option value='3'>dashed</option><option value='1'>dotted</option><option value='0'>solid</option><option value='2'>long dashes</option></select>" +
      "<span>Font size</span><input id='sFont' type='number' min='9' max='16' value='" + (k.font || 11) + "' style='width:60px'>" +
      "<span>Price scale side</span><select id='sSide'><option value='right'>right</option><option value='left'>left</option></select>" +
      "<b class='sh' id='sLayer'>Layer order and magnet</b><span class='muted small'>The crosshair always stays on top.</span>" +
      "<span>Drawings</span><select id='sDraw'><option value='back'>behind the price (candles in front)</option><option value='front'>in front of the price</option></select>" +
      "<span>Indicator lines</span><select id='sIndO'><option value='front'>in front of the price</option><option value='back'>behind the price</option></select>" +
      "<b class='sh'>Focus mode</b><span class='muted small'>Shift+F: only the charts; Esc leaves.</span>" +
      "<span>Full screen</span><label class='ck'><input type='checkbox' id='sFull'" + (k.focusFull ? " checked" : "") + "> also go full screen (the browser's own)</label>" +
      "<span>Weak magnet reach</span><span><input id='sMag' type='number' min='4' max='80' value='" + magnetPx() + "' style='width:60px'> px <span class='muted small'>" +
      "snaps to the nearest open / high / low / close within this distance (strong: always); hold Ctrl to flip it</span></span>" +
      "<b class='sh' id='sSess'>Sessions</b><span class='muted small'>Boxes on timeframes up to H1, in each market's own local time (DST included).</span>" +
      sess.map(function (x, i) {
        return "<span><label class='ck'><input type='checkbox' data-s='" + i + "' data-k='on'" + (x.on !== false ? " checked" : "") + "> <input data-s='" + i + "' data-k='name' value='" + esc(x.name) + "' style='width:90px'></label></span>" +
          "<span><select data-s='" + i + "' data-k='tz'>" + tzs.concat(tzs.indexOf(x.tz) < 0 ? [x.tz] : []).map(function (z) { return "<option" + (z === x.tz ? " selected" : "") + ">" + z + "</option>"; }).join("") + "</select> " +
          "<input data-s='" + i + "' data-k='start' value='" + x.start + "' style='width:54px'> - <input data-s='" + i + "' data-k='end' value='" + x.end + "' style='width:54px'> " +
          "<input type='color' data-s='" + i + "' data-k='color' value='" + x.color + "'></span>";
      }).join("") +
      "<b class='sh'>Levels</b><span><label class='ck'><input type='checkbox' id='sLD'" + (S.levels.D1 ? " checked" : "") + "> previous day (to H4)</label><label class='ck'><input type='checkbox' id='sLW'" + (S.levels.W1 ? " checked" : "") + "> week (to D1)</label>" +
      "<label class='ck'><input type='checkbox' id='sLM'" + (S.levels.MN ? " checked" : "") + "> month (to W1)</label></span>" +
      "<span></span><span class='muted small'>The FTMO server day (midnight server = 17:00 New York); W1 opens Sunday 00:00 server, as MT5 builds it.</span>" +
      "<b class='sh'>Data</b><span></span>" +
      "<span>Bars kept per chart</span><span><select id='sCap'>" + [["auto", "Auto (" + capOf().toLocaleString() + " for this layout)"], ["120000", "120,000"], ["250000", "250,000"],
        ["500000", "500,000"], ["1000000", "1,000,000"], ["2000000", "2,000,000"]].map(function (x) { return "<option value='" + x[0] + "'" + (String(S.barsCap) === x[0] ? " selected" : "") + ">" + x[1] + "</option>"; }).join("") +
      "</select> <span class='muted small'>about 1 KB of memory a bar; scrolling always reaches all history</span></span>" +
      "</div><p><button class='tb on' id='sOk'>Apply</button> <button class='tb' id='sReset'>Reset to defaults</button></p>");
    $("sTheme").value = k.theme; $("sCross").value = String(k.crossStyle); $("sSide").value = k.scaleSide;
    $("sDraw").value = k.drawOrder === "front" ? "front" : "back"; $("sIndO").value = k.indOrder === "back" ? "back" : "front";
    if (focus === "layer") $("sLayer").scrollIntoView();
    var bgReset = false, gcReset = false;
    $("sBgR").onclick = function () { bgReset = true; $("sBg").value = THEMES[$("sTheme").value].bg; };
    $("sGcR").onclick = function () { gcReset = true; $("sGc").value = THEMES[$("sTheme").value].grid; };
    $("sTheme").onchange = function () { if (!k.bg || bgReset) $("sBg").value = THEMES[$("sTheme").value].bg; if (!k.gridColor || gcReset) $("sGc").value = THEMES[$("sTheme").value].grid; bgReset = gcReset = true; };
    if (focus === "sessions") $("sSess").scrollIntoView();
    $("sReset").onclick = function () {
      S.look = lookDefaults(); S.sessions = JSON.parse(JSON.stringify(C.SESSIONS)); S.levels = { D1: true, W1: true, MN: false }; S.barsCap = "auto";
      afterSettings(); setScaleAll(0); setTZ("MYT"); closeModal();
    };
    $("sOk").onclick = function () {
      var th = THEMES[$("sTheme").value];
      S.look = { theme: $("sTheme").value, up: $("sUp").value, down: $("sDn").value, bg: bgReset || $("sBg").value === th.bg ? "" : $("sBg").value,
        gridV: $("sGv").checked, gridH: $("sGh").checked, gridColor: gcReset || $("sGc").value === th.grid ? "" : $("sGc").value,
        crossStyle: +$("sCross").value, font: Math.max(9, Math.min(16, +$("sFont").value || 11)), scaleSide: $("sSide").value,
        drawOrder: $("sDraw").value, indOrder: $("sIndO").value, magnetPx: Math.max(4, Math.min(80, Math.round(+$("sMag").value) || MAGNET_PX)),
        focusFull: $("sFull").checked };
      Array.prototype.forEach.call(document.querySelectorAll("#mBody [data-s]"), function (e) {
        var x = S.sessions[+e.dataset.s]; x[e.dataset.k] = e.type === "checkbox" ? e.checked : e.value;
      });
      S.levels = { D1: $("sLD").checked, W1: $("sLW").checked, MN: $("sLM").checked };
      S.barsCap = $("sCap").value;
      var tz = $("sTz").value, scale = +$("sScale").value;
      afterSettings();
      if (cells.some(function (c) { return (c.cfg.scale || 0) !== scale; })) setScaleAll(scale);
      setTZ(tz);
      closeModal();
    };
  }
  function afterSettings() {
    applyLookAll(); scheduleSave(); paintStatus();
    broadcast({ type: "look", look: S.look, sessions: S.sessions, levels: S.levels });
  }
  function chartMenu(c, e) {
    setActive(c.index);
    var r = c.chEl.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, sym = c.cfg.symbol, items = [];
    var price = c.series.coordinateToPrice(y), tl = c.chart.timeScale().coordinateToTime(x), t = tl != null ? tl - OFF : null;
    if (price != null && isFinite(price)) {
      var p = +(+price).toFixed(digitsOf(sym)), ps = fmtP(p, sym);
      if (AL) Array.prototype.push.apply(items, AL.menuItems(c, y, t));      // the alert near the click
      items.push({ label: "🔔 Add alert at " + ps + "…", run: function () { alertDialog({ symbol: sym, price: p }); } });
      items.push({ label: "Horizontal line at " + ps, run: function () { addHLine(c, p, t); } });
      if (R && R.cursor != null) {
        var last = lastPrice(sym);
        if (last != null) {
          var below = p < last;
          items.push({ label: (below ? "Buy limit" : "Buy stop") + " at " + ps, run: function () { placeOrder(1, below ? "limit" : "stop", p); } });
          items.push({ label: (below ? "Sell stop" : "Sell limit") + " at " + ps, run: function () { placeOrder(-1, below ? "stop" : "limit", p); } });
        }
      }
      items.push({ label: "Copy price " + ps, run: function () { if (navigator.clipboard) navigator.clipboard.writeText(ps); } });
    }
    var sel = c.dm.selection();
    if (sel.length === 1) {
      var d = c.dm.get(sel[0]);
      if (d && AL) Array.prototype.push.apply(items, AL.drawingItems(sym, shiftDrawing(d, -OFF)));
      if (d) {                                       // visual order among the drawings (round 5, request 9)
        var ids = c.dm.drawings().map(function (x) { return x.id; }), at = ids.indexOf(d.id), last = ids.length - 1;
        [["Bring to front", last], ["Bring forward", at + 1], ["Send backward", at - 1], ["Send to back", 0]].forEach(function (o) {
          if (at < 0 || o[1] < 0 || o[1] > last || o[1] === at) return;
          items.push({ label: "⧉ " + o[0], run: function () { c.dm.reorder(d.id, o[1]); } });
        });
        items.push({ label: "Layer order (drawings " + (S.look.drawOrder === "front" ? "in front of" : "behind") + " the price)…",
          run: function () { settingsModal("layer"); } });
      }
    }
    items.push({ label: "Reset view (latest bars)", run: function () { if (R) c.showLatestReplay(); else c.showLatest(); c.chart.priceScale(scaleId()).applyOptions({ autoScale: true }); } });
    items.push({ cls: "scalerow", html: "<span class='lb'>Price scale</span>" + ["Lin", "Log", "%"].map(function (l, i) {
      return "<button class='tb" + ((c.cfg.scale || 0) === i ? " on" : "") + "' data-scale='" + i + "' title='" + SCALE_LABEL[i] + " (every chart of this window)'>" + l + "</button>";
    }).join(""), bind: function (w) {
      Array.prototype.forEach.call(w.querySelectorAll("button[data-scale]"), function (b) { b.onclick = function () { hidePop(); setScaleAll(+b.dataset.scale); }; });
    } });
    items.push({ label: (S.show.drawings ? "Hide" : "Show") + " drawings", run: function () { toggleShow("drawings"); } });
    items.push({ label: (S.show.indicators ? "Hide" : "Show") + " indicators", run: function () { toggleShow("indicators"); } });
    items.push({ label: (S.show.grid ? "Hide" : "Show") + " grid", run: function () { toggleShow("grid"); } });
    items.push({ label: "Screenshot (PNG)", run: function () { screenshot(c); } });
    if (cells.length > 1) items.push({ label: S.max === c.index ? "Restore the layout" : "Maximise this chart", run: function () { toggleMax(c.index); } });
    items.push({ label: "Chart settings…", run: function () { settingsModal(); } });
    popup(e.clientX, e.clientY, items);
  }
  function screenshot(c) {
    var cv = c.chart.takeScreenshot(), pad = 28, out = document.createElement("canvas"), v = c.visibleUtc();
    out.width = cv.width; out.height = cv.height + pad;
    var g = out.getContext("2d");
    g.fillStyle = S.look.bg || theme().bg; g.fillRect(0, 0, out.width, out.height);
    g.drawImage(cv, 0, pad);
    g.fillStyle = theme().text; g.font = "13px Segoe UI, Roboto, sans-serif";
    g.fillText(c.cfg.symbol + " · " + c.cfg.tf + " · " + (v ? C.fmtTime(v.from, OFF) + " – " + C.fmtTime(v.to, OFF) + " " + S.tz : "") +
      (R && R.cursor != null ? " · replay at " + C.fmtTime(R.cursor, OFF) : "") + " · priceData FTMO BID · ChartLab", 8, 18);
    var a = document.createElement("a");
    a.download = c.cfg.symbol + "_" + c.cfg.tf + "_" + (v ? C.fmtTime(v.to, OFF).replace(/[^0-9]/g, "") : "chart") + ".png";
    a.href = out.toDataURL("image/png"); document.body.appendChild(a); a.click(); a.remove();
    toast("screenshot saved by the browser: " + a.download);
    return out;
  }
  function toggleMax(i) {
    S.max = S.max === i || i == null ? null : i;
    paintMax(); scheduleSave();
  }
  function paintMax() {
    if (S.max != null && (S.max >= cells.length || cells.length < 2)) S.max = null;
    $("grid").classList.toggle("max", S.max != null);
    cells.forEach(function (c) { c.root.classList.toggle("maxed", c.index === S.max); c.legendBar(null); });
  }

  // ------------------------------------------------------------------ time zone
  function setTZ(tz) {
    if (!C.TZ.hasOwnProperty(tz) || tz === S.tz) return;
    var saved = cells.map(function (c) { return { v: c.visibleUtc(), d: c.exportDrawings() }; });
    S.tz = tz; OFF = C.TZ[tz];
    cells.forEach(function (c, i) {
      c.setData(false); c.importDrawings(saved[i].d); c.drawSetup();
      if (saved[i].v) c.showRange(saved[i].v.from, saved[i].v.to);
    });
    paintHeader(); if (SU) SU.paint(); paintReplay(); paintAlerts(); scheduleSave();
  }

  // ------------------------------------------------------------------ keys and wiring
  function bind() {
    $("tfMore").onclick = function () { DESK.tfMenu($("tfMore")); };
    Array.prototype.forEach.call(document.querySelectorAll("#styleSeg button[data-style]"), function (b) {
      b.innerHTML = STYLE_INFO[b.dataset.style].icon;
      b.onclick = function () { setStyle(b.dataset.style); };
    });
    $("styleMore").onclick = function () { styleMenu($("styleMore")); };
    $("btnInd").onclick = indicatorsModal;
    $("btnLayout").onclick = function () { layoutMenu($("btnLayout")); };
    $("btnSync").onclick = function () { syncMenu($("btnSync")); };
    $("btnReplay").onclick = replayToggle;
    $("btnGoto").onclick = gotoDate;
    $("btnExport").onclick = function () { exportStatic().catch(function () { /* toasted */ }); };
    $("btnPages").onclick = function () { if (PG) PG.menu($("btnPages")); };
    $("btnWindow").onclick = openWindow;
    $("btnHelp").onclick = help;
    $("mClose").onclick = closeModal;
    $("modal").onclick = function (e) { if (e.target === $("modal")) closeModal(); };
    $("stNotes").onclick = function () {
      var c = activeCell();
      modal("Data notes · " + c.cfg.symbol + " " + c.cfg.tf, (c.notes || []).map(function (n) { return "<p>" + (n.level === "warn" ? "⚠ " : "✓ ") + esc(n.text) + "</p>"; }).join(""));
    };
    $("rpPick").onclick = function () { if (R) { R.picking = true; $("rpPick").classList.add("armed"); } };
    $("rpGo").onclick = function () { var t = C.parseTime($("rpDate").value, OFF); if (isFinite(t)) replayStart(t); else toast("replay: use YYYY-MM-DD HH:MM", true); };
    $("rpPlay").onclick = function () { replayPlay(); }; $("rpStep").onclick = function () { replayStep(); }; $("rpExit").onclick = function () { replayExit(); };
    $("rpScrub").oninput = function () { if (!R || R.cursor == null) return; replayPause(); R.scrubbing = true; scrubApply(scrubTarget(), false); paintScrubLabel(); };
    $("rpScrub").onchange = function () { if (R && R.cursor != null) scrubApply(scrubTarget(), true); };
    $("rpSpan").value = S.rpSpan || "auto";
    $("rpSpan").onchange = function () { S.rpSpan = $("rpSpan").value; if (R) { R.anchor = R.cursor; R.win = null; paintScrub(); } scheduleSave(); };
    $("btnView").onclick = function () { viewMenu($("btnView")); };
    $("btnAlert").onclick = function () { alertDialog({ symbol: activeCell().cfg.symbol }); };
    $("btnSettings").onclick = function () { settingsModal(); };
    $("btnShot").onclick = function () { screenshot(activeCell()); };
    document.addEventListener("pointerdown", function (e) { if (!$("pop").contains(e.target)) hidePop(); }, true);
    window.addEventListener("keydown", function (e) {
      if (isTyping(e)) return;
      if (PG && PG.front()) return;                   // a static page in front: the desk's keys must not act unseen
      var c = activeCell(), k = e.key, mod = e.ctrlKey || e.metaKey;
      if (!$("modal").classList.contains("hide")) { if (k === "Escape") closeModal(); return; }
      if (WL && WL.onKey(e)) { e.preventDefault(); return; }
      if (SU && SU.onKey(e)) { e.preventDefault(); return; }
      if (DESK.onKey(e)) { e.preventDefault(); return; }
      if (DS && DS.onKey(e)) { e.preventDefault(); return; }
      if (MS && MS.onKey(e)) { e.preventDefault(); return; }
      if (k === "Escape") { hidePop(); closeModal(); if (c.dm.tool()) { c.dm.cancelPending(); c.dm.setTool(null); } else c.dm.select([]); paintTools(null); return; }
      if ((k === "Delete" || k === "Backspace") && c.dm.selection().length) { c.dm.selection().slice().forEach(function (id) { var d = c.dm.get(id); if (d && !d.locked) c.dm.remove(id); }); e.preventDefault(); return; }
      if (mod && (k === "z" || k === "Z")) { c.undoStep(!e.shiftKey); e.preventDefault(); return; }
      if (mod && (k === "y" || k === "Y")) { c.undoStep(false); e.preventDefault(); return; }
      if (e.altKey && !mod) {                       // Alt+T / H / J / V / F, Alt+Shift+R: the essential tools (TOOL_KEYS)
        var tk = TOOL_BY_CODE[(e.shiftKey ? "Shift+" : "") + e.code];
        if (tk) { arm(c.dm.tool() === tk ? null : tk); e.preventDefault(); return; }
      }
      if (e.altKey && (k === "g" || k === "G")) { gotoDate(); e.preventDefault(); return; }
      if (e.altKey && (k === "r" || k === "R")) { c.load(null); e.preventDefault(); return; }
      if (e.shiftKey && (k === "R")) { replayToggle(); e.preventDefault(); return; }
      if (k === "/") { indicatorsModal(); e.preventDefault(); return; }
      if (R && k === " ") { replayPlay(); e.preventDefault(); return; }
      if (R && e.shiftKey && k === "ArrowRight") { replayStep(); e.preventDefault(); return; }
      if (e.shiftKey && !mod && !e.altKey && (k === "B" || k === "S")) { placeOrder(k === "B" ? 1 : -1); e.preventDefault(); return; }
      if (e.altKey && k === "Enter") { toggleMax(S.max === S.active ? null : S.active); e.preventDefault(); return; }
      if (e.altKey && (k === "a" || k === "A")) { alertDialog({ symbol: c.cfg.symbol, price: c.hover && c.crossPrice != null ? c.crossPrice : null }); e.preventDefault(); return; }
      if (k === "]" || k === "[") { if (SU) SU.step(k === "]" ? 1 : -1); return; }
      var ts = c.chart.timeScale(), lr = ts.getVisibleLogicalRange(); if (!lr) return;
      if (k === "ArrowLeft" || k === "ArrowRight") { var d = k === "ArrowLeft" ? -1 : 1; ts.setVisibleLogicalRange({ from: lr.from + d, to: lr.to + d }); e.preventDefault(); }
      else if (k === "+" || k === "=" || k === "-") { var f = k === "-" ? 1.25 : 0.8, mid = (lr.from + lr.to) / 2, h = (lr.to - lr.from) / 2 * f; ts.setVisibleLogicalRange({ from: mid - h, to: mid + h }); }
    });
    if (bc) bc.onmessage = function (ev) { onBroadcast(ev.data); };
    document.addEventListener("visibilitychange", function () { if (document.hidden) flushAll(false); });   // still alive: read-merge-write
    window.addEventListener("pagehide", function () { flushAll(true); });
    window.addEventListener("beforeunload", function (e) {
      flushAll(true);
      if (unsavedCount()) { e.preventDefault(); e.returnValue = "Some changes are not saved yet."; return e.returnValue; }
    });
    $("stSave").onclick = function () { retryNow(); };
    try { if (WIN !== "main") { localStorage.setItem("chartlab.ws." + WIN + ".open", "1"); window.addEventListener("beforeunload", function () { localStorage.removeItem("chartlab.ws." + WIN + ".open"); }); } } catch (e) { /* private */ }
  }

  // ------------------------------------------------------------------ live (python run.py serve --live)
  var LIVE = { on: false, status: null, busy: false, last: 0 };
  var ST = null;                                   // the push stream (stream.js), live mode only
  function streamOk() { return !!(ST && ST.ok()); }
  /** The desk is out of sight: the window hidden, or a static page's tab in front (pages.js). Live charts then skip
   *  painting; they are marked and catch up when shown. */
  function deskHidden() { return document.hidden || !!(PG && PG.front()); }
  /** Charts in front again: every live chart takes what came meanwhile now, not at the next tick. */
  function deskShown() {
    if (!LIVE.on || document.hidden) return;
    cells.forEach(function (c) { if (c.isLive() && c.B.t.length && c.busy <= 0 && !c.paging) c.liveStep().catch(function () { /* next tick */ }); });
  }
  /** Every second: each chart that follows the newest bars takes its new bars and the forming one (/api/live). While
   *  the push stream is healthy (stream.js) it delivers them instead, and only a chart it could not serve (marked
   *  `liveDirty`: busy, hidden, or a message over a gap) asks here. */
  function liveTick() {
    if (!LIVE.on) return;
    var pushed = streamOk();
    var jobs = deskHidden() ? [] : cells.filter(function (c) { return c.isLive() && c.B.t.length && c.busy <= 0 && !c.paging && (!pushed || c.liveDirty); });
    var p = jobs.length ? Promise.all(jobs.map(function (c) { return c.liveStep(); })) :
      (!pushed && Date.now() - LIVE.last > 5000 && activeCell() ? api("/api/live?symbol=" + activeCell().cfg.symbol + "&tf=M1").then(function (j) { LIVE.status = j.status; }) : Promise.resolve());
    if (jobs.length || Date.now() - LIVE.last > 5000) LIVE.last = Date.now();
    if ((LIVE.status || {}).terminal_open === false && WL && Date.now() - (LIVE.addsAt || 0) > 5000) {
      LIVE.addsAt = Date.now(); WL.pollAdds();       // is priceData busy? (the banner's text and its button)
    }
    p.catch(function () { LIVE.status = { state: "unreachable", why: "the ChartLab server did not answer" }; })
      .then(function () { paintLive(); setTimeout(liveTick, 1000); });
  }
  /** The banner over the charts: the FTMO terminal closed (with a button to open it), or the server gone. While
   *  priceData needs the terminal closed (a symbol being added, or another priceData job: watch.js asks
   *  /api/pricedata/additions), it says so and offers no button (round 5 Phase 5). */
  function paintTermBanner() {
    var tb = $("termBanner"), st = LIVE.status || {};
    var kind = !LIVE.on ? "" : st.terminal_open === false ? "closed" : st.state === "unreachable" ? "gone" : "";
    // the live layer PAUSES while a priceData job runs (its own MT5 sessions; terminal_open false): its why is the
    // fallback until watch.js has asked /api/pricedata/additions
    var busy = kind !== "closed" ? "" : (WL && WL.busy) || (st.state === "paused" ? String(st.why || "") : ""),
      key = kind + (busy ? "|" + busy : "");
    if (kind === "" && String(LIVE.banner || "").indexOf("closed") === 0 && st.state === "live") toast("● Live again: the FTMO terminal is back; the missed minutes are caught up");
    if (key === LIVE.banner) return;
    LIVE.banner = key;
    tb.classList.toggle("hide", !kind);
    if (busy) {
      tb.innerHTML = "<b>⚠ The FTMO terminal is closed: keep it closed.</b><span>" + esc(busy) + " Live charts and alerts are paused; they carry on by " +
        "themselves when you open the terminal after that (the missed minutes are caught up and checked).</span>";
    } else if (kind === "closed") {
      tb.innerHTML = "<b>⚠ The FTMO terminal is closed.</b><span>Live charts and alerts are paused. ChartLab carries on by itself when the terminal is open again; the missed minutes are caught up and checked.</span>" +
        "<button class='tb' id='tbOpen'>Open FTMO terminal</button>";
      $("tbOpen").onclick = function () {
        var x = $("tbOpen"); x.disabled = true; x.textContent = "Opening…";
        post("/api/terminal/open", {}).then(function (j) { toast(j.why); }).catch(function (e) { toast(e.message, true); x.disabled = false; x.textContent = "Open FTMO terminal"; });
        setTimeout(function () { var y = $("tbOpen"); if (y) { y.disabled = false; y.textContent = "Open FTMO terminal"; } }, 30000);
      };
    } else if (kind === "gone") {
      tb.innerHTML = "<b>⚠ ChartLab is not running</b><span>(the server did not answer). Changes you make are kept in this browser and saved when it is back: start ChartLab from the desktop shortcut.</span>";
    } else tb.innerHTML = "";
  }
  function paintLive() {
    paintTermBanner();
    var b = $("stLive"); if (!b) return;
    if (!LIVE.on) { b.className = "badge hide"; return; }
    var st = LIVE.status || {}, s = st.state || "starting", ok = s === "live";
    b.className = "badge " + (ok ? (st.integrity === "warn" ? "warn" : "ok") : "warn");
    b.textContent = ok ? "● LIVE" + (st.integrity === "warn" ? " ⚠" : "") : "○ LIVE " + s.toUpperCase();
    b.title = "priceData live layer (the FTMO terminal, BID): " + s + (st.why ? " - " + st.why : "") + (st.server_now ? "\nserver time " + st.server_now : "") +
      "\nintegrity " + (st.integrity || "?") + (st.terminal && st.terminal.login ? "\naccount " + st.terminal.login + " " + (st.terminal.server || "") : "") +
      "\nDisplay and alerts only - never a tested or quoted number.";
  }

  // ------------------------------------------------------------------ the desk (desk.js, round 5 Phase 3)
  var DESK = null, WL = null;              // WL: the watchlist (watch.js, round 5 Phase 4)
  /** What desk.js may use: getters for state that boot replaces (S, SYMLIST), the page's helpers. */
  function deskContext() {
    return { C: C, $: $, el: el, esc: esc, S: function () { return S; }, SYMS: SYMS, SYMLIST: function () { return SYMLIST; },
      GROUPS: function () { return GROUPS || []; }, activeCell: activeCell, popup: popup, hidePop: hidePop, toast: toast,
      scheduleSave: scheduleSave, paintHeader: paintHeader, pickSymbol: pickSymbol, fmtP: fmtP,
      fmtTime: function (t) { return C.fmtTime(t, OFF); }, replaying: function () { return !!R; }, cells: function () { return cells; },
      relayout: function () { setTimeout(function () { cells.forEach(function (c) { if (c.overlay) c.overlay.redraw(); }); }, 60); },
      api: api, put: put, post: post, saveState: saveState, saveWhy: saveWhy, broadcast: broadcast, modal: modal, closeModal: closeModal,
      reloadSymbols: reloadSymbols, termBanner: function () { paintTermBanner(); },
      live: function () { return LIVE.on; }, side: function () { return S.sideOpen ? S.side : null; }, streamOk: streamOk,
      deskShown: function () { deskShown(); },
      del: del, lastPrice: lastPrice, kindLabel: function (k) { return KIND_LABEL[k] || k; }, off: function () { return OFF; },
      utcDrawing: function (d) { return shiftDrawing(d, -OFF); }, addHLine: addHLine, showAt: showAt,
      showSetup: showSetup, fmtNet: fmtNet, pasteSetups: function () { pasteSetups(); },
      redrawSetup: function (s) {                     // a rewritten setups file: redraw it where it is
        cells.forEach(function (c) {
          if (c.setup && c.setup.id === s.id && c.setup._file === s._file && (c.setup.symbol || "") === (s.symbol || "")) { c.setup = s; c.drawSetup(); }
        });
      },
      lists: function () { return WL && WL.listNames ? WL.listNames() : []; } };
  }
  /** /api/symbols again: a symbol priceData has just added gets its chart (round 5 Phase 5). SYMS changes in place
   *  (desk.js and watch.js hold it); a cost answer kept for a symbol whose costs were pending is asked again. */
  function reloadSymbols() {
    return api("/api/symbols").then(function (j) {
      var seen = {};
      SYMLIST = j.symbols;
      SYMLIST.forEach(function (s) { seen[s.symbol] = 1; SYMS[s.symbol] = Object.assign(SYMS[s.symbol] || {}, s); });
      Object.keys(SYMS).forEach(function (k) { if (!seen[k]) delete SYMS[k]; });
      Object.keys(COSTS).forEach(function (k) { if (COSTS[k] && COSTS[k].pending) delete COSTS[k]; });
    });
  }

  /** What drawstyle.js and measure.js may use (round 7). */
  function dsContext() {
    return { C: C, $: $, el: el, esc: esc, DR: DR, SYMS: SYMS, digitsOf: digitsOf, tfSec: tfSec, hexA: hexA,
      off: function () { return OFF; }, modal: modal, closeModal: closeModal, kindLabel: function (k) { return KIND_LABEL[k] || k; },
      fmtTime: function (t) { return C.fmtTime(t, OFF); },
      drawStyles: function () { return DRAW_STYLES; },
      saveDrawStyles: function () {
        try { localStorage.setItem("chartlab.ws.drawStyles", JSON.stringify(DRAW_STYLES)); } catch (e) { /* private */ }
        scheduleSave();
      },
      disarmDrawing: function () { cells.forEach(function (x) { if (x.dm && x.dm.tool()) { x.dm.cancelPending(); x.dm.setTool(null); } }); paintTools(null); },
      paintRuler: function (on) { var b = document.querySelector("#tools button[data-act=measure]"); if (b) b.classList.toggle("on", !!on); } };
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    if (!L || !DR || !C) { document.body.innerHTML = "<p style='padding:20px;color:#ef5350'>A library failed to load (assets/workstation/lib).</p>"; return; }
    Promise.all([api("/api/info"), api("/api/symbols"), api("/api/layout").catch(function () { return { layout: null }; })]).then(function (r) {
      INFO = r[0]; GROUPS = INFO.groups; SYMLIST = r[1].symbols;
      SYMLIST.forEach(function (s) { SYMS[s.symbol] = s; });
      DESK = window.ChartLabDesk.install(deskContext());
      WL = window.ChartLabWatch.install(deskContext());
      AL = window.ChartLabAlerts.install(deskContext());
      SU = window.ChartLabSetups.install(deskContext());
      PG = window.ChartLabPages ? window.ChartLabPages.install(deskContext()) : null;
      $("stFeed").textContent = INFO.feed + " · ChartLab " + INFO.version + (WIN !== "main" ? " · window " + WIN : "");
      var saved = r[2].layout && r[2].layout.windows && r[2].layout.windows[WIN], local = null;
      LAYOUT_LAST = r[2].layout && r[2].layout.windows ? r[2].layout : null;
      try { local = JSON.parse(localStorage.getItem("chartlab.ws." + WIN) || "null"); } catch (e) { local = null; }
      if (local && local.cells && local.cells.length && (!saved || (local.t || 0) > (saved.t || 0))) saved = local;   // the newer copy wins
      var fav = r[2].layout && r[2].layout.favTools;
      if (!Array.isArray(fav)) { try { fav = JSON.parse(localStorage.getItem("chartlab.ws.favTools") || "null"); } catch (e) { fav = null; } }
      if (Array.isArray(fav)) FAV = fav.filter(function (k) { return KIND_LABEL[k]; });
      var dst = r[2].layout && r[2].layout.drawStyles;
      if (!dst || typeof dst !== "object") { try { dst = JSON.parse(localStorage.getItem("chartlab.ws.drawStyles") || "null"); } catch (e) { dst = null; } }
      DRAW_STYLES = dst && typeof dst === "object" && !Array.isArray(dst) ? dst : {};
      DS = window.ChartLabDrawStyle ? window.ChartLabDrawStyle.install(dsContext()) : null;
      MS = window.ChartLabMeasure ? window.ChartLabMeasure.install(dsContext()) : null;
      if (saved && saved.cells && saved.cells.length) {
        var d0 = defaults();                                         // settings added later keep their defaults
        S = Object.assign(d0, saved, { sync: Object.assign(d0.sync, saved.sync || {}), look: Object.assign(lookDefaults(), saved.look || {}),
          show: Object.assign(showDefaults(), saved.show || {}), levels: Object.assign(d0.levels, saved.levels || {}),
          notify: Object.assign(d0.notify, saved.notify || {}), trade: Object.assign(d0.trade, saved.trade || {}),
          sessions: Array.isArray(saved.sessions) && saved.sessions.length ? saved.sessions : d0.sessions });
      }
      if (QS.get("tz") && C.TZ[QS.get("tz").toUpperCase()] !== undefined) S.tz = QS.get("tz").toUpperCase();
      if (QS.get("symbol") && SYMS[QS.get("symbol").toUpperCase()]) { S.layout = "1"; S.cells = [cellCfg(QS.get("symbol").toUpperCase(), (C.tfCanonical(QS.get("tf") || "H1") || "H1"))]; S.active = 0; }
      S.cells.forEach(function (c) { if (!SYMS[c.symbol]) c.symbol = "EURUSD"; if (!DESK.allowed(c.symbol, c.tf)) c.tf = "H1"; if (STYLES.indexOf(c.style) < 0) c.style = "candles"; c.inds = c.inds || []; });
      OFF = C.TZ[S.tz] || 0;
      document.body.classList.toggle("light", S.look.theme === "light");
      buildTools(); buildSide(); bind(); DESK.start(); buildGrid(); paintMax(); paintFavBar(); paintSave();
      if (QS.get("symbol") && QS.get("t") && isFinite(+QS.get("t")) && cells[0]) cells[0].load(+QS.get("t"));   // an alert message's link
      WL.load().then(function () { paintWatch(); }).catch(function (e) { toast("watchlist: " + e.message, true); });
      AL.start(); SU.start(); if (PG) PG.start(QS);
      LIVE.on = !!INFO.live; if (LIVE.on) { liveTick(); quoteTick(); startStream(); }
      if (QS.get("setups")) { S.side = "setups"; S.sideOpen = true; paintSide(); openSetupFile(QS.get("setups"), QS.get("setup")); }
    }).catch(function (e) {
      document.body.innerHTML = "<p style='padding:20px;color:#ef5350'>ChartLab server not reachable: " + esc(e.message) + ". Start it with <code>python run.py serve</code>.</p>";
    });
  }

  /** The push stream (round 6 Phase 2): off with `?stream=0` (polling only, as before v0.16.0). */
  function startStream() {
    if (!window.ChartLabStream || QS.get("stream") === "0" || !(INFO.stream && INFO.stream.available)) return;
    ST = window.ChartLabStream.install({
      cells: function () { return cells; }, live: function () { return LIVE.on; },
      quoteSymbols: function () { return WL && WL.streamQuotes ? WL.streamQuotes() : []; },
      alertSeq: function () { return AL && AL.seq ? AL.seq() : null; },
      wantDistance: function () { return !!(AL && AL.wantDistance && AL.wantDistance()); },
      hidden: deskHidden
    });
    ST.on("status", function (st) { LIVE.status = st; LIVE.last = Date.now(); paintLive(); });
    ST.on("hello", function (j) { if (AL && AL.hello) AL.hello(j); });
    ST.on("events", function (j) { if (AL && AL.takeEvents) AL.takeEvents(j); });
    ST.on("distance", function (j) { if (AL && AL.takeDistance) AL.takeDistance(j); });
    ST.on("quotes", function (j) { if (WL && WL.takeQuotes) WL.takeQuotes(j); });
    ST.check();
  }

  /** Test / script handle: what is on screen, in UTC. */
  window.WS = {
    debug: function () {
      return { win: WIN, tz: S.tz, off: OFF, layout: S.layout, active: S.active, replay: R ? { cursor: R.cursor, playing: R.playing } : null,
        cells: cells.map(function (c) {
          var n = c.B.t.length, v = c.visibleUtc();
          return { symbol: c.cfg.symbol, tf: c.cfg.tf, style: c.cfg.style, scale: c.cfg.scale, bars: n, first: n ? c.B.t[0] : null, last: n ? c.B.t[n - 1] : null,
            lastBar: n ? { t: c.B.t[n - 1], o: c.B.o[n - 1], h: c.B.h[n - 1], l: c.B.l[n - 1], c: c.B.c[n - 1] } : null,
            moreOld: c.moreOld, moreNew: c.moreNew, busy: c.busy, visible: v, inds: c.cfg.inds.map(function (i) { return i.id; }),
            panes: c.chart.panes().length, drawings: c.dm ? c.dm.drawings().length : 0, overlay: c.ov ? c.ov.drawings().map(function (d) { return d.kind; }) : [],
            notes: c.notes, setup: c.setup ? c.setup.id : null, seriesBars: c.series.data().length,
            boxes: (c.boxes || []).map(function (b) { return { id: b.id, start: b.start, end: b.end, high: b.high, low: b.low, done: b.done }; }),
            levels: (c.segs || []).map(function (g) { return { kind: g.kind, from: g.from, to: g.to, high: g.high, low: g.low, src: g.src }; }),
            alertLines: (c.alertLines || []).length, alertShapes: (c.alertShapes || []).map(function (a) { return a.id; }),
            tradeLines: (c.tradeLines || []).length, markers: c.markers ? c.markers.markers().length : 0, cap: capOf(), total: c.total,
            conflict: !!c.conflict, rev: c.drawRev || null, maxed: S.max === c.index, watermark: !!c.wm,
            busyText: c.busyEl.classList.contains("hide") ? null : c.busyEl.textContent, notesKey: c.notesKey || null };
        }), show: S.show, look: S.look, max: S.max,
        switches: SWITCHES.slice(), notesAsked: NOTES_ASKED.slice(), sideW: S.sideOpen ? Math.round($("side").getBoundingClientRect().width) : 0,
        top: { styles: Array.prototype.map.call($("styleSeg").querySelectorAll("button[data-style]"), function (b) { return b.dataset.style; }),
          more: $("styleMore").classList.contains("on"), scaleSeg: !!$("scaleSeg"), tzSeg: !!$("tzSeg") },
        practice: PR ? { name: PR.name, at: PR.at, orders: practiceOrders(), stats: practiceStats() } : null,
        alerts: AL ? AL.debug().alerts : [], alertSeq: AL ? AL.debug().alertSeq : null, alertEvents: AL ? AL.debug().alertEvents : 0,
        alertUi: AL ? AL.debug() : null,
        live: { on: LIVE.on, status: LIVE.status, forming: cells.map(function (c) { return c.liveForm || null; }), rev: cells.map(function (c) { return c.liveRev; }),
          banner: LIVE.banner || "", dirty: cells.map(function (c) { return !!c.liveDirty; }), stream: ST ? ST.debug() : null },
        save: { pending: Object.keys(SAVE.pending), failed: Object.assign({}, SAVE.failed), inflight: SAVE.inflight, unsaved: unsavedCount(),
          badge: $("stSave").textContent },
        fav: FAV.slice(), favBar: !$("favBar").classList.contains("hide"), favButtons: Array.prototype.map.call($("favBar").querySelectorAll("button[data-k]"), function (b) { return b.dataset.k; }),
        tool: activeCell() && activeCell().dm ? activeCell().dm.tool() : null,
        desk: { tfFav: DESK ? DESK.favs() : null, tfRecent: S.tfRecent || [], symRecent: S.symRecent || [], focus: DESK ? DESK.focused() : false,
          tfBar: Array.prototype.map.call($("tfQuick").querySelectorAll("button"), function (b) { return b.dataset.tf; }),
          countdown: DESK ? DESK.countdown() : null, range: DESK ? DESK.lastRange || null : null,
          data: $("sideData").classList.contains("on") ? $("sideData").innerText : null } };
    },
    placeOrder: function (o) { return placeOrder(o.side, o.type || "market", o.price, o); },
    desk: function () { return DESK; },
    watch: function () { return WL; },
    stream: function () { return ST; },
    pages: function () { return PG; },
    retrySaves: function () { retryNow(); }, toggleFav: function (k) { return toggleFav(k); }, flushAll: function () { flushAll(false); },
    notesDelay: function (ms) { if (ms != null) NOTES_DELAY = +ms; return NOTES_DELAY; },
    drawStyle: function () { return DS; }, measure: function () { return MS; }, drawStyles: function () { return DRAW_STYLES; },
    setStyle: setStyle, setScale: setScaleAll, settingsModal: settingsModal, chartMenuAt: function (x, y) {
      var c = activeCell(), r = c.chEl.getBoundingClientRect(); chartMenu(c, { clientX: r.left + x, clientY: r.top + y, preventDefault: function () {} });
    },
    toggleShow: toggleShow, settings: function (look) { S.look = Object.assign(S.look, look || {}); afterSettings(); },
    sessions: function (on) { S.show.sessions = on; S.show.levels = on; cells.forEach(function (c) { c.loadLevels(); c.computeOverlay(); }); },
    screenshot: function () { var cv = screenshot(activeCell()); return { w: cv.width, h: cv.height }; },
    toggleMax: toggleMax, scrubTo: function (t) { replayPause(); R.scrubbing = true; scrubApply(t, true); },
    scrubWindow: function () { return scrubWindow(); }, refreshAlerts: refreshAlerts, loadAll: function () { return activeCell().loadAll(); },
    alerts: function () { return AL; }, showAt: showAt,
    practiceAt: function () { return PR ? PR.at : null; },
    cells: function () { return cells; }, state: function () { return S; }, setTZ: setTZ, pickSymbol: pickSymbol,
    setLayout: function (k) { S.layout = k; buildGrid(); }, addIndicator: function (id) { addIndicator(activeCell(), id); }, replayTo: replayTo, replayStep: replayStep, replayExit: replayExit,
    openSetups: openSetupFile, showSetupAt: function (k) { return SU ? SU.show(k) : null; }, arm: arm, exportStatic: function () { return exportStatic(true); },
    setups: function () { return SU ? SU.state() : { name: null, list: [], cur: -1 }; },
    setupsUi: function () { return SU ? SU.debug() : null; }, idle: function () {
      return new Promise(function (res) { (function w() { if (cells.length && cells.every(function (c) { return c.busy <= 0 && !c.paging; }) && !(R && (R.stepping || R.scrubBusy)) && !(PR && PR.walking)) setTimeout(res, 120); else setTimeout(w, 60); })(); });
    }
  };
  boot();
})();
