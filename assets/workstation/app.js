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
  var PAGE = 3000, MAX_LOADED = 120000, EDGE = 40, MAGNET_PX = 20;
  var QUICK = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"];
  var PAL = ["#2962ff", "#f7a21b", "#e91e63", "#00bcd4", "#9c27b0", "#8bc34a", "#ff5722", "#795548"];
  var STYLES = ["candles", "bars", "hollow", "heikin", "line", "area"];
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
  var SETUPS = { name: null, list: [], cur: -1 };
  var bc = ("BroadcastChannel" in window) ? new BroadcastChannel("chartlab-ws") : null;
  var lastTool = {};
  var saveTimer = null, toastTimer = null, syncing = 0;

  function defaults() {
    return { layout: "1", cells: [cellCfg("EURUSD", "H1")], active: 0, tz: "MYT", magnet: "weak", keepDrawing: false,
      sync: { crosshair: true, time: false, symbol: false, replay: true }, preClean: false, side: "watch",
      sideOpen: true };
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
      return r.json().then(function (j) { if (!r.ok) throw new Error(j && j.error || ("HTTP " + r.status)); return j; });
    });
  }
  function put(path, body) { return api(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  function post(path, body) { return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); }
  function toast(msg, warn) {
    var m = $("stMsg"); m.textContent = msg; m.style.color = warn ? "var(--warn)" : "";
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { m.textContent = ""; }, warn ? 9000 : 4000);
  }
  function tfSec(tf) {
    var n = parseInt(tf.slice(1), 10) || 1, u = tf.charAt(0);
    return u === "M" && tf !== "MN" ? n * 60 : u === "H" ? n * 3600 : u === "D" ? n * 86400 : u === "W" ? n * 604800 : 2592000;
  }
  function digitsOf(sym) { var s = SYMS[sym]; return s && s.digits != null ? s.digits : 5; }
  function fmtP(v, sym) { return v == null || !isFinite(v) ? "—" : Number(v).toFixed(digitsOf(sym)); }
  function priceFormat(sym) { var d = digitsOf(sym); return { type: "price", precision: d, minMove: Math.pow(10, -d) }; }
  function isTyping(e) { var t = e.target; return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable); }
  function scheduleSave() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(function () {
      S.cells = cells.map(function (c) { return c.cfg; });
      var body = { windows: {} };
      api("/api/layout").then(function (j) {
        body = (j.layout && j.layout.windows) ? j.layout : body;
        body.windows[WIN] = S;
        return put("/api/layout", body);
      }).catch(function (e) { toast("layout not saved: " + e.message, true); });
      try { localStorage.setItem("chartlab.ws." + WIN, JSON.stringify(S)); } catch (e) { /* private mode */ }
    }, 700);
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
    var self = this;
    this.root.addEventListener("pointerdown", function () { setActive(self.index); }, true);
    this.root.addEventListener("pointerenter", function () { self.hover = true; });
    this.root.addEventListener("pointerleave", function () {
      self.hover = false;
      if (S.sync.crosshair) { syncCross(self, null, null); broadcast({ type: "cross", t: null }); }
    });
    this.chart = L.createChart(this.chEl, {
      autoSize: true,
      layout: { background: { type: "solid", color: "#131722" }, textColor: "#d1d4dc", fontSize: 11,
        fontFamily: '-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
        panes: { separatorColor: "#2a2e39", separatorHoverColor: "rgba(41,98,255,.35)", enableResize: true } },
      grid: { vertLines: { color: "#1b1f2b" }, horzLines: { color: "#1b1f2b" } },
      rightPriceScale: { borderColor: "#2a2e39", scaleMargins: { top: 0.08, bottom: 0.08 } },
      timeScale: { borderColor: "#2a2e39", timeVisible: true, secondsVisible: false, rightOffset: 8, barSpacing: 7,
        minBarSpacing: 0.001, enableConflation: true, shiftVisibleRangeOnNewBar: true },
      crosshair: { mode: S.magnet === "strong" ? 3 : 0, vertLine: { color: "#758696", style: 3, labelBackgroundColor: "#363c4e" },
        horzLine: { color: "#758696", style: 3, labelBackgroundColor: "#363c4e" } },
      localization: { timeFormatter: function (t) { return C.fmtTime(t, 0); } }
    });
    this.chart.subscribeCrosshairMove(function (p) { self.onCrosshair(p); });
    this.chart.timeScale().subscribeVisibleLogicalRangeChange(function (r) { self.onRange(r); });
    this.chart.subscribeClick(function (p) { self.onClick(p); });
    this.makeSeries();
  }
  Cell.prototype.sym = function () { return this.cfg.symbol; };
  Cell.prototype.makeSeries = function () {
    var st = this.cfg.style, o = { priceFormat: priceFormat(this.cfg.symbol), priceLineVisible: true, lastValueVisible: true };
    var saved = null;
    if (this.dm) { saved = this.exportDrawings(); this.dm.destroy(); this.dm = null; }
    if (this.ov) { this.ov.destroy(); this.ov = null; }
    if (this.markers) { try { this.markers.detach(); } catch (e) { /* gone */ } this.markers = null; }
    if (this.series) this.chart.removeSeries(this.series);
    if (st === "line") this.series = this.chart.addSeries(L.LineSeries, Object.assign(o, { color: "#d1d4dc", lineWidth: 2 }));
    else if (st === "area") this.series = this.chart.addSeries(L.AreaSeries, Object.assign(o, { lineColor: "#2962ff", topColor: "rgba(41,98,255,.35)", bottomColor: "rgba(41,98,255,0)", lineWidth: 2 }));
    else if (st === "bars") this.series = this.chart.addSeries(L.BarSeries, Object.assign(o, { upColor: "#26a69a", downColor: "#ef5350", thinBars: false }));
    else {
      var hollow = st === "hollow";
      this.series = this.chart.addSeries(L.CandlestickSeries, Object.assign(o, {
        upColor: hollow ? "rgba(0,0,0,0)" : "#26a69a", downColor: "#ef5350", borderUpColor: "#26a69a", borderDownColor: "#ef5350",
        wickUpColor: "#26a69a", wickDownColor: "#ef5350", borderVisible: true }));
    }
    this.series.priceScale().applyOptions({ mode: this.cfg.scale || 0 });
    var self = this;
    this.dm = new DR.DrawingManager(this.chart, this.series, {
      magnet: S.magnet === "off" ? "off" : S.magnet, stayInDrawingMode: !!S.keepDrawing, keyboard: false, dragToPlace: true,
      bars: function () { return self.lwc || []; },
      timeInfo: function () { return { timeZone: "UTC", intraday: tfSec(self.cfg.tf) < 86400 }; },
      formatLabel: function (lb) { return self.formatLabel(lb); }
    });
    this.dm.on("change", function () { if (!self.suppress) { self.pushUndo(); self.saveDrawings(); } refreshObjects(); });
    this.dm.on("tool", function (k) { if (activeCell() === self) paintTools(k); });
    this.dm.on("textEdit", function (d, pt) { self.editText(d, pt); });
    // The setup overlay gets bar TIMES only: placement needs nothing else, and the plugin's own outcome walk on BID bars
    // (no spread, no costs) then finds no fill, so it draws no P&L or win / loss colour of its own.
    this.ov = new DR.DrawingManager(this.chart, this.series, { interactive: false, keyboard: false,
      bars: function () { return self.timeBars(); },
      timeInfo: function () { return { timeZone: "UTC", intraday: tfSec(self.cfg.tf) < 86400 }; },
      formatLabel: function (lb) { return self.formatLabel(lb, true); } });
    if (saved) this.importDrawings(saved);
    this.setData(true);
    this.drawSetup();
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
  Cell.prototype.setData = function (keepView) {
    var lr = keepView ? this.chart.timeScale().getVisibleLogicalRange() : null;
    this.series.setData(this.refreshBars());
    this.rebuildInds();
    if (lr) this.chart.timeScale().setVisibleLogicalRange(lr);
    this.legendBar(null);
  };
  Cell.prototype.setBusy = function (on) { this.busy += on ? 1 : -1; this.busyEl.classList.toggle("hide", this.busy <= 0); };
  Cell.prototype.url = function (extra) {
    return "/api/bars?symbol=" + encodeURIComponent(this.cfg.symbol) + "&tf=" + this.cfg.tf + (S.preClean ? "&pre_clean=1" : "") + extra;
  };
  /** Load the symbol / timeframe: the latest bars, or a window around UTC time `at`. */
  Cell.prototype.load = function (at, view) {
    var self = this, sec = tfSec(this.cfg.tf), ver = (this.ver = (this.ver || 0) + 1);
    var q = at != null ? "&before=" + (at + 400 * sec) + "&limit=" + PAGE : "&limit=" + PAGE;
    this.setBusy(true); this.msgEl.classList.add("hide");
    return api(this.url(q)).then(function (j) {
      if (ver !== self.ver) return;
      self.B = { t: j.t, o: j.o, h: j.h, l: j.l, c: j.c, v: j.v };
      self.moreOld = j.more; self.moreNew = !!j.newer; self.preUntil = j.pre_clean_until; self.built = j.built;
      self.series.applyOptions({ priceFormat: priceFormat(self.cfg.symbol) });
      self.setData(false);
      if (self.drawSym !== self.cfg.symbol) self.loadDrawings();
      self.drawSetup();
      if (view) self.showRange(view.from, view.to);
      else if (at != null) self.showRange(at - 80 * sec, at + 60 * sec);
      else self.showLatest();
      self.fetchNotes();
      paintHeader();
    }).catch(function (e) {
      self.msgEl.textContent = e.message; self.msgEl.classList.remove("hide");
    }).then(function () { self.setBusy(false); });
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
    if (r.from < EDGE && this.moreOld && !this.paging) this.page(-1);
    else if (!R && r.to > n - EDGE && this.moreNew && !this.paging) this.page(1);
    if (R) return;
    if (S.sync.time && !syncing && activeCell() === this) syncTime(this);
  };
  /** Page older (-1) or newer (+1) bars in, keeping the view on the same bars; drop the far side past MAX_LOADED. */
  Cell.prototype.page = function (dir) {
    var self = this, B = this.B, ver = this.ver;
    if (!B.t.length) return;
    this.paging = true; this.setBusy(true);
    var q = dir < 0 ? "&before=" + B.t[0] + "&limit=" + PAGE : "&after=" + (B.t[B.t.length - 1] + 1) + "&limit=" + PAGE;
    api(this.url(q)).then(function (j) {
      if (ver !== self.ver || !j.t.length) { if (dir < 0) self.moreOld = false; else self.moreNew = false; return; }
      var ts = self.chart.timeScale(), lr = ts.getVisibleLogicalRange(), k = j.t.length, keys = ["t", "o", "h", "l", "c", "v"], shift = 0;
      keys.forEach(function (key) { B[key] = dir < 0 ? j[key].concat(B[key]) : B[key].concat(j[key]); });
      if (dir < 0) { self.moreOld = j.more; shift = k; } else self.moreNew = !!j.newer;
      var extra = R ? 0 : B.t.length - MAX_LOADED;
      if (extra > 0) {
        keys.forEach(function (key) { B[key] = dir < 0 ? B[key].slice(0, B.t.length - extra) : B[key].slice(extra); });
        if (dir < 0) self.moreNew = true; else { self.moreOld = true; shift -= extra; }
      }
      self.series.setData(self.refreshBars());
      self.rebuildInds();
      if (lr) ts.setVisibleLogicalRange({ from: lr.from + shift, to: lr.to + shift });
      self.drawSetup();
    }).catch(function (e) { toast(e.message, true); }).then(function () { self.paging = false; self.setBusy(false); });
  };
  Cell.prototype.fetchNotes = function () {
    var self = this, sym = this.cfg.symbol, tf = this.cfg.tf;
    api("/api/notes?symbol=" + sym + "&tf=" + tf + (S.preClean ? "&pre_clean=1" : "")).then(function (j) {
      if (self.cfg.symbol === sym && self.cfg.tf === tf) { self.notes = j.notes || []; paintStatus(); }
    }).catch(function () { /* the badge stays empty */ });
  };

  // -------------------------------------------------------------- indicators
  Cell.prototype.rebuildInds = function () {
    var self = this, ch = this.chart;
    this.indSeries.forEach(function (o) { o.series.forEach(function (s) { try { ch.removeSeries(s); } catch (e) { /* gone */ } }); });
    this.indSeries = [];
    var B = this.B, pane = 1;
    if (!B.t.length) { this.legendBar(null); return; }
    this.cfg.inds.forEach(function (ind, k) {
      var def = C.INDICATORS[ind.id]; if (!def) return;
      var outs = def.calc(B, ind.params), own = def.pane === "own", pi = own ? pane++ : 0, list = [];
      outs.forEach(function (o, j) {
        var col = j === 0 ? (ind.color || PAL[k % PAL.length]) : PAL[(k + j + 2) % PAL.length], s;
        var fmt = def.digits != null ? { type: "price", precision: def.digits, minMove: Math.pow(10, -def.digits) } : priceFormat(self.cfg.symbol);
        if (o.histogram) {
          s = ch.addSeries(L.HistogramSeries, { priceFormat: fmt, priceLineVisible: false, lastValueVisible: false, base: 0 }, pi);
          var data = [];
          for (var i = 0; i < B.t.length; i++) if (o.values[i] !== null && o.values[i] !== undefined) {
            data.push({ time: B.t[i] + OFF, value: o.values[i], color: o.updown ? (B.c[i] >= B.o[i] ? "rgba(38,166,154,.55)" : "rgba(239,83,80,.55)")
              : (o.values[i] >= 0 ? "rgba(38,166,154,.6)" : "rgba(239,83,80,.6)") });
          }
          s.setData(data);
        } else {
          s = ch.addSeries(L.LineSeries, { color: col, lineWidth: own ? 1.5 : (ind.id === "EMA" || ind.id === "SMA" ? 2 : 1),
            lineStyle: o.dash ? 2 : 0, priceFormat: fmt, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: false }, pi);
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
    this.legendBar(null);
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
      "</span><span class='src'>" + (this.built ? "built from M1 · " : "") + "FTMO BID" + (R ? " · REPLAY" : "") + "</span></div>";
    if (i >= 0 && i < n) {
      var ch = B.c[i] - B.o[i], pc = B.o[i] ? ch / B.o[i] * 100 : 0, cls = ch >= 0 ? "up" : "dn";
      h += "<div class='ohlc'><span>O <b class='" + cls + "'>" + fmtP(B.o[i], sym) + "</b></span><span>H <b class='" + cls + "'>" + fmtP(B.h[i], sym) +
        "</b></span><span>L <b class='" + cls + "'>" + fmtP(B.l[i], sym) + "</b></span><span>C <b class='" + cls + "'>" + fmtP(B.c[i], sym) +
        "</b></span><span class='" + cls + "'>" + (ch >= 0 ? "+" : "") + pc.toFixed(2) + "%</span></div>";
    }
    this.indSeries.forEach(function (o, k) {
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
    this.legend.querySelector(".tf").onclick = function (e) { setActive(self.index); tfMenu(e.target); };
    Array.prototype.forEach.call(this.legend.querySelectorAll(".ind a"), function (a) {
      a.onclick = function () {
        var k = +a.parentNode.dataset.k, ind = self.cfg.inds[k];
        if (a.dataset.a === "del") { self.cfg.inds.splice(k, 1); self.rebuildInds(); }
        else if (a.dataset.a === "vis") { ind.on = !ind.on; self.rebuildInds(); }
        else editIndicator(self, k);
        scheduleSave();
      };
    });
  };
  Cell.prototype.onCrosshair = function (p) {
    if (!p || p.time === undefined || !p.point) { if (this.hover) { this.legendBar(null); $("stBar").textContent = ""; } return; }
    if (!this.hover) return;                                   // a crosshair put here by another chart
    var tu = p.time - OFF, i = C.lastAtOrBefore(this.B.t, tu);
    this.legendBar(i);
    var price = this.series.coordinateToPrice(p.point.y);
    if (S.magnet === "weak" && i >= 0 && !this.dm.tool() && !syncing) {          // soft magnet: snap within MAGNET_PX
      var best = null, bd = MAGNET_PX + 1e-9, B = this.B, self = this;
      [B.h[i], B.l[i], B.c[i], B.o[i]].forEach(function (v) {
        var y = self.series.priceToCoordinate(v); if (y === null) return;
        var d = Math.abs(y - p.point.y); if (d < bd) { bd = d; best = v; }
      });
      if (best !== null) { syncing++; try { this.chart.setCrosshairPosition(best, p.time, this.series); } finally { syncing--; } price = best; }
    }
    $("stBar").innerHTML = "<b>" + C.fmtTime(tu, OFF) + "</b> " + S.tz + " · <b>" + fmtP(price, this.cfg.symbol) + "</b>";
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
    if (R && R.picking && p && p.time !== undefined) { R.picking = false; $("rpPick").classList.remove("armed"); replayStart(p.time - OFF); }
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
    refreshObjects();
  };
  /** The drawings in this cell belong to `drawSym` (null while another symbol's are loading). */
  Cell.prototype.loadDrawings = function () {
    var self = this, sym = this.cfg.symbol;
    this.flushDrawings();
    if (this.drawSym !== sym) { this.drawSym = null; this.importDrawings([]); }
    api("/api/drawings/" + sym).then(function (j) {
      if (self.cfg.symbol !== sym) return;
      self.importDrawings(j.drawings); self.drawSym = sym; self.undo = [JSON.stringify(j.drawings)]; self.redo = [];
    }).catch(function (e) { toast("drawings: " + e.message, true); });
  };
  Cell.prototype.saveDrawings = function () {
    var self = this;
    clearTimeout(this.dTimer);
    this.dTimer = setTimeout(function () { self.flushDrawings(); }, 400);
  };
  Cell.prototype.flushDrawings = function () {
    if (!this.dTimer) return;
    clearTimeout(this.dTimer); this.dTimer = null;
    var self = this, sym = this.drawSym, list = this.exportDrawings();
    if (!sym) return;
    put("/api/drawings/" + sym, { drawings: list }).then(function () {
      cells.forEach(function (c) { if (c !== self && c.drawSym === sym) c.importDrawings(list); });
      broadcast({ type: "drawings", symbol: sym });
    }).catch(function (e) { toast("drawings not saved: " + e.message, true); });
  };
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
    if (this.markers) { this.markers.setMarkers([]); }
    var s = this.setup, B = this.B; if (!s || !B.t.length || s.symbol && s.symbol !== this.cfg.symbol) return;
    var now = R ? R.cursor : Infinity, sec = tfSec(this.cfg.tf), self = this;
    if (s.trigger_time > now) return;
    (s.zones || []).forEach(function (z) {
      if (z.start > now) return;
      var end = Math.min(z.end, now);
      var col = z.color || (s.dir === "long" ? "#26a69a" : "#ef5350");
      self.ov.add({ kind: "rectangle", points: [{ time: self.snap(z.start) + OFF, price: z.high }, { time: self.snap(end) + sec + OFF, price: z.low }],
        style: Object.assign(DR.defaultStyleFor("rectangle"), { color: col, backgroundColor: col, transparency: 80, fillBackground: true, width: 1 }),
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
        style: Object.assign(DR.defaultStyleFor(kind), { stopLevel: Math.abs(s.entry_price - s.stop), profitLevel: Math.abs(target - s.entry_price),
          showStats: true }) });
    }
    var mk = [];
    if (s.entry_time <= now) mk.push({ time: this.snap(s.entry_time) + OFF, position: s.dir === "long" ? "belowBar" : "aboveBar",
      color: s.dir === "long" ? "#26a69a" : "#ef5350", shape: s.dir === "long" ? "arrowUp" : "arrowDown", text: s.dir === "long" ? "Buy" : "Sell" });
    if (s.exit_time != null && s.exit_time <= now) mk.push({ time: this.snap(s.exit_time) + OFF, position: s.dir === "long" ? "aboveBar" : "belowBar",
      color: "#d1d4dc", shape: "circle", text: "Exit" + (s.net != null ? " " + fmtNet(s) : "") });
    mk.sort(function (a, b) { return a.time - b.time; });
    if (!this.markers) this.markers = L.createSeriesMarkers(this.series, mk); else this.markers.setMarkers(mk);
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
    if (SYMS[sym].timeframes.indexOf(this.cfg.tf) < 0) this.cfg.tf = "H1";
    this.cfg.symbol = sym; this.setup = this.setup && this.setup.symbol === sym ? this.setup : null;
    loadCosts(sym);
    if (R) { replayAddCell(this); } else this.load(null);
    scheduleSave(); paintHeader();
  };
  Cell.prototype.setTF = function (tf) {
    if (SYMS[this.cfg.symbol].timeframes.indexOf(tf) < 0) { toast(this.cfg.symbol + " has no " + tf, true); return; }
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
  function buildGrid() {
    var lay = LAYOUTS[S.layout] || LAYOUTS["1"], g = $("grid");
    g.style.gridTemplateColumns = lay.cols; g.style.gridTemplateRows = lay.rows;
    g.style.gridTemplateAreas = lay.areas ? lay.areas.join(" ") : "";
    while (cells.length > lay.n) cells.pop().destroy();
    while (S.cells.length < lay.n) {
      var base = S.cells[S.cells.length - 1] || cellCfg("EURUSD", "H1");
      var next = ["H4", "H1", "M15", "D1", "M5", "W1", "M30", "M1"][S.cells.length % 8];
      S.cells.push(cellCfg(base.symbol, next));
    }
    for (var i = 0; i < lay.n; i++) {
      if (!cells[i]) {
        var c = new Cell(i, S.cells[i]); cells[i] = c; g.appendChild(c.root);
        if (lay.areas) c.root.style.gridArea = "abcdefgh".charAt(i);
        loadCosts(c.cfg.symbol);
        if (R) replayAddCell(c); else c.load(null);
      } else if (lay.areas) cells[i].root.style.gridArea = "abcdefgh".charAt(i); else cells[i].root.style.gridArea = "";
    }
    S.cells = S.cells.slice(0, Math.max(lay.n, 1)).concat(S.cells.slice(lay.n));
    if (S.active >= lay.n) S.active = 0;
    setActive(S.active);
    cells.forEach(function (c, k) { c.root.classList.toggle("active", k === S.active); });
  }

  // ------------------------------------------------------------------ header / tools / side
  function paintHeader() {
    var c = activeCell(); if (!c) return;
    if (document.activeElement !== $("symIn")) $("symIn").value = c.cfg.symbol;
    var q = $("tfQuick"); q.innerHTML = "";
    var tfs = (SYMS[c.cfg.symbol] || {}).timeframes || QUICK;
    QUICK.concat(QUICK.indexOf(c.cfg.tf) < 0 ? [c.cfg.tf] : []).forEach(function (tf) {
      if (tfs.indexOf(tf) < 0) return;
      var b = el("button", "tb" + (tf === c.cfg.tf ? " on" : ""), tf); b.onclick = function () { c.setTF(tf); }; q.appendChild(b);
    });
    seg("styleSeg", "style", c.cfg.style); seg("scaleSeg", "scale", String(c.cfg.scale || 0)); seg("tzSeg", "tz", S.tz);
    paintStatus();
    var wl = document.querySelectorAll(".wl");
    for (var i = 0; i < wl.length; i++) wl[i].classList.toggle("cur", wl[i].dataset.s === c.cfg.symbol);
  }
  function seg(id, key, val) {
    var b = $(id).querySelectorAll("button");
    for (var i = 0; i < b.length; i++) b[i].classList.toggle("on", b[i].dataset[key] === val);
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
  }
  function arm(kind) {
    var c = activeCell(); if (!c) return;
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
      return { label: k[1], on: lastTool[g.g] === k[0], run: function () { lastTool[g.g] = k[0]; arm(k[0]); } };
    }), g.title);
  }
  function toolAction(a) {
    var c = activeCell(); if (!c) return;
    if (a === "magnet") {
      S.magnet = S.magnet === "weak" ? "strong" : S.magnet === "strong" ? "off" : "weak";
      cells.forEach(function (x) {
        x.dm.setMagnet(S.magnet);
        x.chart.applyOptions({ crosshair: { mode: S.magnet === "strong" ? 3 : 0 } });
      });
      toast("Magnet: " + S.magnet + (S.magnet === "weak" ? " (snaps within " + MAGNET_PX + " px of a high / low / close)" : ""));
    } else if (a === "keep") { S.keepDrawing = !S.keepDrawing; cells.forEach(function (x) { x.dm.setStayInDrawingMode(S.keepDrawing); }); }
    else if (a === "hide") { var v = !c.dm.drawingsVisible(); cells.forEach(function (x) { x.dm.setDrawingsVisible(v); }); }
    else if (a === "undo") c.undoStep(true);
    else if (a === "redo") c.undoStep(false);
    else if (a === "clear") { if (confirm("Remove every drawing on " + c.cfg.symbol + "?")) { c.dm.clear(); } }
    paintTools(c.dm.tool()); scheduleSave();
  }
  function popup(x, y, items, head) {
    var p = $("pop"); p.innerHTML = head ? "<div class='hd'>" + esc(head) + "</div>" : "";
    items.forEach(function (it) {
      if (it.html) { var w = el("div", it.cls || "", it.html); p.appendChild(w); if (it.bind) it.bind(w); return; }
      var d = el("div", "it" + (it.on ? " on" : ""), esc(it.label)); d.onclick = function () { hidePop(); it.run(); }; p.appendChild(d);
    });
    p.classList.remove("hide");
    var w = p.offsetWidth, h = p.offsetHeight;
    p.style.left = Math.min(x, innerWidth - w - 6) + "px"; p.style.top = Math.min(y, innerHeight - h - 6) + "px";
  }
  function hidePop() { $("pop").classList.add("hide"); }
  function tfMenu(anchor) {
    var c = activeCell(), r = anchor.getBoundingClientRect(), tfs = SYMS[c.cfg.symbol].timeframes, items = [];
    GROUPS.forEach(function (g) {
      var list = g[1].filter(function (tf) { return tfs.indexOf(tf) >= 0; }); if (!list.length) return;
      items.push({ html: "<div class='hd'>" + g[0] + "</div><div class='tfrow'>" + list.map(function (tf) {
        return "<button class='tb" + (tf === c.cfg.tf ? " on" : "") + "' data-tf='" + tf + "'>" + tf + "</button>"; }).join("") + "</div>",
        bind: function (w) { Array.prototype.forEach.call(w.querySelectorAll("button"), function (b) { b.onclick = function () { hidePop(); c.setTF(b.dataset.tf); }; }); } });
    });
    popup(r.left, r.bottom + 4, items);
  }

  // ------------------------------------------------------------------ side panel
  function buildSide() {
    Array.prototype.forEach.call(document.querySelectorAll("#side .tab"), function (t) {
      t.onclick = function () {
        if (t.dataset.side === "close") { S.sideOpen = !S.sideOpen; } else { S.side = t.dataset.side; S.sideOpen = true; }
        paintSide(); scheduleSave();
      };
    });
    paintSide();
  }
  function paintSide() {
    $("side").classList.toggle("closed", !S.sideOpen);
    Array.prototype.forEach.call(document.querySelectorAll("#side .tab"), function (t) { t.classList.toggle("on", t.dataset.side === S.side); });
    $("sideWatch").classList.toggle("on", S.side === "watch"); $("sideSetups").classList.toggle("on", S.side === "setups");
    $("sideObjects").classList.toggle("on", S.side === "objects");
    if (S.side === "watch") paintWatch(); else if (S.side === "objects") refreshObjects(); else loadSetupFiles();
  }
  var WATCH = {};
  function paintWatch() {
    var w = $("sideWatch"), c = activeCell();
    w.innerHTML = SYMLIST.map(function (s) {
      var q = WATCH[s.symbol];
      var ch = q ? (q.c - q.p) / q.p * 100 : null;
      return "<div class='wl" + (c && c.cfg.symbol === s.symbol ? " cur" : "") + "' data-s='" + s.symbol + "'><span class='s'>" + s.symbol + "</span><span class='p'>" +
        (q ? fmtP(q.c, s.symbol) : "") + "</span><span class='c " + (ch == null ? "" : ch >= 0 ? "up" : "dn") + "'>" + (ch == null ? "" : (ch >= 0 ? "+" : "") + ch.toFixed(2) + "%") + "</span></div>";
    }).join("");
    Array.prototype.forEach.call(w.querySelectorAll(".wl"), function (r) { r.onclick = function () { pickSymbol(r.dataset.s); }; });
    SYMLIST.forEach(function (s) {
      if (WATCH[s.symbol] !== undefined) return;
      WATCH[s.symbol] = null;
      api("/api/bars?symbol=" + s.symbol + "&tf=D1&limit=2").then(function (j) {
        if (j.c.length === 2) { WATCH[s.symbol] = { c: j.c[1], p: j.c[0] }; if (S.side === "watch") paintWatchRow(s.symbol); }
      }).catch(function () { /* left blank */ });
    });
  }
  function paintWatchRow(sym) {
    var r = document.querySelector(".wl[data-s='" + sym + "']"), q = WATCH[sym]; if (!r || !q) return;
    var ch = (q.c - q.p) / q.p * 100;
    r.querySelector(".p").textContent = fmtP(q.c, sym);
    var cc = r.querySelector(".c"); cc.className = "c " + (ch >= 0 ? "up" : "dn"); cc.textContent = (ch >= 0 ? "+" : "") + ch.toFixed(2) + "%";
  }
  function pickSymbol(sym) {
    sym = String(sym || "").toUpperCase().trim();
    if (!SYMS[sym]) { toast("unknown symbol " + sym, true); return; }
    if (S.sync.symbol) { cells.forEach(function (c) { c.setSymbol(sym); }); broadcast({ type: "symbol", symbol: sym }); }
    else activeCell().setSymbol(sym);
    if (S.side === "watch") paintWatch();
  }
  function refreshObjects() {
    if (S.side !== "objects") return;
    var c = activeCell(), w = $("sideObjects"); if (!c || !c.dm) return;
    var list = c.dm.drawings();
    if (!list.length) { w.innerHTML = "<div class='row small muted'>No drawings on " + esc(c.cfg.symbol) + ". They are saved per symbol in workspace/drawings/" + esc(c.cfg.symbol) + ".json (UTC).</div>"; return; }
    w.innerHTML = list.map(function (d) {
      var t = d.points && d.points[0] ? C.fmtTime(d.points[0].time - OFF, OFF) : "";
      return "<div class='ob' data-id='" + esc(d.id) + "'><span class='k'>" + esc(d.name || KIND_LABEL[d.kind] || d.kind) + " <span class='muted'>" + t + "</span></span>" +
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

  // ------------------------------------------------------------------ setups
  function loadSetupFiles() {
    api("/api/setups").then(function (j) {
      var sel = $("setFile"), cur = SETUPS.name;
      sel.innerHTML = "<option value=''>— setup file —</option>" + j.files.map(function (f) { return "<option" + (f === cur ? " selected" : "") + ">" + esc(f) + "</option>"; }).join("") +
        (cur && j.files.indexOf(cur) < 0 ? "<option selected>" + esc(cur) + "</option>" : "");
      $("setInfo").textContent = j.files.length ? "" : "No files yet: put {clock, symbol, timeframe, rows} JSON in " + j.folder + ", or Paste.";
    }).catch(function (e) { toast(e.message, true); });
    paintSetups();
  }
  function openSetupFile(name, focusId) {
    if (!name) return Promise.resolve();
    return api("/api/setups/" + encodeURIComponent(name)).then(function (j) {
      SETUPS = { name: name, list: j.setups, cur: -1, label: j.label, clock: j.clock };
      var sel = $("setFile");
      if (!Array.prototype.some.call(sel.options, function (o) { return o.value === name; })) sel.add(new Option(name, name));
      sel.value = name;
      $("setInfo").textContent = j.count + " setups · rows clock " + j.clock + " (shown in " + S.tz + ")";
      paintSetups();
      var k = focusId ? j.setups.findIndex(function (s) { return s.id === focusId; }) : -1;
      if (k >= 0) showSetupAt(k);
    }).catch(function (e) { $("setInfo").textContent = e.message; toast(e.message, true); });
  }
  function paintSetups() {
    var w = $("setList");
    w.innerHTML = SETUPS.list.map(function (s, k) {
      var n = s.net != null ? "<span class='n " + (s.net >= 0 ? "up" : "dn") + "'>" + fmtNet(s) + "</span>" : "";
      return "<div class='su" + (k === SETUPS.cur ? " cur" : "") + "' data-k='" + k + "'><div class='a'><span class='d " + s.dir + "'>" + (s.dir === "long" ? "L" : "S") +
        "</span><b>" + esc(s.symbol || "") + "</b><span>" + esc(s.tf) + "</span><span class='t'>" + C.fmtTime(s.entry_time, OFF) + "</span>" +
        "<span class='flex'></span>" + n + "</div><div class='muted'>" + esc(s.label || s.id) + (s.rr ? " · RR " + s.rr : "") + "</div></div>";
    }).join("");
    Array.prototype.forEach.call(w.querySelectorAll(".su"), function (r) { r.onclick = function () { showSetupAt(+r.dataset.k); }; });
  }
  function showSetupAt(k) {
    var s = SETUPS.list[k]; if (!s) return;
    SETUPS.cur = k; paintSetups();
    var c = activeCell();
    if (s.tf && SYMS[s.symbol || c.cfg.symbol] && SYMS[s.symbol || c.cfg.symbol].timeframes.indexOf(s.tf) >= 0 && c.cfg.tf !== s.tf && !c.cfg.keepTf) c.cfg.tf = s.tf;
    if (s.symbol) loadCosts(s.symbol);
    var r = document.querySelector(".su.cur"); if (r) r.scrollIntoView({ block: "nearest" });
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
        SETUPS = { name: null, list: j.setups, cur: -1, label: "pasted", clock: j.clock };
        $("setInfo").textContent = j.count + " pasted setups · clock " + j.clock; closeModal(); S.side = "setups"; paintSide(); paintSetups();
        if (j.setups.length) showSetupAt(0);
      }).catch(function (e) { $("pErr").textContent = e.message; });
    };
  }

  // ------------------------------------------------------------------ indicators UI
  function indicatorsModal() {
    var c = activeCell();
    modal("Indicators · " + c.cfg.symbol + " " + c.cfg.tf, "<div class='cat'>" + Object.keys(C.INDICATORS).map(function (id) {
      var d = C.INDICATORS[id], p = Object.keys(d.params).map(function (k) { return k + " " + d.params[k]; }).join(", ");
      return "<span><b>" + esc(d.name) + "</b> <span class='muted'>" + esc(p) + " · " + (d.pane === "own" ? "own pane" : "on price") + "</span></span><button class='tb' data-id='" + id + "'>Add</button>";
    }).join("") + "</div><p class='muted'>Computed in the page from the bars on the chart (bar i reads bars up to i only; tested). In replay they see only the revealed bars.</p>");
    Array.prototype.forEach.call(document.querySelectorAll("#mBody button[data-id]"), function (b) {
      b.onclick = function () {
        var d = C.INDICATORS[b.dataset.id];
        c.cfg.inds.push({ id: b.dataset.id, params: JSON.parse(JSON.stringify(d.params)), on: true, color: PAL[c.cfg.inds.length % PAL.length] });
        c.rebuildInds(); scheduleSave(); toast(d.name + " added");
      };
    });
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
      ind.color = $("iCol").value; c.rebuildInds(); scheduleSave(); closeModal();
    };
  }
  function modal(title, html) { $("mTitle").textContent = title; $("mBody").innerHTML = html; $("modal").classList.remove("hide"); }
  function closeModal() { $("modal").classList.add("hide"); $("mBody").innerHTML = ""; }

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
      if (noOpen !== true) window.open(j.url, "_blank");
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
    S.layout = "3c"; S.cells = tfs.map(function (tf, i) { var o = cellCfg(sym, tf); o.inds = (S.cells[i] && S.cells[i].inds) || o.inds; return o; });
    cells.forEach(function (c) { c.destroy(); }); cells = [];
    S.sync.crosshair = true; buildGrid(); scheduleSave();
  }
  function syncMenu(btn) {
    var r = btn.getBoundingClientRect(), k = [["crosshair", "Crosshair (by time, every chart and window)"], ["time", "Scroll / zoom (same time window)"],
      ["symbol", "Symbol (all charts follow the symbol you pick)"], ["replay", "Replay time (every chart and window)"]];
    popup(r.left, r.bottom + 4, k.map(function (x) {
      return { label: (S.sync[x[0]] ? "☑ " : "☐ ") + x[1], run: function () { S.sync[x[0]] = !S.sync[x[0]]; scheduleSave(); syncMenu(btn); } };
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
      if (c.drawSym === m.symbol && !c.dTimer) { c.drawSym = null; c.loadDrawings(); }
    });
    else if (m.type === "replay" && S.sync.replay) {
      if (m.cursor == null) { if (R) replayExit(true); }
      else if (!R || R.cursor == null) replayTo(m.cursor, true);
      else if (R.cursor !== m.cursor) replayStep(m.cursor, true);
    }
  }
  function help() {
    modal("ChartLab Workstation", "<div class='keys'>" + [["Alt+G", "go to a date"], ["Alt+R", "back to the latest bars"], ["Esc", "cursor; cancel a drawing"],
      ["Del / Backspace", "remove the selected drawing"], ["Ctrl+Z / Ctrl+Y", "undo / redo drawings"], ["/", "indicators"], ["Shift+R", "replay"],
      ["Space", "replay: play / pause"], ["Shift+→", "replay: one step"], ["[ and ]", "previous / next setup"], ["← →", "pan one bar"],
      ["+ / −", "zoom"], ["Shift (drawing)", "45° / square, magnet off"], ["Ctrl (drawing)", "invert the magnet; Ctrl+drag clones"]].map(function (k) {
      return "<b>" + k[0] + "</b><span>" + k[1] + "</span>"; }).join("") + "</div>" +
      "<p class='muted'>Bars: priceData only (FTMO BID, server clock converted to UTC), the verified-clean years from 2022. Built timeframes (M2..H12) are " +
      "binned from M1 on the FTMO server clock. A chart is a picture, not evidence: nothing here checks a system for look-ahead.</p>" +
      "<p class='muted'>Drawings: workspace/drawings/&lt;SYMBOL&gt;.json (UTC). Setups: workspace/setups/*.json. Exports: workspace/exports/. " +
      "Position tools add the net R after priceData's FTMO costs (market entry: the target pays 1 market fill, the stop 2).</p>");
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
  function replayStart(t) { return replayTo(Math.floor(t / 60) * 60, false); }
  /** Jump every chart to cursor t (UTC seconds, minute aligned): fresh buffers, every chart rebuilt. */
  function replayTo(t, fromRemote) {
    if (!R) { R = { cursor: null, picking: false, playing: false, buf: {}, timer: null, gen: 0 }; $("replayBar").classList.remove("hide"); }
    replayPause();
    R.cursor = Math.floor(t / 60) * 60; R.buf = {}; R.gen++; R.picking = false;
    $("rpPick").classList.remove("armed");
    var jobs = cells.map(function (c) { return replayAddCell(c); });
    paintReplay();
    if (!fromRemote && S.sync.replay) broadcast({ type: "replay", cursor: R.cursor });
    return Promise.all(jobs);
  }
  function replayTfs(sym) {
    var o = []; cells.forEach(function (c) { if (c.cfg.symbol === sym && o.indexOf(c.cfg.tf) < 0) o.push(c.cfg.tf); }); return o;
  }
  function binsUrl(sym, tfs, from, to) {
    return "/api/bins?symbol=" + sym + "&tfs=" + tfs.join(",") + "&from=" + from + "&to=" + to + (S.preClean ? "&pre_clean=1" : "");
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
      var nb = { sym: sym, tfs: tfs, from: from, to: to, m: { t: j.t, o: j.o, h: j.h, l: j.l, c: j.c, v: j.v }, bins: j.bins };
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
        c.fold = { folder: new C.Folder(m, bins), next: first < 0 ? 0 : first, buf: b };
        replayAdvanceCell(c, cur);
        c.series.applyOptions({ priceFormat: priceFormat(c.cfg.symbol) });
        c.setData(false); c.drawSetup(); c.showLatestReplay();
        if (c.drawSym !== c.cfg.symbol) c.loadDrawings();
        c.fetchNotes(); paintHeader();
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
        if (c.B.t.length - n0 > 50 || c.cfg.style === "heikin") c.setData(true);
        else {
          var bars = c.refreshBars();
          for (var i = Math.max(0, n0 - 1); i < bars.length; i++) c.series.update(bars[i]);
          c.rebuildInds();
        }
        c.drawSetup();
      });
      var big = Object.keys(R.buf).some(function (k) { var b = R.buf[k]; return b && !b.then && b.m.t.length > BUF_MAX; });
      paintReplay();
      if (!fromRemote && S.sync.replay) broadcast({ type: "replay", cursor: R.cursor });
      if (big) return replayTo(R.cursor, true);                      // start a fresh, small buffer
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
    $("replayBar").classList.add("hide");
    cells.forEach(function (c) { c.fold = null; c.load(null); });
    if (!fromRemote && S.sync.replay) broadcast({ type: "replay", cursor: null });
  }
  function paintReplay() {
    $("rpTime").textContent = R && R.cursor != null ? "at " + C.fmtTime(R.cursor, OFF) + " " + S.tz + " (bars opening before it are shown)" : "";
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
    paintHeader(); paintSetups(); paintReplay(); scheduleSave();
  }

  // ------------------------------------------------------------------ keys and wiring
  function bind() {
    $("symIn").onkeydown = function (e) { if (e.key === "Enter") { pickSymbol($("symIn").value); $("symIn").blur(); } else if (e.key === "Escape") { $("symIn").blur(); paintHeader(); } };
    $("symIn").onchange = function () { if (SYMS[$("symIn").value.toUpperCase()]) pickSymbol($("symIn").value); };
    $("tfMore").onclick = function () { tfMenu($("tfMore")); };
    Array.prototype.forEach.call(document.querySelectorAll("#styleSeg button"), function (b) {
      b.onclick = function () { var c = activeCell(); c.cfg.style = b.dataset.style; c.makeSeries(); paintHeader(); scheduleSave(); };
    });
    Array.prototype.forEach.call(document.querySelectorAll("#scaleSeg button"), function (b) {
      b.onclick = function () { var c = activeCell(); c.cfg.scale = +b.dataset.scale; c.series.priceScale().applyOptions({ mode: c.cfg.scale }); paintHeader(); scheduleSave(); };
    });
    Array.prototype.forEach.call(document.querySelectorAll("#tzSeg button"), function (b) { b.onclick = function () { setTZ(b.dataset.tz); }; });
    $("btnInd").onclick = indicatorsModal;
    $("btnLayout").onclick = function () { layoutMenu($("btnLayout")); };
    $("btnSync").onclick = function () { syncMenu($("btnSync")); };
    $("btnReplay").onclick = replayToggle;
    $("btnGoto").onclick = gotoDate;
    $("btnExport").onclick = function () { exportStatic().catch(function () { /* toasted */ }); };
    $("btnWindow").onclick = openWindow;
    $("btnHelp").onclick = help;
    $("mClose").onclick = closeModal;
    $("modal").onclick = function (e) { if (e.target === $("modal")) closeModal(); };
    $("stNotes").onclick = function () {
      var c = activeCell();
      modal("Data notes · " + c.cfg.symbol + " " + c.cfg.tf, (c.notes || []).map(function (n) { return "<p>" + (n.level === "warn" ? "⚠ " : "✓ ") + esc(n.text) + "</p>"; }).join(""));
    };
    $("setFile").onchange = function () { openSetupFile($("setFile").value); };
    $("setPaste").onclick = pasteSetups;
    $("rpPick").onclick = function () { if (R) { R.picking = true; $("rpPick").classList.add("armed"); } };
    $("rpGo").onclick = function () { var t = C.parseTime($("rpDate").value, OFF); if (isFinite(t)) replayStart(t); else toast("replay: use YYYY-MM-DD HH:MM", true); };
    $("rpPlay").onclick = function () { replayPlay(); }; $("rpStep").onclick = function () { replayStep(); }; $("rpExit").onclick = function () { replayExit(); };
    document.addEventListener("pointerdown", function (e) { if (!$("pop").contains(e.target)) hidePop(); }, true);
    window.addEventListener("keydown", function (e) {
      if (isTyping(e)) return;
      var c = activeCell(), k = e.key, mod = e.ctrlKey || e.metaKey;
      if (k === "Escape") { hidePop(); closeModal(); if (c.dm.tool()) { c.dm.cancelPending(); c.dm.setTool(null); } else c.dm.select([]); paintTools(null); return; }
      if ((k === "Delete" || k === "Backspace") && c.dm.selection().length) { c.dm.selection().slice().forEach(function (id) { var d = c.dm.get(id); if (d && !d.locked) c.dm.remove(id); }); e.preventDefault(); return; }
      if (mod && (k === "z" || k === "Z")) { c.undoStep(!e.shiftKey); e.preventDefault(); return; }
      if (mod && (k === "y" || k === "Y")) { c.undoStep(false); e.preventDefault(); return; }
      if (e.altKey && (k === "g" || k === "G")) { gotoDate(); e.preventDefault(); return; }
      if (e.altKey && (k === "r" || k === "R")) { c.load(null); e.preventDefault(); return; }
      if (e.shiftKey && (k === "R")) { replayToggle(); e.preventDefault(); return; }
      if (k === "/") { indicatorsModal(); e.preventDefault(); return; }
      if (R && k === " ") { replayPlay(); e.preventDefault(); return; }
      if (R && e.shiftKey && k === "ArrowRight") { replayStep(); e.preventDefault(); return; }
      if (k === "]" || k === "[") { if (SETUPS.list.length) showSetupAt(Math.max(0, Math.min(SETUPS.list.length - 1, SETUPS.cur + (k === "]" ? 1 : -1)))); return; }
      var ts = c.chart.timeScale(), lr = ts.getVisibleLogicalRange(); if (!lr) return;
      if (k === "ArrowLeft" || k === "ArrowRight") { var d = k === "ArrowLeft" ? -1 : 1; ts.setVisibleLogicalRange({ from: lr.from + d, to: lr.to + d }); e.preventDefault(); }
      else if (k === "+" || k === "=" || k === "-") { var f = k === "-" ? 1.25 : 0.8, mid = (lr.from + lr.to) / 2, h = (lr.to - lr.from) / 2 * f; ts.setVisibleLogicalRange({ from: mid - h, to: mid + h }); }
    });
    if (bc) bc.onmessage = function (ev) { onBroadcast(ev.data); };
    try { if (WIN !== "main") { localStorage.setItem("chartlab.ws." + WIN + ".open", "1"); window.addEventListener("beforeunload", function () { localStorage.removeItem("chartlab.ws." + WIN + ".open"); }); } } catch (e) { /* private */ }
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    if (!L || !DR || !C) { document.body.innerHTML = "<p style='padding:20px;color:#ef5350'>A library failed to load (assets/workstation/lib).</p>"; return; }
    Promise.all([api("/api/info"), api("/api/symbols"), api("/api/layout").catch(function () { return { layout: null }; })]).then(function (r) {
      INFO = r[0]; GROUPS = INFO.groups; SYMLIST = r[1].symbols;
      SYMLIST.forEach(function (s) { SYMS[s.symbol] = s; });
      $("symList").innerHTML = SYMLIST.map(function (s) { return "<option value='" + s.symbol + "'>"; }).join("");
      $("stFeed").textContent = INFO.feed + " · ChartLab " + INFO.version + (WIN !== "main" ? " · window " + WIN : "");
      var saved = r[2].layout && r[2].layout.windows && r[2].layout.windows[WIN];
      if (!saved) { try { saved = JSON.parse(localStorage.getItem("chartlab.ws." + WIN) || "null"); } catch (e) { saved = null; } }
      if (saved && saved.cells && saved.cells.length) S = Object.assign(defaults(), saved, { sync: Object.assign(defaults().sync, saved.sync || {}) });
      if (QS.get("tz") && C.TZ[QS.get("tz").toUpperCase()] !== undefined) S.tz = QS.get("tz").toUpperCase();
      if (QS.get("symbol") && SYMS[QS.get("symbol").toUpperCase()]) { S.layout = "1"; S.cells = [cellCfg(QS.get("symbol").toUpperCase(), (QS.get("tf") || "H1").toUpperCase())]; S.active = 0; }
      S.cells.forEach(function (c) { if (!SYMS[c.symbol]) c.symbol = "EURUSD"; if (SYMS[c.symbol].timeframes.indexOf(c.tf) < 0) c.tf = "H1"; if (STYLES.indexOf(c.style) < 0) c.style = "candles"; c.inds = c.inds || []; });
      OFF = C.TZ[S.tz] || 0;
      buildTools(); buildSide(); bind(); buildGrid();
      if (QS.get("setups")) { S.side = "setups"; S.sideOpen = true; paintSide(); openSetupFile(QS.get("setups"), QS.get("setup")); }
    }).catch(function (e) {
      document.body.innerHTML = "<p style='padding:20px;color:#ef5350'>ChartLab server not reachable: " + esc(e.message) + ". Start it with <code>python run.py serve</code>.</p>";
    });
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
            notes: c.notes, setup: c.setup ? c.setup.id : null, seriesBars: c.series.data().length };
        }) };
    },
    cells: function () { return cells; }, state: function () { return S; }, setTZ: setTZ, pickSymbol: pickSymbol,
    setLayout: function (k) { S.layout = k; buildGrid(); }, replayTo: replayTo, replayStep: replayStep, replayExit: replayExit,
    openSetups: openSetupFile, showSetupAt: showSetupAt, arm: arm, exportStatic: function () { return exportStatic(true); },
    setups: function () { return SETUPS; }, idle: function () {
      return new Promise(function (res) { (function w() { if (cells.length && cells.every(function (c) { return c.busy <= 0 && !c.paging; }) && !(R && R.stepping)) setTimeout(res, 120); else setTimeout(w, 60); })(); });
    }
  };
  boot();
})();
