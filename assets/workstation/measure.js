/* ChartLab workstation: the measure tool (round 7, owner 2026-12-10: "a measure tool to quickly from point a to point b
 * or while form point a to wherever the cursor goes it calculates the price change, percentage and pips and points. do
 * a nice clean one").
 *
 * Shift+click a chart (or the ruler on the tool bar, then click) sets A. From then on the box runs from A to the cursor
 * and reads, live: the price change and its %, the pips and points, the bars and the time between. A second click
 * fixes B; a third click, Esc, or another chart / symbol / timeframe clears it. The magnet snaps A and B exactly as it
 * snaps the crosshair and the drawings (Ctrl flips it). Nothing is saved: a measure is a glance, not a drawing (the
 * "Date and price range" drawing is the one that stays).
 *
 * Every number is computed from the two prices on the chart (BID bars): change = B - A, % = change / A, pips = change /
 * the symbol's pip (priceData's), points = change / 10^-digits (the instrument's smallest step); bars = B's bar index
 * - A's, counted on the chart's own bars (a weekend is no bar); time = B's bar time - A's.
 */
(function () {
  "use strict";
  var UP = "#2962ff", DOWN = "#f23645";

  function install(X) {
    var MS = { armed: false, cell: null, a: null, b: null, frozen: false, key: null };

    function keyOf(c) { return c.cfg.symbol + " " + c.cfg.tf; }
    /** The index of UTC time t on the chart's bars (past the last bar: counted on in whole bars). */
    function idxOf(c, t) {
      var T = c.B.t, n = T.length, step = X.tfSec(c.cfg.tf);
      if (!n) return null;
      if (t > T[n - 1]) return n - 1 + Math.round((t - T[n - 1]) / step);
      if (t < T[0]) return Math.round((t - T[0]) / step);
      return X.C.lastAtOrBefore(T, t);
    }
    /** The chart point under p (lightweight-charts' mouse event): the bar's time (UTC), the price, snapped by the magnet. */
    function pointAt(c, p) {
      if (!p || !p.point) return null;
      var T = c.B.t, n = T.length; if (!n) return null;
      var ts = c.chart.timeScale(), lg = p.logical != null ? p.logical : ts.coordinateToLogical(p.point.x);
      if (lg == null || !isFinite(lg)) return null;
      var i = Math.round(lg), step = X.tfSec(c.cfg.tf);
      var t = i < 0 ? T[0] + i * step : i < n ? T[i] : T[n - 1] + (i - n + 1) * step;
      var price = c.series.coordinateToPrice(p.point.y); if (price == null || !isFinite(price)) return null;
      var m = c.magnetNow();                                     // the drawings' rule: Ctrl flips it
      if (m.enabled && i >= 0 && i < n) {
        var s = c.snapAt(t + X.off(), p.point.y, m.mode);
        if (s) { price = s.price; t = s.time - X.off(); }
      }
      return { t: t, p: +price };
    }
    function span(secs) {
      var s = Math.abs(secs), d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.round((s % 3600) / 60);
      if (m === 60) { h += 1; m = 0; }
      if (d >= 60) return d + "d";
      if (d) return d + "d" + (h ? " " + h + "h" : "");
      if (h) return h + "h" + (m ? " " + m + "m" : "");
      return m + "m";
    }
    /** The numbers between A and B on chart c. */
    function values(c, a, b) {
      var sym = c.cfg.symbol, info = X.SYMS[sym] || {}, dg = X.digitsOf(sym), d = b.p - a.p;
      var ia = idxOf(c, a.t), ib = idxOf(c, b.t);
      return { a: a.p, b: b.p, change: d, pct: a.p ? d / a.p * 100 : null, pips: info.pip ? d / info.pip : null,
        points: Math.round(d * Math.pow(10, dg)), digits: dg, bars: ia == null || ib == null ? null : ib - ia, secs: b.t - a.t };
    }
    function sign(v) { return v > 0 ? "+" : v < 0 ? "−" : ""; }
    /** |v| with dp decimals, thousands grouped in the whole part only (1,234.56). */
    function num(v, dp) {
      var s = Math.abs(v).toFixed(dp), k = s.indexOf("."), w = k < 0 ? s : s.slice(0, k);
      return w.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (k < 0 ? "" : s.slice(k));
    }
    function lines(c, v) {
      var s = sign(v.change);
      return [s + num(v.change, v.digits) + (v.pct == null ? "" : "  (" + s + num(v.pct, 2) + "%)"),
        (v.pips == null ? "" : s + num(v.pips, 1) + " pips  ·  ") + s + num(v.points, 0) + " points",
        (v.bars == null ? "" : Math.abs(v.bars) + (Math.abs(v.bars) === 1 ? " bar" : " bars") + ",  ") + (v.secs < 0 ? "−" : "") + span(v.secs)];
    }

    // ---------------------------------------------------------------- the clicks
    MS.arm = function (on) {
      MS.armed = !!on;
      if (MS.armed) { MS.clear(); X.disarmDrawing(); }
      X.paintRuler(MS.armed);
      document.body.classList.toggle("measuring", MS.armed);
    };
    MS.clear = function () {
      var c = MS.cell;
      MS.cell = null; MS.a = MS.b = null; MS.frozen = false; MS.key = null;
      if (c && c.overlay) c.overlay.redraw();
    };
    /** A click on chart c. True when the measure took it. */
    MS.onClick = function (c, p) {
      var shift = !!(p && p.sourceEvent && p.sourceEvent.shiftKey);
      if (c.dm && c.dm.tool()) return false;                       // a drawing tool is placing a point
      if (MS.a && MS.cell === c && !MS.frozen) {                   // B: fixed
        var pb = pointAt(c, p); if (pb) MS.b = pb;
        MS.frozen = true; c.overlay.redraw(); return true;
      }
      if (MS.a) {                                                  // a third click (or one on another chart) clears it
        var restart = shift && (MS.cell !== c || MS.frozen);
        MS.clear();
        if (!restart) { if (MS.armed) MS.arm(false); return true; }
      }
      if (!(MS.armed || shift)) return false;
      var pa = pointAt(c, p); if (!pa) return false;
      MS.cell = c; MS.a = pa; MS.b = { t: pa.t, p: pa.p }; MS.frozen = false; MS.key = keyOf(c);
      if (MS.armed) { MS.armed = false; X.paintRuler(false); document.body.classList.remove("measuring"); }
      c.overlay.redraw();
      return true;
    };
    /** Clicks come from the chart's own pointer events: lightweight-charts' click event drops a click that follows
     *  another within its double-click time, so a quick A then B lost B. A click = a left press and release within
     *  4 px, in the price pane (not on an axis, not in an indicator pane). Capture phase: a drawing tool armed is
     *  still armed when it is read (its own handler places the point after). */
    MS.attach = function (c) {
      var down = null;
      c.chEl.addEventListener("pointerdown", function (e) {
        down = e.button === 0 ? { x: e.clientX, y: e.clientY, shift: e.shiftKey } : null;
      }, true);
      c.chEl.addEventListener("pointerup", function (e) {
        var d = down; down = null;
        if (!d || e.button !== 0 || Math.abs(e.clientX - d.x) > 4 || Math.abs(e.clientY - d.y) > 4) return;
        var ch = c.chart, ts = ch.timeScale(), r = c.chEl.getBoundingClientRect(), xl = 0;
        try { if (ch.options().leftPriceScale.visible) xl = ch.priceScale("left").width(); } catch (x) { xl = 0; }
        var x = e.clientX - r.left - xl, y = e.clientY - r.top, ph = ch.panes()[0].getHeight();
        if (x < 0 || x > ts.width() || y < 0 || y > ph) return;
        MS.onClick(c, { point: { x: x, y: y }, logical: ts.coordinateToLogical(x), sourceEvent: { shiftKey: d.shift || e.shiftKey } });
      }, true);
    };
    /** The crosshair moved on chart c: B follows it until the second click. */
    MS.onMove = function (c, p) {
      if (!MS.a || MS.frozen || MS.cell !== c || !p || !p.point) return;
      var pb = pointAt(c, p); if (!pb) return;
      if (!MS.b || pb.t !== MS.b.t || pb.p !== MS.b.p) { MS.b = pb; c.overlay.redraw(); }
    };
    MS.onKey = function (e) {
      if (e.key !== "Escape" || !(MS.a || MS.armed)) return false;
      MS.clear(); if (MS.armed) MS.arm(false); return true;
    };
    /** Chart c now shows other bars (symbol / timeframe): a measure there is gone. */
    MS.onLoad = function (c) { if (MS.cell === c && MS.key !== keyOf(c)) MS.clear(); };

    // ---------------------------------------------------------------- the picture (the chart's overlay, normal layer)
    function xAt(c, t) {
      var i = idxOf(c, t); if (i == null) return null;
      return c.chart.timeScale().logicalToCoordinate(i);
    }
    function arrow(ctx, x0, y0, x1, y1) {
      var a = Math.atan2(y1 - y0, x1 - x0), L = Math.min(7, Math.hypot(x1 - x0, y1 - y0) / 2);
      ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      if (L < 3) return;
      ctx.beginPath();
      ctx.moveTo(x1, y1); ctx.lineTo(x1 - L * Math.cos(a - 0.5), y1 - L * Math.sin(a - 0.5));
      ctx.moveTo(x1, y1); ctx.lineTo(x1 - L * Math.cos(a + 0.5), y1 - L * Math.sin(a + 0.5));
      ctx.stroke();
    }
    function rrect(ctx, x, y, w, h, r) {
      ctx.beginPath(); ctx.moveTo(x + r, y); ctx.lineTo(x + w - r, y); ctx.quadraticCurveTo(x + w, y, x + w, y + r);
      ctx.lineTo(x + w, y + h - r); ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h); ctx.lineTo(x + r, y + h);
      ctx.quadraticCurveTo(x, y + h, x, y + h - r); ctx.lineTo(x, y + r); ctx.quadraticCurveTo(x, y, x + r, y); ctx.closePath();
    }
    MS.draw = function (c, ctx, W, H) {
      if (MS.cell !== c || !MS.a) return;
      if (MS.key !== keyOf(c)) { MS.cell = null; MS.a = MS.b = null; return; }
      var a = MS.a, b = MS.b || a, s = c.series;
      var x0 = xAt(c, a.t), x1 = xAt(c, b.t), y0 = s.priceToCoordinate(a.p), y1 = s.priceToCoordinate(b.p);
      if (x0 === null || x1 === null || y0 === null || y1 === null) return;
      var v = values(c, a, b), col = v.change < 0 ? DOWN : UP, txt = lines(c, v);
      ctx.save();
      ctx.setLineDash([]);
      ctx.fillStyle = X.hexA(col, 0.16);
      ctx.fillRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
      ctx.strokeStyle = col; ctx.lineWidth = 1;
      var xm = Math.round((x0 + x1) / 2) + 0.5, ym = Math.round((y0 + y1) / 2) + 0.5;
      if (Math.abs(y1 - y0) > 1) arrow(ctx, xm, y0, xm, y1);
      if (Math.abs(x1 - x0) > 1) arrow(ctx, x0, ym, x1, ym);
      ctx.beginPath(); ctx.arc(x0, y0, 3, 0, 2 * Math.PI); ctx.fillStyle = col; ctx.fill();
      if (MS.frozen) { ctx.beginPath(); ctx.arc(x1, y1, 3, 0, 2 * Math.PI); ctx.fill(); }
      // the label: under the box for a fall, over it for a rise, inside the chart
      ctx.font = "12px -apple-system,Segoe UI,Roboto,sans-serif";
      var lw = 0; txt.forEach(function (t) { lw = Math.max(lw, ctx.measureText(t).width); });
      var pw = Math.ceil(lw) + 20, ph = 3 * 17 + 10, lx = (x0 + x1) / 2 - pw / 2, ly = v.change < 0 ? Math.max(y0, y1) + 8 : Math.min(y0, y1) - ph - 8;
      if (ly < 4) ly = Math.max(y0, y1) + 8;
      if (ly + ph > H - 4) ly = Math.max(4, Math.min(y0, y1) - ph - 8);
      lx = Math.max(4, Math.min(W - pw - 4, lx));
      rrect(ctx, lx, ly, pw, ph, 5); ctx.fillStyle = X.hexA(col, 0.92); ctx.fill();
      ctx.fillStyle = "#ffffff"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      txt.forEach(function (t, k) { ctx.font = (k === 0 ? "600 " : "") + "12px -apple-system,Segoe UI,Roboto,sans-serif"; ctx.fillText(t, lx + pw / 2, ly + 5 + 17 * k + 8.5); });
      ctx.restore();
      MS.shown = { x0: x0, y0: y0, x1: x1, y1: y1, label: { x: lx, y: ly, w: pw, h: ph }, text: txt };
    };
    MS.debug = function () {
      var c = MS.cell;
      return { armed: MS.armed, active: !!MS.a, frozen: MS.frozen, cell: c ? c.index : null, a: MS.a, b: MS.b,
        values: c && MS.a ? values(c, MS.a, MS.b || MS.a) : null, text: c && MS.a ? lines(c, values(c, MS.a, MS.b || MS.a)) : null,
        shown: MS.a ? MS.shown || null : null };
    };
    MS.values = values; MS.lines = lines;
    return MS;
  }
  window.ChartLabMeasure = { install: install };
})();
