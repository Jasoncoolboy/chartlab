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
  // Rolling sums are recomputed exactly every RESYNC bars (and at the first full window), so float rounding cannot
  // drift over 100,000 bars; the recompute points depend on the bar's index only, so bar i still reads bars 0..i.
  var RESYNC = 256;
  /** Weighted moving average, O(n): numerator(i) = numerator(i-1) + n * a[i] - sum(a[i-n .. i-1]). */
  function wma(a, n) {
    var o = new Array(a.length), d = n * (n + 1) / 2, num = 0, sum = 0, j;
    for (var i = 0; i < a.length; i++) {
      if (i < n - 1) { o[i] = null; continue; }
      if (i === n - 1 || (i - n + 1) % RESYNC === 0) {
        num = 0; sum = 0;
        for (j = 0; j < n; j++) { num += a[i - j] * (n - j); sum += a[i - j]; }
      } else { num += n * a[i] - sum; sum += a[i] - a[i - n]; }
      o[i] = num / d;
    }
    return o;
  }
  /** Population standard deviation over n bars around `mean` (the SMA), O(n): sums of (x - ref) and (x - ref)^2 with
   *  ref = a value of the window (no cancellation at price levels), sum((x - m)^2) = s2 - 2 (m - ref) s1 + n (m - ref)^2. */
  function stdev(a, n, mean) {
    var o = new Array(a.length), s1 = 0, s2 = 0, ref = 0, j, x;
    for (var i = 0; i < a.length; i++) {
      if (mean[i] === null) { o[i] = null; continue; }
      if (i === n - 1 || (i - n + 1) % RESYNC === 0 || o[i - 1] === null) {
        ref = a[i]; s1 = 0; s2 = 0;
        for (j = i - n + 1; j <= i; j++) { x = a[j] - ref; s1 += x; s2 += x * x; }
      } else {
        x = a[i] - ref; s1 += x; s2 += x * x;
        x = a[i - n] - ref; s1 -= x; s2 -= x * x;
      }
      var dm = mean[i] - ref, v = (s2 - 2 * dm * s1 + n * dm * dm) / n;
      o[i] = Math.sqrt(v > 0 ? v : 0);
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
  /** RSI with Wilder's averages (ta.rsi), one pass: the same sums in the same order as rma() over the gains and
   *  losses (seeded with their SMA over bars 1..n), so the values are bit for bit those of the two-array version. */
  function rsi(a, n) {
    var len = a.length, o = new Array(len), su = 0, sd = 0, pu = 0, pd = 0;
    if (len) o[0] = null;
    for (var i = 1; i < len; i++) {
      var d = a[i] - a[i - 1], u = Math.max(d, 0), w = Math.max(-d, 0);
      if (i < n) { su += u; sd += w; o[i] = null; continue; }
      if (i === n) { su += u; sd += w; pu = su / n; pd = sd / n; }
      else { pu = (pu * (n - 1) + u) / n; pd = (pd * (n - 1) + w) / n; }
      o[i] = pd === 0 ? 100 : (pu === 0 ? 0 : 100 - 100 / (1 + pu / pd));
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
  /** The highest (sign 1) or lowest (sign -1) of the last n values, O(n) with a monotonic queue of indices. Exact. */
  function extreme(a, n, sign) {
    var o = new Array(a.length), q = new Int32Array(a.length), head = 0, tail = 0;
    for (var i = 0; i < a.length; i++) {
      while (tail > head && sign * a[q[tail - 1]] <= sign * a[i]) tail--;
      q[tail++] = i;
      if (q[head] <= i - n) head++;
      o[i] = i < n - 1 ? null : a[q[head]];
    }
    return o;
  }
  function highest(a, n) { return extreme(a, n, 1); }
  function lowest(a, n) { return extreme(a, n, -1); }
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
   * returns {closed: the bar it completed or null, forming: the bar it belongs to so far}. `head` (optional, /api/bins
   * `heads[tf]`): the part of the first bin before m1[0] ({t, o, h, l, v}); a bar longer than the M1 buffer (MN3, Y1)
   * starts from it, so its open, high and low are the whole bar's.
   */
  function Folder(m1, bins, head) {
    this.m1 = m1; this.bins = bins; this.cur = null; this.head = head || null;
  }
  Folder.prototype.push = function (i) {
    var m = this.m1, b = this.bins[i], closed = null;
    if (this.cur && this.cur.time !== b) { closed = this.cur; this.cur = null; }
    if (!this.cur) {                                   // a new bar: from the head when it is this bin's, else this M1
      var hd = this.head; this.head = null;
      this.cur = hd && hd.t === b ? { time: b, open: hd.o, high: hd.h, low: hd.l, close: m.c[i], volume: hd.v }
        : { time: b, open: m.o[i], high: m.h[i], low: m.l[i], close: m.c[i], volume: 0 };
    }
    var c = this.cur;
    if (m.h[i] > c.high) c.high = m.h[i];
    if (m.l[i] < c.low) c.low = m.l[i];
    c.close = m.c[i];
    c.volume += m.v ? m.v[i] : 0;
    return { closed: closed, forming: { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume } };
  };

  /** The index of the last element of the sorted array `a` that is <= t (-1 when none). */
  function lastAtOrBefore(a, t) {
    var lo = 0, hi = a.length - 1, r = -1;
    while (lo <= hi) { var mid = (lo + hi) >> 1; if (a[mid] <= t) { r = mid; lo = mid + 1; } else hi = mid - 1; }
    return r;
  }
  /** A binary bars answer (``&fmt=bin``, ``feeds.pack_binary``) -> the same object the JSON answer gives: a uint32
   *  little-endian header length, the JSON header, then float64 little-endian arrays named in ``header.arrays``
   *  ("t", ..., "bins.H1"). Plain arrays come back (the page pushes to and concatenates them). */
  function decodeBin(buf) {
    var dv = new DataView(buf), hl = dv.getUint32(0, true), bytes = new Uint8Array(buf, 4, hl), txt = "";
    if (typeof TextDecoder !== "undefined") txt = new TextDecoder("utf-8").decode(bytes);
    else for (var q = 0; q < bytes.length; q++) txt += String.fromCharCode(bytes[q]);
    var head = JSON.parse(txt), off = 4 + hl, list = head.arrays || [];
    delete head.arrays;
    for (var k = 0; k < list.length; k++) {
      var name = list[k][0], n = list[k][1];
      if (off + 8 * n > buf.byteLength) throw new Error("binary bars: " + name + " runs past the end");
      var f = new Float64Array(buf, off, n), arr = new Array(n);
      for (var i = 0; i < n; i++) arr[i] = f[i];
      off += 8 * n;
      var dot = name.indexOf(".");
      if (dot < 0) head[name] = arr;
      else { var g = name.slice(0, dot); (head[g] = head[g] || {})[name.slice(dot + 1)] = arr; }
    }
    if (off !== buf.byteLength) throw new Error("binary bars: " + (buf.byteLength - off) + " bytes left over");
    return head;
  }
  /** The magnet (round 5, B2): the bar of `b` ({t, o, h, l, c}, sorted by open time t) that CONTAINS time t (it opened
   *  at or before t and lasts `step` seconds), and of its open / high / low / close the one nearest the pointer's pixel y
   *  (`yOf(price)` -> pixel y, null when off screen). `reach` = the most pixels it may pull (weak magnet); null = no
   *  limit (strong). Returns {i, price, dist} or null (no bar there, or nothing within reach). A binary search: about
   *  17 steps for 100,000 bars (the drawing plugin scanned every bar on each mouse move). */
  function snapBar(b, t, y, yOf, step, reach) {
    var i = lastAtOrBefore(b.t, t);
    if (i < 0 || !(t < b.t[i] + step)) return null;
    var vals = [b.h[i], b.l[i], b.c[i], b.o[i]], best = null, bd = Infinity;
    for (var k = 0; k < vals.length; k++) {
      var py = yOf(vals[k]);
      if (py === null || py === undefined || !isFinite(py)) continue;
      var d = Math.abs(py - y);
      if (d < bd) { bd = d; best = vals[k]; }
    }
    if (best === null || (reach !== null && reach !== undefined && bd > reach)) return null;
    return { i: i, price: best, dist: bd };
  }
  /** The index of the first element of the sorted array `a` that is >= t (a.length when none). */
  function lowerBound(a, t) {
    var lo = 0, hi = a.length;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (a[mid] < t) lo = mid + 1; else hi = mid; }
    return lo;
  }

  // ------------------------------------------------------------------ market clocks (IANA zones through Intl: DST-correct)
  var zoneFmt = {};
  /** Seconds east of UTC of the IANA zone `tz` at UTC epoch `t` (seconds). */
  function zoneOffset(tz, t) {
    if (!tz || tz === "UTC") return 0;
    var f = zoneFmt[tz];
    if (!f) f = zoneFmt[tz] = new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", year: "numeric",
      month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" });
    var s = Math.floor(t), v = {};
    f.formatToParts(new Date(s * 1000)).forEach(function (p) { if (p.type !== "literal") v[p.type] = +p.value; });
    return Date.UTC(v.year, v.month - 1, v.day, v.hour % 24, v.minute, v.second) / 1000 - s;
  }
  /** A wall-clock time in zone `tz` -> UTC epoch seconds. */
  function wallToUtc(tz, y, mo, d, hh, mm) {
    var w = Date.UTC(y, mo - 1, d, hh, mm) / 1000, t = w - zoneOffset(tz, w);
    return w - zoneOffset(tz, t);
  }
  /** The FTMO server clock's offset (seconds) at UTC `t`: New York + 7 h, i.e. UTC+2, and UTC+3 during US DST (the rule
   *  chartlab.sources.ftmo_server_to_utc applies; tests/workstation_core.test.js checks the two agree). */
  function serverOffset(t) { return zoneOffset("America/New_York", t) + 7 * 3600; }
  /** The UTC time a period that opens at UTC `t` ends: the next server midnight (D1), seven server days later (W1; MT5's
   *  week opens Sunday 00:00 server) or the first of the next server month (MN). */
  function periodEnd(kind, t) {
    var off = serverOffset(t), s = t + off, e;
    if (kind === "D1") e = s + 86400;
    else if (kind === "W1") e = s + 7 * 86400;
    else { var d = new Date(s * 1000); e = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) / 1000; }
    return e - serverOffset(e - off);
  }

  // ------------------------------------------------------------------ timeframes (round 5; mirrors timeframes.py)
  var TF_UNITS = ["M", "H", "D", "W", "MN", "Y"];
  var TF_LIMIT = { M: 1439, H: 23, D: 365, W: 104, MN: 120, Y: 10 };
  var TF_NAME = { M: "minute", H: "hour", D: "day", W: "week", MN: "month", Y: "year" };
  var TF_NATIVE = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN"];
  // H4 on another broker's day (2026-12-13; mirrors timeframes.VARIANTS, whose bins are priceData's price_data/clocks.py):
  // "H4@UTC" etc. Plain H4 is FTMO's own (17:00 New York). `start`: the day's start, seconds after the zone's midnight.
  var TF_VARIANT_BASE = "H4";
  var TF_VARIANTS = {
    UTC: { tz: "UTC", start: 0, menu: "UTC / MYT grid", name: "UTC day (bars open 00:00, 04:00 ... MYT): Dukascopy, Binance, Exness" },
    EU: { tz: "Europe/Athens", start: 0, menu: "XM (EU DST)", name: "EU day: 00:00 GMT+2 / +3 on the EU DST dates (XM)" },
    CME: { tz: "America/Chicago", start: 17 * 3600, menu: "CME (17:00 Chicago)", name: "CME day: 17:00 Chicago" }
  };
  /** "H4@UTC" -> ["H4", "UTC"]; a name without "@" -> [name, null]. No check (tfCanonical checks). */
  function tfVariant(tf) {
    var s = String(tf || "").trim().toUpperCase(), i = s.indexOf("@");
    return i < 0 ? [s, null] : [s.slice(0, i), s.slice(i + 1)];
  }
  /** "MN3" -> ["MN", 3] (MT5-style names; MN alone is one month), or null. An H4 variant splits as H4. */
  function tfSplit(tf) {
    var s = tfVariant(tf)[0];
    if (s === "MN") return ["MN", 1];
    var m = /^(MN|M|H|D|W|Y)(\d{1,4})$/.exec(s);
    return m ? [m[1], +m[2]] : null;
  }
  /** The one name of a timeframe (M60 -> H1, H24 -> D1, MN12 -> Y1, MN1 -> MN), or null when it is not one. */
  function tfCanonical(tf) {
    var v = tfVariant(tf);
    if (v[1] !== null) {                       // H4@UTC, H4@EU, H4@CME; H4@FTMO and H4@ are plain H4; nothing else
      var b = tfCanonical(v[0]);
      if (!b) return null;
      if (v[1] === "" || v[1] === "FTMO") return b;
      return b === TF_VARIANT_BASE && TF_VARIANTS[v[1]] ? b + "@" + v[1] : null;
    }
    var p = tfSplit(tf); if (!p) return null;
    var u = p[0], n = p[1];
    if (n < 1) return null;
    if (u === "M" && n % 60 === 0) { u = "H"; n = n / 60; }
    if (u === "H" && n === 24) { u = "D"; n = 1; }
    if (u === "MN" && n % 12 === 0) { u = "Y"; n = n / 12; }
    if (n > TF_LIMIT[u]) return null;
    return u === "MN" && n === 1 ? "MN" : u + n;
  }
  var TF_WORDS = [["MN", /^(mn|mo|mos|mon|mons|month|months)$/], ["Y", /^(y|yr|yrs|year|years)$/], ["W", /^(w|wk|wks|week|weeks)$/],
    ["D", /^(d|day|days)$/], ["H", /^(h|hr|hrs|hour|hours)$/], ["M", /^(m|min|mins|minute|minutes)$/]];
  /** Every timeframe a typed text can mean, most likely first: "90" -> M90, D90, ...; "4h" -> H4; "3 months" -> MN3. */
  function tfParse(text) {
    var s = String(text || "").trim().toLowerCase().replace(/\s+/g, ""), out = [];
    function add(u, n) { var c = tfCanonical(u + n); if (c && out.indexOf(c) < 0) out.push(c); }
    if (!s) return out;
    var m = /^(mn|m|h|d|w|y)(\d{1,4})$/.exec(s);
    if (m) { add(m[1].toUpperCase(), +m[2]); return out; }
    if (s === "mn") return ["MN"];
    m = /^(\d{1,4})([a-z]*)$/.exec(s);
    if (!m) return out;
    var n = +m[1], w = m[2];
    if (w) { TF_WORDS.forEach(function (x) { if (x[1].test(w)) add(x[0], n); }); return out; }
    TF_UNITS.forEach(function (u) { add(u, n); });
    return out;
  }
  function tfLabel(tf) {
    var c = tfCanonical(tf); if (!c) return String(tf);
    var p = tfSplit(c), v = tfVariant(c)[1];
    return p[1] + " " + TF_NAME[p[0]] + (p[1] !== 1 ? "s" : "") + (v ? " on the " + TF_VARIANTS[v].name : "");
  }
  /** Nominal seconds (a month 30 days, a year 365): paging and the time axis only. */
  function tfSeconds(tf) {
    var p = tfSplit(tfCanonical(tf) || tf); if (!p) return 3600;
    return p[1] * { M: 60, H: 3600, D: 86400, W: 604800, MN: 2592000, Y: 31536000 }[p[0]];
  }
  /** The UTC time the bar opening at UTC `t` ends (the bar countdown), on the server clock as feeds / timeframes.py cut
   *  it: minutes / hours at the next step or server midnight; D1 the next server midnight; W<n> n weeks; MN<n> n months;
   *  Y<n> n years. null for D<n> with n > 1 (trading days: the page does not count holidays). */
  function barEnd(t, tf) {
    var c = tfCanonical(tf), p = c && tfSplit(c); if (!p) return null;
    var v = tfVariant(c)[1];
    if (v) return clockBarEnd(t, TF_VARIANTS[v], p[1] * 3600);
    var u = p[0], n = p[1], off = serverOffset(t), s = t + off, e;
    if (u === "M" || u === "H") { var day = Math.floor(s / 86400) * 86400; e = Math.min(s + n * (u === "M" ? 60 : 3600), day + 86400); }
    else if (u === "D") { if (n !== 1) return null; e = Math.floor(s / 86400) * 86400 + 86400; }
    else if (u === "W") e = s + n * 7 * 86400;
    else { var d = new Date(s * 1000), months = u === "MN" ? n : 12 * n; e = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + months, 1) / 1000; }
    return e - serverOffset(e - off);
  }
  /** UTC of the wall-clock time `w` (seconds, read as if UTC) in zone `tz`. An hour the autumn switch repeats reads as
   *  its first (summer) pass and a skipped spring hour as an hour later, as priceData's clocks._wall_to_utc. */
  function wallSecToUtc(tz, w) {
    var a = zoneOffset(tz, w - 43200), b = zoneOffset(tz, w + 43200), best = null;
    [a, b].forEach(function (o) { var u = w - o; if (zoneOffset(tz, u) === o && (best === null || u < best)) best = u; });
    return best !== null ? best : w + 3600 - Math.max(a, b);
  }
  /** The UTC end of the `step`-second bar opening at UTC `t` on clock `ck` ({tz, start}): the bins are cut on the
   *  clock's own wall time from its day start (priceData clocks.bin_ends). */
  function clockBarEnd(t, ck, step) {
    var w = t + zoneOffset(ck.tz, t) - ck.start;
    return wallSecToUtc(ck.tz, Math.floor(w / step) * step + step + ck.start);
  }
  /** "1:02:03" / "4:59" / "2d 03:00" for a countdown of `sec` seconds. */
  function fmtCountdown(sec) {
    sec = Math.max(0, Math.floor(sec));
    var d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60), x = sec % 60;
    function p2(v) { return v < 10 ? "0" + v : "" + v; }
    if (d) return d + "d " + p2(h) + ":" + p2(m);
    return (h ? h + ":" + p2(m) : m) + ":" + p2(x);
  }
  /** The date-range bar (TradingView's 1D 5D 1M ...): the span in seconds back from the last bar ("ytd": since the
   *  1st of January; "all": everything) and the timeframe that shows it in a few hundred bars. */
  var RANGES = [["1D", 86400, "M1"], ["5D", 5 * 86400, "M5"], ["1M", 31 * 86400, "M30"], ["3M", 92 * 86400, "H1"],
    ["6M", 183 * 86400, "H4"], ["YTD", "ytd", "D1"], ["1Y", 366 * 86400, "D1"], ["5Y", 5 * 366 * 86400, "W1"], ["All", "all", "W1"]];
  function rangeFor(key, lastT) {
    for (var i = 0; i < RANGES.length; i++) if (RANGES[i][0] === key) {
      var r = RANGES[i], from;
      if (r[1] === "all") from = null;
      else if (r[1] === "ytd") from = Date.UTC(new Date(lastT * 1000).getUTCFullYear(), 0, 1) / 1000;
      else from = lastT - r[1];
      return { from: from, to: lastT, tf: r[2] };
    }
    return null;
  }
  /** Symbols matching a typed text, best first: exact, then prefix, then anywhere in the name or description; with
   *  no text, `recent` first. Each item: {symbol, desc?, group?}. */
  function symbolSearch(list, q, recent, max) {
    q = String(q || "").trim().toUpperCase(); recent = recent || [];
    var scored = [];
    list.forEach(function (s, i) {
      var name = s.symbol.toUpperCase(), desc = (String(s.desc || "") + " " + String(s.group || "")).toUpperCase(), r = recent.indexOf(s.symbol), score;
      if (!q) score = r >= 0 ? r : 1000 + i;
      else if (name === q) score = 0;
      else if (name.indexOf(q) === 0) score = 100 + name.length;
      else if (name.indexOf(q) > 0) score = 300 + name.indexOf(q);
      else if (desc.indexOf(q) >= 0) score = 600 + desc.indexOf(q);
      else return;
      if (q && r >= 0) score -= 50;
      scored.push([score, i, s]);
    });
    scored.sort(function (a, b) { return a[0] - b[0] || a[1] - b[1]; });
    return scored.slice(0, max || 50).map(function (x) { return x[2]; });
  }

  // ------------------------------------------------------------------ trading sessions
  /** Market sessions in local market time (so they follow each market's own DST). Editable in the page's settings. */
  var SESSIONS = [
    { id: "sydney", name: "Sydney", tz: "Australia/Sydney", start: "07:00", end: "16:00", color: "#26a69a", on: false },
    { id: "tokyo", name: "Tokyo", tz: "Asia/Tokyo", start: "09:00", end: "18:00", color: "#ab47bc", on: true },
    { id: "london", name: "London", tz: "Europe/London", start: "08:00", end: "17:00", color: "#2962ff", on: true },
    { id: "newyork", name: "New York", tz: "America/New_York", start: "08:00", end: "17:00", color: "#f7a21b", on: true }
  ];
  function hhmm(s) { var m = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(s || ""); return m && +m[1] < 24 && +m[2] < 60 ? [+m[1], +m[2]] : null; }
  /** Every window [start, end) (UTC seconds) of session `def` that overlaps [from, to). */
  function sessionWindows(def, from, to) {
    var a = hhmm(def.start), b = hhmm(def.end), out = [];
    if (!a || !b) return out;
    var over = b[0] * 60 + b[1] <= a[0] * 60 + a[1];           // ends the next day (e.g. 22:00 - 06:00)
    for (var day = Math.floor(from / 86400) - 2; day * 86400 < to + 86400; day++) {
      var d0 = new Date(day * 86400000), d1 = over ? new Date((day + 1) * 86400000) : d0;
      var s = wallToUtc(def.tz, d0.getUTCFullYear(), d0.getUTCMonth() + 1, d0.getUTCDate(), a[0], a[1]);
      var e = wallToUtc(def.tz, d1.getUTCFullYear(), d1.getUTCMonth() + 1, d1.getUTCDate(), b[0], b[1]);
      if (e > from && s < to && e > s) out.push({ start: s, end: e });
    }
    return out;
  }
  /** Session boxes: the high / low of the bars of `B` that OPEN inside each session window. A window that starts before
   *  the first bar is left out (its range would be partial). Causal: a box reads only the bars handed in (in replay, the
   *  revealed ones); `done` = its last bar closes at or after the window's end. */
  function sessionBoxes(B, defs, step) {
    var n = B.t.length, out = [];
    if (!n) return out;
    step = step || 60;
    (defs || []).forEach(function (def) {
      if (def.on === false) return;
      sessionWindows(def, B.t[0], B.t[n - 1] + step).forEach(function (w) {
        if (w.start < B.t[0]) return;
        var i = lowerBound(B.t, w.start), j = lowerBound(B.t, w.end);
        if (j <= i) return;
        var hi = -Infinity, lo = Infinity;
        for (var k = i; k < j; k++) { if (B.h[k] > hi) hi = B.h[k]; if (B.l[k] < lo) lo = B.l[k]; }
        out.push({ id: def.id, name: def.name, color: def.color, start: w.start, end: w.end, high: hi, low: lo,
          open: B.o[i], close: B.c[j - 1], done: B.t[j - 1] + step >= w.end });
      });
    });
    return out;
  }

  // ------------------------------------------------------------------ previous day / week / month high and low
  /**
   * Segments of the previous period's high / low from that period's bars P ({t, h, l}: D1, W1 or MN, UTC opens,
   * ascending). Period k is complete at periodEnd(kind, P.t[k]); its levels run from the next period's open (or that
   * end) until the period after it opens (to = null: still running at `now`). Only periods complete by `now` are read,
   * so the forming period's prices never are (in replay `now` is the cursor).
   */
  function periodLevels(P, kind, now) {
    var out = [], n = P.t.length;
    for (var k = 0; k < n; k++) {
      var end = periodEnd(kind, P.t[k]);
      if (end > now) break;
      var from = k + 1 < n && P.t[k + 1] <= now ? P.t[k + 1] : end, to = null;
      if (k + 2 < n && P.t[k + 2] <= now) to = P.t[k + 2];
      else if (k + 1 < n && periodEnd(kind, P.t[k + 1]) <= now) to = periodEnd(kind, P.t[k + 1]);
      out.push({ kind: kind, from: Math.max(from, end), to: to, high: P.h[k], low: P.l[k], src: P.t[k] });
    }
    return out;
  }

  // ------------------------------------------------------------------ practice trades (replay)
  /**
   * Practice orders walked forward on revealed M1 BID bars with priceData's costs.
   * cost = {pip, spread (pips), slip (pips per MARKET fill), comm: [a, b] (round-trip commission pips = a + b x price)}.
   *
   * Prices: the bars are BID. A long fills at the ask (bid + spread) and exits at the bid; a short fills at the bid and
   * its stop and target trigger on the ask: the spread is paid once a round trip, inside the prices. Commission (both
   * deals) and slippage (each market fill: a market or stop entry, a stop-loss, a market close) come off the result.
   * Fills: an order placed at cursor T acts from the M1 bar opening at T (the first one not revealed yet); a market
   * order fills at that bar's open. A gap through a level fills at the open. Stop and target inside one bar: the stop
   * (the conservative reading). A pending order filled inside a bar is checked against its stop in that bar, not its
   * target. R = the distance from the fill to the stop at the fill (moving the stop later does not change it).
   */
  function Practice(cost) { this.cost = cost; this.orders = []; this.seq = 0; }
  /** o: {symbol, side: 1 | -1, type: market | limit | stop, price (pending), sl | slPips, [tp | tpPips], at: the
   *  cursor}. Pips are counted from the order price, or for a market order from its fill (set when it fills). */
  Practice.prototype.place = function (o) {
    var side = o.side > 0 ? 1 : -1, type = o.type || "market", pip = this.cost.pip, num = function (v) { return v != null && v !== "" && isFinite(v); };
    if (["market", "limit", "stop"].indexOf(type) < 0) throw new Error("order type " + type);
    if (type !== "market" && !(num(o.price) && o.price > 0)) throw new Error("a " + type + " order needs a price");
    var hasSl = num(o.sl) && o.sl > 0, hasSlP = num(o.slPips) && o.slPips > 0;
    if (!hasSl && !hasSlP) throw new Error("a practice order needs a stop (its R)");
    var sl = hasSl ? +o.sl : null, tp = num(o.tp) && o.tp > 0 ? +o.tp : null;
    var slPips = hasSl ? null : +o.slPips, tpPips = tp === null && num(o.tpPips) && o.tpPips > 0 ? +o.tpPips : null;
    if (type !== "market") {                                    // the price is known: resolve pips now
      if (slPips !== null) { sl = +o.price - side * slPips * pip; slPips = null; }
      if (tpPips !== null) { tp = +o.price + side * tpPips * pip; tpPips = null; }
      if ((side > 0) === (sl >= o.price)) throw new Error("the stop is on the wrong side of the price");
    }
    var id = o.id != null ? o.id : this.seq + 1;
    this.seq = Math.max(this.seq, id);
    var od = { id: id, symbol: o.symbol, side: side, type: type, price: type === "market" ? null : +o.price,
      sl: sl, tp: tp, slPips: slPips, tpPips: tpPips, placed: o.at, status: "pending", mkt: 0, note: o.note || "" };
    this.orders.push(od);
    return od;
  };
  Practice.prototype.get = function (id) { for (var i = 0; i < this.orders.length; i++) if (this.orders[i].id === id) return this.orders[i]; return null; };
  /** Cancel a pending order, or close an open position at the open of the next bar walked. */
  Practice.prototype.close = function (id) {
    var od = this.get(id); if (!od) return null;
    if (od.status === "pending") od.status = "cancelled";
    else if (od.status === "open") od.status = "closing";
    return od;
  };
  Practice.prototype.modify = function (id, sl, tp) {
    var od = this.get(id); if (!od || (od.status !== "open" && od.status !== "pending")) return null;
    if (sl != null) od.sl = +sl;
    if (tp !== undefined) od.tp = tp == null || tp === "" ? null : +tp;
    return od;
  };
  Practice.prototype._finish = function (od, t, px, reason, market) {
    var c = this.cost;
    if (market) od.mkt++;
    od.status = "closed"; od.exit = { t: t, price: px, reason: reason };
    var gross = od.side * (px - od.fill.price) / c.pip;
    od.costPips = c.comm[0] + c.comm[1] * od.fill.price + od.mkt * c.slip;
    od.netPips = gross - od.costPips; od.riskPips = od.risk / c.pip; od.netR = od.netPips / od.riskPips;
    return { type: "exit", id: od.id, t: t, price: px, reason: reason, netR: od.netR };
  };
  /** Exits inside bar b. fromOpen: the position was open at the bar's open (gaps and the target count). */
  Practice.prototype._exits = function (od, b, fromOpen) {
    var sp = this.cost.spread * this.cost.pip;
    if (od.status === "closing") return this._finish(od, b.t, od.side > 0 ? b.o : b.o + sp, "close", true);
    if (od.side > 0) {
      if (b.l <= od.sl) return this._finish(od, b.t, fromOpen ? Math.min(od.sl, b.o) : od.sl, "stop", true);
      if (fromOpen && od.tp != null && b.h >= od.tp) return this._finish(od, b.t, Math.max(od.tp, b.o), "target", false);
    } else {
      if (b.h + sp >= od.sl) return this._finish(od, b.t, fromOpen ? Math.max(od.sl, b.o + sp) : od.sl, "stop", true);
      if (fromOpen && od.tp != null && b.l + sp <= od.tp) return this._finish(od, b.t, Math.min(od.tp, b.o + sp), "target", false);
    }
    return null;
  };
  /** Walk one revealed M1 bar {t, o, h, l, c} of `symbol`; returns the events (fills, exits, rejections). */
  Practice.prototype.bar = function (symbol, b) {
    var ev = [], sp = this.cost.spread * this.cost.pip, self = this;
    this.orders.forEach(function (od) {
      if (od.symbol !== symbol || b.t < od.placed) return;
      if (od.status === "pending") {
        var fill = null, market = false, atOpen = false, ask0 = b.o + sp;
        if (od.type === "market") { fill = od.side > 0 ? ask0 : b.o; market = true; atOpen = true; }
        else if (od.type === "limit") {
          if (od.side > 0 && b.l + sp <= od.price) { fill = Math.min(od.price, ask0); atOpen = fill === ask0; }
          else if (od.side < 0 && b.h >= od.price) { fill = Math.max(od.price, b.o); atOpen = fill === b.o; }
        } else {
          if (od.side > 0 && b.h + sp >= od.price) { fill = Math.max(od.price, ask0); market = true; atOpen = fill === ask0; }
          else if (od.side < 0 && b.l <= od.price) { fill = Math.min(od.price, b.o); market = true; atOpen = fill === b.o; }
        }
        if (fill === null) return;
        var pip = self.cost.pip;
        if (od.slPips != null) { od.sl = fill - od.side * od.slPips * pip; od.slPips = null; }
        if (od.tpPips != null) { od.tp = fill + od.side * od.tpPips * pip; od.tpPips = null; }
        if ((od.side > 0 && od.sl >= fill) || (od.side < 0 && od.sl <= fill) ||
            (od.tp != null && ((od.side > 0 && od.tp <= fill) || (od.side < 0 && od.tp >= fill)))) {
          od.status = "rejected"; od.reject = "stop or target on the wrong side of the fill " + fill;
          ev.push({ type: "reject", id: od.id, t: b.t, price: fill, reason: od.reject });
          return;
        }
        od.status = "open"; od.fill = { t: b.t, price: fill }; od.mkt = market ? 1 : 0; od.risk = Math.abs(fill - od.sl);
        od.sl0 = od.sl;
        ev.push({ type: "fill", id: od.id, t: b.t, price: fill });
        var x = self._exits(od, b, atOpen);
        if (x) ev.push(x);
        return;
      }
      if (od.status === "open" || od.status === "closing") {
        var e = self._exits(od, b, true);
        if (e) ev.push(e);
      }
    });
    return ev;
  };
  /** An open position marked at a BID close, as if closed at market there: {pips, r}. */
  Practice.prototype.mark = function (od, bid) {
    var c = this.cost, px = od.side > 0 ? bid : bid + c.spread * c.pip;
    var pips = od.side * (px - od.fill.price) / c.pip - (c.comm[0] + c.comm[1] * od.fill.price + (od.mkt + 1) * c.slip);
    return { pips: pips, r: pips / (od.risk / c.pip) };
  };
  /** Closed trades, in exit order: count, win rate, net R and pips, profit factor, max drawdown of the closed R. */
  Practice.prototype.stats = function () {
    var done = this.orders.filter(function (o) { return o.status === "closed"; })
      .sort(function (a, b) { return a.exit.t - b.exit.t || a.id - b.id; });
    var won = 0, lost = 0, wins = 0, net = 0, pips = 0, peak = 0, dd = 0;
    done.forEach(function (o) {
      if (o.netR > 0) { wins++; won += o.netR; } else lost -= o.netR;
      net += o.netR; pips += o.netPips; if (net > peak) peak = net; if (peak - net > dd) dd = peak - net;
    });
    return { n: done.length, wins: wins, winRate: done.length ? wins / done.length : null, netR: net, netPips: pips,
      pf: lost > 0 ? won / lost : (won > 0 ? Infinity : null), maxDD: dd, trades: done };
  };

  var api = { TZ: TZ, TZ_LABEL: TZ_LABEL, fmtTime: fmtTime, parseTime: parseTime, sma: sma, ema: ema, rma: rma,
    wma: wma, stdev: stdev, bb: bb, rsi: rsi, macd: macd, atr: atr, trueRange: trueRange, highest: highest, lowest: lowest,
    donchian: donchian, stoch: stoch, heikinAshi: heikinAshi, INDICATORS: INDICATORS, Folder: Folder,
    lastAtOrBefore: lastAtOrBefore, snapBar: snapBar, decodeBin: decodeBin, tfSplit: tfSplit, tfCanonical: tfCanonical,
    tfVariant: tfVariant, TF_VARIANTS: TF_VARIANTS, TF_VARIANT_BASE: TF_VARIANT_BASE, wallSecToUtc: wallSecToUtc,
    tfParse: tfParse, tfLabel: tfLabel, tfSeconds: tfSeconds, TF_NATIVE: TF_NATIVE, barEnd: barEnd, fmtCountdown: fmtCountdown,
    RANGES: RANGES, rangeFor: rangeFor, symbolSearch: symbolSearch, lowerBound: lowerBound, zoneOffset: zoneOffset, wallToUtc: wallToUtc,
    serverOffset: serverOffset, periodEnd: periodEnd, SESSIONS: SESSIONS, sessionWindows: sessionWindows,
    sessionBoxes: sessionBoxes, periodLevels: periodLevels, Practice: Practice };
  root.CLCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : this);
