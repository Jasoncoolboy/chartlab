/* ChartLab workstation: the push stream (round 6 Phase 2, v0.16.0; docs/ROUND6_PLAN.md §4).
 *
 * In live mode the page keeps ONE Server-Sent Events connection open (/api/stream, stream.py) instead of asking the
 * server every second. The server sends what changed the moment priceData's live layer has it: each live chart's new
 * bars and its forming bar (the /api/live answer), fired alerts, the watchlist's quotes, the alerts' distances (while
 * wanted) and the live status.
 * - A chart applies a bars message only when it holds the bar the message continues from (`after`) and can take it
 *   now; otherwise it is marked (`liveDirty`) and asks /api/live itself (app.js liveTick): a message is never applied
 *   over a gap. A hidden window keeps its stream and marks its charts; they catch up when it is shown.
 * - What the stream is asked for (the charts' symbol:timeframe, the quotes' symbols, the alert sequence known, the
 *   distances wanted) changes -> it is opened again from each chart's last complete bar: nothing lost, nothing doubled.
 * - Fallback: no message for 20 s (the server pings every 15 s) or 3 errors in a row -> today's polling, and the
 *   stream is tried again every 30 s. The modules poll exactly as before while `ok()` is false.
 * Every time here is UTC epoch seconds.
 */
(function () {
  "use strict";
  var SILENT_MS = 20000, ERRORS_MAX = 3, RETRY_MS = 30000, REOPEN_MS = 1000, LAGS = 300;

  function install(X) {
    var T = { es: null, key: null, ok: false, last: 0, errors: 0, off: false, retryAt: 0, id: null, opened: 0,
      retryMs: RETRY_MS, silentMs: SILENT_MS,
      stats: { opened: 0, messages: 0, bars: 0, applied: 0, deferred: 0, fallbacks: 0, kinds: {}, lags: [] } };
    var on = {};

    /** What the stream is asked for. Each chart's last complete bar goes in the URL but not in the key (it moves
     *  with every bar); two charts on one symbol and timeframe share one entry, from the older of their bars. */
    function want() {
      var charts = {}, quotes = X.quoteSymbols() || [], seq = X.alertSeq(), dist = X.wantDistance();
      X.cells().forEach(function (c) {
        if (!c.isLive() || !c.B.t.length) return;
        var k = c.cfg.symbol + ":" + c.cfg.tf, ld = c.lastDone();
        if (!(k in charts) || ld == null || (charts[k] != null && ld < charts[k])) charts[k] = ld;
      });
      var keys = Object.keys(charts).sort();
      return { charts: charts, keys: keys, quotes: quotes, seq: seq, distance: dist,
        key: keys.join(",") + "|" + quotes.join(",") + "|" + (seq == null ? "-" : "a") + "|" + (dist ? 1 : 0) };
    }
    function url(w) {
      var ch = w.keys.map(function (k) { return k + ":" + (w.charts[k] == null ? "" : w.charts[k]); });
      return "/api/stream?charts=" + encodeURIComponent(ch.join(",")) + (w.seq != null ? "&seq=" + w.seq : "") +
        (w.quotes.length ? "&quotes=" + encodeURIComponent(w.quotes.join(",")) : "") + (w.distance ? "&distance=1" : "");
    }
    function close() {
      if (T.es) { T.es.close(); T.es = null; }
      T.ok = false; T.key = null;
    }
    function open(w) {
      close();
      var es = T.es = new EventSource(url(w));
      T.key = w.key; T.opened = Date.now(); T.last = Date.now(); T.stats.opened++;
      function take(kind, fn) {
        es.addEventListener(kind, function (e) {
          if (es !== T.es) return;
          T.last = Date.now(); T.errors = 0; T.ok = true; T.stats.messages++;
          T.stats.kinds[kind] = (T.stats.kinds[kind] || 0) + 1;
          var j; try { j = JSON.parse(e.data); } catch (err) { return; }
          if (j.stamp) { T.stats.lags.push(Date.now() / 1000 - j.stamp); if (T.stats.lags.length > LAGS) T.stats.lags.shift(); }
          fn(j);
        });
      }
      take("hello", function (j) { T.id = j.id; if (on.hello) on.hello(j); });
      take("ping", function () { /* alive */ });
      take("status", function (j) { if (on.status) on.status(j.status); });
      take("bars", bars);
      take("events", function (j) { if (on.events) on.events(j); });
      take("quotes", function (j) { if (on.quotes) on.quotes(j); });
      take("distance", function (j) { if (on.distance) on.distance(j); });
      es.addEventListener("close", function () { if (es === T.es) fail(); });   // the server dropped this stream
      es.onerror = function () { if (es === T.es) fail(); };
    }
    function fail() {
      var was = T.ok;
      close();
      T.errors = was ? 1 : T.errors + 1;
      if (T.errors >= ERRORS_MAX) { T.off = true; T.retryAt = Date.now() + T.retryMs; T.stats.fallbacks++; }
      else T.retryAt = Date.now() + REOPEN_MS;
      markAll();                               // polling picks every chart up at once (nothing missed in between)
    }
    function markAll() { X.cells().forEach(function (c) { c.liveDirty = true; }); }
    /** A bars message: every chart showing that symbol and timeframe takes it, or asks /api/live itself. */
    function bars(j) {
      T.stats.bars++;
      X.cells().forEach(function (c) {
        if (c.cfg.symbol + ":" + c.cfg.tf !== j.id) return;
        var ld = c.lastDone();
        if ((X.hidden ? X.hidden() : document.hidden) || j.after == null || ld == null || ld < j.after || !c.liveTake(j, c.ver)) {
          c.liveDirty = true; T.stats.deferred++; return;
        }
        T.stats.applied++;
      });
    }
    /** Every second: open, re-open or drop the stream. */
    function check() {
      if (!X.live() || !window.EventSource) { if (T.es) close(); return; }
      var now = Date.now();
      if (T.es && now - T.last > T.silentMs) { fail(); return; }
      if (T.off) { if (now < T.retryAt) return; T.off = false; T.errors = 0; }
      if (!T.es && now < T.retryAt) return;
      var w = want();
      if (!T.es || w.key !== T.key) open(w);
    }
    var timer = setInterval(check, 1000);
    return {
      ok: function () { return T.ok; },
      check: check,
      on: function (kind, fn) { on[kind] = fn; },
      debug: function () {
        var l = T.stats.lags.slice().sort(function (a, b) { return a - b; });
        return { ok: T.ok, off: T.off, errors: T.errors, key: T.key, id: T.id, open: !!T.es,
          stats: JSON.parse(JSON.stringify(T.stats)), lagMedianMs: l.length ? Math.round(l[l.length >> 1] * 1000) : null };
      },
      /** Tests: cut the stream as a network error would, set the retry / silence times, stop it. */
      cut: function () { if (T.es) fail(); },
      times: function (retryMs, silentMs) { if (retryMs) T.retryMs = retryMs; if (silentMs) T.silentMs = silentMs; },
      stop: function () { clearInterval(timer); close(); }
    };
  }
  window.ChartLabStream = { install: install };
})();
