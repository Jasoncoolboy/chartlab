/* ChartLab Workstation core: pure functions shared by the page and its node tests (tests/workstation_core.test.js).
 * No DOM, no chart library. Every time is a UTC epoch in SECONDS; a display zone only adds its offset on screen.
 *
 * Causality: every indicator value at bar i reads bars 0..i only (the node tests cut the input at i and compare), and
 * the replay Folder builds a bar still forming from the M1 bars revealed so far, nothing later.
 */
(function (root) {
  "use strict";

  var TZ = { UTC: 0, MYT: 8 * 3600 };
  var TZ_LABEL = { UTC: "UTC", MYT: "MYT (UTC+8)" };

  function p2(n) { return n < 10 ? "0" + n : "" + n; }

  /** "YYYY-MM-DD HH:MM" of a UTC epoch shown in a zone offset by `off` seconds. */
  function fmtTime(t, off, dateOnly) {
    if (t === null || t === undefined || !isFinite(t)) return "—";
    var d = new Date((t + (off || 0)) * 1000);
    var s = d.getUTCFullYear() + "-" + p2(d.getUTCMonth() + 1) + "-" + p2(d.getUTCDate());
    return dateOnly ? s : s + " " + p2(d.getUTCHours()) + ":" + p2(d.getUTCMinutes());
  }

  /** A "YYYY-MM-DD[ HH:MM]" typed in the zone `off` -> UTC epoch seconds (NaN when it does not parse). */
  function parseTime(s, off) {
    var m = /^\s*(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2}))?\s*$/.exec(String(s || ""));
    if (!m) return NaN;
    var t = Date.UTC(+m[1], +m[2] - 1, +m[3], m[4] ? +m[4] : 0, m[5] ? +m[5] : 0) / 1000;
    return t - (off || 0);
  }

  // ------------------------------------------------------------------ indicators (null where not yet defined)
  function sma(a, n) {
    var o = new Array(a.length), s = 0;
    for (var i = 0; i < a.length; i++) {
      s += a[i]; if (i >= n) s -= a[i - n];
      o[i] = i >= n - 1 ? s / n : null;
    }
    return o;
  }
  /** EMA seeded with the SMA of the first n values (TradingView's ta.ema). */
  function ema(a, n) {
    var o = new Array(a.length), k = 2 / (n + 1), p = null, s = 0;
    for (var i = 0; i < a.length; i++) {
      if (i < n - 1) { s += a[i]; o[i] = null; continue; }
      if (i === n - 1) { s += a[i]; p = s / n; } else p = a[i] * k + p * (1 - k);
      o[i] = p;
    }
    return o;
  }
  /** Wilder's moving average (ta.rma), seeded with an SMA. */
  function rma(a, n) {
    var o = new Array(a.length), p = null, s = 0, c = 0;
    for (var i = 0; i < a.length; i++) {
      var v = a[i];
      if (v === null || v === undefined) { o[i] = p; continue; }
      if (c < n) { s += v; c++; o[i] = c === n ? (p = s / n) : null; continue; }
      p = (p * (n - 1) + v) / n; o[i] = p;
    }
    return o;
  }
  function wma(a, n) {
    var o = new Array(a.length), d = n * (n + 1) / 2;
    for (var i = 0; i < a.length; i++) {
      if (i < n - 1) { o[i] = null; continue; }
      var s = 0;
      for (var j = 0; j < n; j++) s += a[i - j] * (n - j);
      o[i] = s / d;
    }
    return o;
  }
  function stdev(a, n, mean) {
    var o = new Array(a.length);
    for (var i = 0; i < a.length; i++) {
      if (mean[i] === null) { o[i] = null; continue; }
      var s = 0;
      for (var j = i - n + 1; j <= i; j++) s += (a[j] - mean[i]) * (a[j] - mean[i]);
      o[i] = Math.sqrt(s / n);
    }
    return o;
  }
  function bb(a, n, mult) {
    var m = sma(a, n), sd = stdev(a, n, m), k = mult || 2, up = new Array(a.length), lo = new Array(a.length);
    for (var i = 0; i < a.length; i++) {
      up[i] = m[i] === null ? null : m[i] + k * sd[i];
      lo[i] = m[i] === null ? null : m[i] - k * sd[i];
    }
    return { mid: m, upper: up, lower: lo };
  }
  function rsi(a, n) {
    var up = new Array(a.length), dn = new Array(a.length);
    up[0] = dn[0] = null;
    for (var i = 1; i < a.length; i++) { var d = a[i] - a[i - 1]; up[i] = Math.max(d, 0); dn[i] = Math.max(-d, 0); }
    var ru = rma(up, n), rd = rma(dn, n), o = new Array(a.length);
    for (var k = 0; k < a.length; k++) {
      if (ru[k] === null || rd[k] === null) { o[k] = null; continue; }
      o[k] = rd[k] === 0 ? 100 : (ru[k] === 0 ? 0 : 100 - 100 / (1 + ru[k] / rd[k]));
    }
    return o;
  }
  function macd(a, fast, slow, sig) {
    var f = ema(a, fast || 12), s = ema(a, slow || 26), line = new Array(a.length), i;
    for (i = 0; i < a.length; i++) line[i] = f[i] === null || s[i] === null ? null : f[i] - s[i];
    var first = line.findIndex(function (v) { return v !== null; }), sg = new Array(a.length).fill(null);
    if (first >= 0) {
      var tail = ema(line.slice(first), sig || 9);
      for (i = 0; i < tail.length; i++) sg[first + i] = tail[i];
    }
    var hist = line.map(function (v, j) { return v === null || sg[j] === null ? null : v - sg[j]; });
    return { macd: line, signal: sg, hist: hist };
  }
  function trueRange(h, l, c) {
    var o = new Array(c.length);
    for (var i = 0; i < c.length; i++) {
      o[i] = i === 0 ? h[i] - l[i] : Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1]));
    }
    return o;
  }
  function atr(h, l, c, n) { return rma(trueRange(h, l, c), n); }
  function highest(a, n) {
    var o = new Array(a.length);
    for (var i = 0; i < a.length; i++) {
      if (i < n - 1) { o[i] = null; continue; }
      var m = -Infinity; for (var j = i - n + 1; j <= i; j++) if (a[j] > m) m = a[j];
      o[i] = m;
    }
    return o;
  }
  function lowest(a, n) {
    var o = new Array(a.length);
    for (var i = 0; i < a.length; i++) {
      if (i < n - 1) { o[i] = null; continue; }
      var m = Infinity; for (var j = i - n + 1; j <= i; j++) if (a[j] < m) m = a[j];
      o[i] = m;
    }
    return o;
  }
  function donchian(h, l, n) {
    var up = highest(h, n), lo = lowest(l, n);
    return { upper: up, lower: lo, mid: up.map(function (v, i) { return v === null ? null : (v + lo[i]) / 2; }) };
  }
  /** Stochastic %K (smoothed) and %D, as ta.stoch + ta.sma. */
  function stoch(h, l, c, n, smoothK, d) {
    var hh = highest(h, n), ll = lowest(l, n), raw = new Array(c.length);
    for (var i = 0; i < c.length; i++) {
      raw[i] = hh[i] === null ? null : (hh[i] === ll[i] ? 50 : 100 * (c[i] - ll[i]) / (hh[i] - ll[i]));
    }
    var k = smaN(raw, smoothK || 3), dd = smaN(k, d || 3);
    return { k: k, d: dd };
  }
  /** An SMA over a series that starts with nulls. */
  function smaN(a, n) {
    var first = a.findIndex(function (v) { return v !== null; }), o = new Array(a.length).fill(null);
    if (first < 0) return o;
    var t = sma(a.slice(first), n);
    for (var i = 0; i < t.length; i++) o[first + i] = t[i];
    return o;
  }

  /** The indicator catalogue: id -> {name, pane: "price" | "own", params, calc(bars, params) -> {series: [...]}}. */
  var INDICATORS = {
    SMA: { name: "SMA", pane: "price", params: { length: 50 },
      calc: function (b, p) { return [{ key: "SMA", values: sma(b.c, p.length) }]; } },
    EMA: { name: "EMA", pane: "price", params: { length: 50 },
      calc: function (b, p) { return [{ key: "EMA", values: ema(b.c, p.length) }]; } },
    WMA: { name: "WMA", pane: "price", params: { length: 20 },
      calc: function (b, p) { return [{ key: "WMA", values: wma(b.c, p.length) }]; } },
    BB: { name: "Bollinger", pane: "price", params: { length: 20, mult: 2 },
      calc: function (b, p) { var r = bb(b.c, p.length, p.mult);
        return [{ key: "Upper", values: r.upper }, { key: "Basis", values: r.mid, dash: true }, { key: "Lower", values: r.lower }]; } },
    DONCHIAN: { name: "Donchian", pane: "price", params: { length: 20 },
      calc: function (b, p) { var r = donchian(b.h, b.l, p.length);
        return [{ key: "Upper", values: r.upper }, { key: "Mid", values: r.mid, dash: true }, { key: "Lower", values: r.lower }]; } },
    RSI: { name: "RSI", pane: "own", params: { length: 14 }, levels: [30, 50, 70], digits: 2,
      calc: function (b, p) { return [{ key: "RSI", values: rsi(b.c, p.length) }]; } },
    MACD: { name: "MACD", pane: "own", params: { fast: 12, slow: 26, signal: 9 },
      calc: function (b, p) { var r = macd(b.c, p.fast, p.slow, p.signal);
        return [{ key: "Hist", values: r.hist, histogram: true }, { key: "MACD", values: r.macd }, { key: "Signal", values: r.signal }]; } },
    ATR: { name: "ATR", pane: "own", params: { length: 14 },
      calc: function (b, p) { return [{ key: "ATR", values: atr(b.h, b.l, b.c, p.length) }]; } },
    STOCH: { name: "Stochastic", pane: "own", params: { length: 14, smoothK: 3, d: 3 }, levels: [20, 80], digits: 2,
      calc: function (b, p) { var r = stoch(b.h, b.l, b.c, p.length, p.smoothK, p.d);
        return [{ key: "%K", values: r.k }, { key: "%D", values: r.d }]; } },
    VOL: { name: "Volume (ticks)", pane: "own", params: {}, digits: 0,
      calc: function (b) { return [{ key: "Volume", values: b.v.slice(), histogram: true, updown: true }]; } }
  };

  /** Heikin Ashi bars from OHLC arrays (each bar reads only the bars before it). */
  function heikinAshi(o, h, l, c) {
    var n = c.length, ho = new Array(n), hc = new Array(n), hh = new Array(n), hl = new Array(n);
    for (var i = 0; i < n; i++) {
      hc[i] = (o[i] + h[i] + l[i] + c[i]) / 4;
      ho[i] = i === 0 ? (o[i] + c[i]) / 2 : (ho[i - 1] + hc[i - 1]) / 2;
      hh[i] = Math.max(h[i], ho[i], hc[i]);
      hl[i] = Math.min(l[i], ho[i], hc[i]);
    }
    return { o: ho, h: hh, l: hl, c: hc };
  }

  // ------------------------------------------------------------------ replay
  /**
   * Folds revealed M1 bars into one timeframe's bars. `bins[i]` = the UTC open of the bar M1 bar i belongs to (from
   * the server's /api/bins: cut on the FTMO server clock, as priceData cuts every bar). push(i) reveals M1 bar i and
   * returns {closed: the bar it completed or null, forming: the bar it belongs to so far}.
   */
  function Folder(m1, bins) {
    this.m1 = m1; this.bins = bins; this.cur = null;
  }
  Folder.prototype.push = function (i) {
    var m = this.m1, b = this.bins[i], closed = null;
    if (this.cur && this.cur.time !== b) { closed = this.cur; this.cur = null; }
    if (!this.cur) this.cur = { time: b, open: m.o[i], high: m.h[i], low: m.l[i], close: m.c[i], volume: m.v ? m.v[i] : 0 };
    else {
      var c = this.cur;
      if (m.h[i] > c.high) c.high = m.h[i];
      if (m.l[i] < c.low) c.low = m.l[i];
      c.close = m.c[i];
      c.volume += m.v ? m.v[i] : 0;
    }
    return { closed: closed, forming: { time: this.cur.time, open: this.cur.open, high: this.cur.high,
      low: this.cur.low, close: this.cur.close, volume: this.cur.volume } };
  };

  /** The index of the last element of the sorted array `a` that is <= t (-1 when none). */
  function lastAtOrBefore(a, t) {
    var lo = 0, hi = a.length - 1, r = -1;
    while (lo <= hi) { var mid = (lo + hi) >> 1; if (a[mid] <= t) { r = mid; lo = mid + 1; } else hi = mid - 1; }
    return r;
  }

  var api = { TZ: TZ, TZ_LABEL: TZ_LABEL, fmtTime: fmtTime, parseTime: parseTime, sma: sma, ema: ema, rma: rma,
    wma: wma, bb: bb, rsi: rsi, macd: macd, atr: atr, trueRange: trueRange, highest: highest, lowest: lowest,
    donchian: donchian, stoch: stoch, heikinAshi: heikinAshi, INDICATORS: INDICATORS, Folder: Folder,
    lastAtOrBefore: lastAtOrBefore };
  root.CLCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : this);
