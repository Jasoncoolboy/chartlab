/* ChartLab workstation: alerts (round 5 Phase 6, v0.13.0, owner 2026-12-08; docs/ROUND5_PLAN.md §4.4).
 *
 * The server's engine (alerts.py) judges every alert on priceData's bars (the live layer's in live mode); this module
 * makes, edits and shows them. One validator on the server serves create and edit; a refused alert comes back with the
 * reason, shown in the dialog.
 * - The dialog: a price level; a zone (a rectangle: entering / exiting / inside / outside, within its own time span);
 *   a drawing (a line, a fib level, a position's entry / stop / target); an indicator (price x line, line x value,
 *   line x line, judged at the close of a chosen timeframe's bar); a move (X pips or X % within N minutes); a
 *   previous-period level (D1 / W1 / MN high, low, close, mid; the period's open), for one symbol or a whole
 *   watchlist; a time (once, or daily in a zone on chosen weekdays); 2 or 3 conditions true on the same bar. Plus a
 *   schedule (hours, weekdays), an expiry, a message with {{placeholders}}, presets, the channels and a sound.
 * - The list: search, filter (status, symbol), sort (newest, name, last fired, distance); the distance from the price
 *   now; edit, clone, pause / resume, delete; bulk actions. The Log: every fired alert from events.jsonl (rotated),
 *   each channel's result, a search, "failed only", re-send.
 * - On the chart: a dashed line with a bell on the price axis (a zone: its fill and edges; a period level: the level in
 *   force now). Drag a level alert to move it (it is armed again from then); right-click near an alert to edit, pause
 *   or delete it; "+" at the crosshair on the right of the chart (an alert or a horizontal line there); Alt+A.
 * - A fired alert: a card with "Show on chart" (the chart opens at the bar), a desktop notification and its sound;
 *   "repeat until dismissed" (Channels > This page) rings every 3 s until the card is closed.
 * Every time here is UTC epoch seconds (the page shows them in its zone).
 */
(function () {
  "use strict";
  var KINDS = [["level", "a price level"], ["zone", "a zone (low - high)"], ["period", "a previous-period level (D1 / W1 / MN)"],
    ["indicator", "an indicator"], ["move", "a fast move (pips or %)"], ["time", "a time (a reminder)"], ["multi", "2 or 3 conditions together"]];
  var PART_KINDS = [["level", "price level"], ["zone", "zone"], ["period", "period level"], ["indicator", "indicator"], ["move", "move"]];
  var LIST_KINDS = ["period", "indicator", "move", "multi"];
  var DRAW_KINDS = { "horizontal-line": "level", "horizontal-ray": "level", "price-label": "level", "price-note": "level",
    "trend-line": "line", ray: "line", "extended-line": "line", "info-line": "line", "trend-angle": "line", rectangle: "zone",
    "fib-retracement": "fib", "long-position": "position", "short-position": "position" };
  var COND_LABEL = { cross: "Crossing", cross_up: "Crossing up", cross_down: "Crossing down", above: "At or above", below: "At or below",
    close_above: "Bar closes above", close_below: "Bar closes below", enter: "Entering", exit: "Exiting", inside: "Inside",
    outside: "Outside", move_up: "Moving up", move_down: "Moving down", move: "Moving up or down", time: "At a time", all: "All true on one bar" };
  var IND_LABEL = { cross: "Crossing", cross_up: "Crossing up", cross_down: "Crossing down", above: "Above (at the close)", below: "Below (at the close)" };
  var SHORT = { cross: "cross", cross_up: "cross ↑", cross_down: "cross ↓", above: "≥", below: "≤", close_above: "close >", close_below: "close <" };
  var PTAG = { high: "H", low: "L", close: "C", mid: "M", open: "O" };
  var FIB_DEFAULT = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
  var DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  var RING_S = 3;
  var BURST = 3;                         // this many fired at once: one card, one sound (the server's DIGEST_MIN)

  function install(X) {
    var C = X.C, $ = X.$, esc = X.esc;
    var A = { list: [], seq: null, engine: null, cfg: null, meta: null, metaP: null, events: [], dist: {}, tab: "list",
      q: "", status: "all", sym: "", sort: "newest", log: { rows: [], more: false, total: 0, q: "", failed: false, busy: false },
      cards: [], ring: null, drag: null, distT: null };
    var audio = null;

    function S() { return X.S(); }
    function byId(id) { for (var i = 0; i < A.list.length; i++) if (A.list[i].id === id) return A.list[i]; return null; }
    function opt(v, label, cur) { return "<option value='" + esc(String(v)) + "'" + (String(v) === String(cur) ? " selected" : "") + ">" + esc(label) + "</option>"; }
    function val(id) { var e = $(id); return e ? e.value : ""; }
    function num(id) { return parseFloat(val(id)); }
    function show(cls, on) { Array.prototype.forEach.call(document.querySelectorAll("#mBody ." + cls), function (e) { e.classList.toggle("hide", !on); }); }
    function family(kind, cond) {
      if (kind === "time") return "time";
      return kind === "indicator" || kind === "multi" || cond === "close_above" || cond === "close_below" ? "bar" : "m1";
    }
    function digits(sym) { var s = X.SYMS[sym]; return s && s.digits != null ? s.digits : 5; }
    function round(p, sym) { var d = digits(sym); return +(+p).toFixed(d); }
    function whenMeta() {
      if (A.meta) return Promise.resolve(A.meta);
      A.metaP = A.metaP || X.api("/api/alerts/meta").then(function (m) { A.meta = m; return m; }).catch(function (e) { A.metaP = null; throw e; });
      return A.metaP;
    }
    function lists() { return X.lists ? X.lists() : []; }

    // ---------------------------------------------------------------- the server's alerts, the fired events
    function refresh() {
      return X.api("/api/alerts").then(function (j) {
        A.list = j.alerts; A.engine = j.engine; if (A.seq == null) A.seq = j.seq;
        repaint(); paintSide();
      }).catch(function () { /* the server may be restarting */ });
    }
    /** New fired events (a poll's answer or the push stream's message): each one once, by its sequence. */
    function takeEvents(j) {
      var fresh = (j.events || []).filter(function (ev) { return A.seq == null || ev.seq > A.seq; })
        .sort(function (a, b) { return a.seq - b.seq; });
      if (fresh.length) {
        fresh.forEach(function (ev) { A.seq = Math.max(A.seq || 0, ev.seq); A.events.unshift(ev); });
        notifyAll(fresh);
        A.events = A.events.slice(0, 50);
        refresh();
        if (A.tab === "log" && X.side() === "alerts") loadLog(true);
      } else if (j.seq != null && A.seq != null && j.seq < A.seq) A.seq = j.seq;   // the server restarted with a shorter log
    }
    /** Every second in live mode (4 s otherwise); while the push stream is healthy it brings the events instead. */
    function poll() {
      if (A.seq == null) { refresh().then(function () { setTimeout(poll, 4000); }); return; }
      if (X.streamOk && X.streamOk()) { setTimeout(poll, 1000); return; }
      X.api("/api/alerts/events?since=" + A.seq).then(takeEvents)
        .catch(function () { /* retry next tick */ }).then(function () { setTimeout(poll, X.live() ? 1000 : 4000); });
    }
    /** The distance of each one-symbol price alert from the price now (the list, period-level lines on the charts). */
    function wantDistance() {
      return !document.hidden && (X.side() === "alerts" || A.list.some(function (a) { return a.geom.kind === "period" && !a.scope && (a.status === "active" || a.status === "paused"); }));
    }
    function takeDistance(j) {
      var moved = Object.keys(j.distance).some(function (id) {
        var a = byId(id), o = A.dist[id], n = j.distance[id];
        return a && a.geom.kind === "period" && (!o || o.level !== n.level);
      });
      A.dist = j.distance;
      if (moved) repaint();
      paintDistances();
    }
    /** Every 2 s in live mode while wanted (10 s otherwise); while the push stream is healthy it brings them. */
    function pollDistance() {
      clearTimeout(A.distT);
      var next = function () { A.distT = setTimeout(pollDistance, X.live() ? 2000 : 10000); };
      if (!wantDistance() || (X.streamOk && X.streamOk())) { next(); return; }
      X.api("/api/alerts/distance").then(takeDistance).catch(function () { /* next time */ }).then(next);
    }

    // ---------------------------------------------------------------- a fired alert: card, notification, sound
    /** A burst (BURST or more in one poll: a refresh delivering hours of bars, a watchlist rule at a new day) is one
     *  toast, one desktop notification, one sound and one card, as the server's digest for Telegram / e-mail. */
    function notifyAll(evs) {
      if (evs.length < BURST) { evs.forEach(notify); return; }
      var n = S().notify || {}, app = evs.filter(function (ev) { return (ev.channels || []).indexOf("app") >= 0; });
      var names = function (xs, k) { return xs.slice(-k).reverse().map(function (ev) { return ev.name; }); };
      X.toast("🔔 " + evs.length + " alerts fired: " + names(evs, 3).join(" · ") + (evs.length > 3 ? " …" : ""));
      if (!app.length) return;
      if (n.desktop && "Notification" in window && Notification.permission === "granted") {
        try {
          new Notification("ChartLab: " + app.length + " alerts", { tag: "chartlab-alerts-" + app[app.length - 1].seq,
            body: names(app, 5).join("\n") + (app.length > 5 ? "\n+" + (app.length - 5) + " more" : "") });
        } catch (e) { /* blocked */ }
      }
      var first = app.filter(function (ev) { return ev.sound !== "off"; })[0];
      var snd = first ? first.sound || (n.sound ? n.soundName || "beep" : null) : null;
      digestCard(app, !!(snd && n.repeat && app.some(function (ev) { return ev.alert; })), snd);
      if (snd) play(snd);
    }
    function notify(ev) {
      var n = S().notify || {}, app = (ev.channels || []).indexOf("app") >= 0;
      X.toast("🔔 " + ev.name + (ev.bar_t ? " · " + (ev.reminder ? "due " : "bar ") + X.fmtTime(ev.bar_t) + " " + S().tz : "") +
        (ev.price != null ? " · " + X.fmtP(ev.price, ev.symbol) : ""));
      if (!app) return;
      if (n.desktop && "Notification" in window && Notification.permission === "granted") {
        try { new Notification("ChartLab: " + (ev.symbol || "alert"), { body: ev.text, tag: "chartlab-alert-" + ev.seq }); } catch (e) { /* blocked */ }
      }
      var snd = ev.sound === "off" ? null : ev.sound || (n.sound ? n.soundName || "beep" : null);
      card(ev, !!(snd && n.repeat && ev.alert), snd);
      if (snd) play(snd);
    }
    function cardBox() {
      var w = $("alCards");
      if (!w) { w = X.el("div", "alCards"); w.id = "alCards"; document.body.appendChild(w); }
      return w;
    }
    function showable(ev) { return !!(ev.symbol && ev.bar_t); }
    function card(ev, ring, snd) {
      addCard([ev], 1, "🔔 " + esc(ev.name),
        "<div class='muted small'>" + esc(String(ev.text || "").split("\n").slice(1, 3).join(" · ")) + "</div>",
        showable(ev) ? "<a class='lnk' data-a='show' data-i='0'>Show on chart</a> " : "", ring, snd);
    }
    /** A burst's card: the newest five, each with Show; the Log for the rest. */
    function digestCard(evs, ring, snd) {
      var top = evs.slice(-5).reverse();
      addCard(top, evs.length, "🔔 " + evs.length + " alerts fired",
        top.map(function (ev, i) {
          return "<div class='small'>" + esc(ev.name) + (showable(ev) ? " <a class='lnk' data-a='show' data-i='" + i + "'>Show</a>" : "") + "</div>";
        }).join(""),
        (evs.length > top.length ? "<span class='muted'>+" + (evs.length - top.length) + " more</span> " : "") +
        "<a class='lnk' data-a='log'>Open the Log</a> ", ring, snd);
    }
    function addCard(evs, n, head, body, links, ring, snd) {
      var w = cardBox(), d = X.el("div", "alCard" + (ring ? " ring" : ""));
      d.innerHTML = "<div class='hd'><b>" + head + "</b><span class='flex'></span><a class='x' title='Dismiss'>✕</a></div>" + body +
        "<div class='small'>" + links + (ring ? "<a class='lnk' data-a='stop'>Stop the sound</a>" : "") + "</div>";
      var it = { ev: evs[0], n: n, el: d, ring: ring, snd: snd, t: Date.now() };
      A.cards.unshift(it);
      w.insertBefore(d, w.firstChild);
      function drop() { d.remove(); A.cards = A.cards.filter(function (x) { return x !== it; }); ringer(); }
      d.querySelector(".x").onclick = drop;
      Array.prototype.forEach.call(d.querySelectorAll("[data-a=show]"), function (a) {
        a.onclick = function () {
          var ev = evs[+a.dataset.i];
          X.showAt(ev.symbol, ev.tf && ev.tf !== "M1" ? ev.tf : "M5", ev.bar_t);
          if (!it.ring) drop();
        };
      });
      var lg = d.querySelector("[data-a=log]");
      if (lg) lg.onclick = function () { openLog(); if (!it.ring) drop(); };
      var st = d.querySelector("[data-a=stop]");
      if (st) st.onclick = function () { it.ring = false; d.classList.remove("ring"); st.remove(); ringer(); };
      if (!ring) setTimeout(function () { if (!it.ring) drop(); }, 15000);
      while (A.cards.length > 6) { var old = A.cards.pop(); old.el.remove(); }
      ringer();
    }
    /** The side panel's Log (the alerts tab opened first). */
    function openLog() {
      var tab = document.querySelector("#side .tab[data-side=alerts]");
      if (tab && X.side() !== "alerts") tab.click();
      A.tab = "log"; paintSide(true);
      return loadLog(true);
    }
    /** "Repeat until dismissed": while a ringing card is open its sound plays every RING_S seconds. */
    function ringer() {
      var r = A.cards.filter(function (x) { return x.ring; })[0];
      if (!r) { clearInterval(A.ring); A.ring = null; return; }
      if (!A.ring) A.ring = setInterval(function () {
        var q = A.cards.filter(function (x) { return x.ring; })[0];
        if (q) play(q.snd); else { clearInterval(A.ring); A.ring = null; }
      }, RING_S * 1000);
    }
    /** The sounds are synthesised (no files): beep, chime, bell, alarm. */
    function play(name) {
      try {
        audio = audio || new (window.AudioContext || window.webkitAudioContext)();
        var t0 = audio.currentTime + 0.02;
        var tone = function (f, at, dur, type, vol) {
          var o = audio.createOscillator(), g = audio.createGain(), t = t0 + at;
          o.type = type || "sine"; o.frequency.value = f;
          g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol || 0.25, t + 0.015);
          g.gain.exponentialRampToValueAtTime(0.0001, t + dur); o.connect(g); g.connect(audio.destination); o.start(t); o.stop(t + dur + 0.02);
        };
        if (name === "chime") [660, 880, 1320].forEach(function (f, i) { tone(f, i * 0.13, 0.35); });
        else if (name === "bell") { tone(1046, 0, 1.2, "sine", 0.3); tone(2093, 0, 0.6, "sine", 0.08); }
        else if (name === "alarm") for (var i = 0; i < 6; i++) tone(i % 2 ? 950 : 700, i * 0.11, 0.1, "square", 0.08);
        else [0, 0.22].forEach(function (d) { tone(880, d, 0.18); });
      } catch (e) { /* no audio */ }
    }

    // ---------------------------------------------------------------- on the chart
    /** The price lines of a symbol's alerts: levels (dashed, draggable when not made from a drawing), a period level
     *  in force now, a zone's edges (the overlay draws the zone; these put the bell on the axis). */
    function linesFor(sym) {
      var out = [];
      if (!S().show.alerts) return out;
      A.list.forEach(function (a) {
        if (a.scope || a.symbol !== sym || (a.status !== "active" && a.status !== "paused")) return;
        var g = a.geom;
        if (g.kind === "level") out.push({ a: a, price: g.price, title: "🔔 " + (SHORT[a.cond] || a.cond), drag: !a.drawing });
        else if (g.kind === "period") {
          var d = A.dist[a.id];
          if (d && d.level != null) out.push({ a: a, price: d.level, title: "🔔 " + g.tf + PTAG[g.level] });
        } else if (g.kind === "zone") {
          out.push({ a: a, price: g.high, title: "🔔", axis: true }); out.push({ a: a, price: g.low, title: "🔔", axis: true });
        }
      });
      return out;
    }
    function paintLines(c) {
      (c.alertLines || []).forEach(function (pl) { try { c.series.removePriceLine(pl); } catch (e) { /* gone */ } });
      c.alertLines = []; c.alertHits = [];
      linesFor(c.cfg.symbol).forEach(function (L) {
        var pl = c.series.createPriceLine({ price: L.price, color: L.a.status === "active" ? "#f5a623" : "rgba(245,166,35,.45)",
          lineWidth: 1, lineStyle: 1, lineVisible: !L.axis, axisLabelVisible: true, title: L.title });
        c.alertLines.push(pl); c.alertHits.push({ id: L.a.id, price: L.price, pl: pl, drag: !!L.drag });
      });
    }
    function repaint() { X.cells().forEach(function (c) { paintLines(c); c.computeOverlay(); }); }
    /** Line and zone alerts of a symbol, for the chart's overlay. */
    function shapes(sym) {
      if (!S().show.alerts) return [];
      return A.list.filter(function (a) {
        return !a.scope && a.symbol === sym && (a.geom.kind === "line" || a.geom.kind === "zone") && (a.status === "active" || a.status === "paused");
      });
    }
    function plotBox(c) {
      var left = (S().look || {}).scaleSide === "left", w = 0;
      try { w = c.chart.priceScale(left ? "left" : "right").width(); } catch (e) { w = 0; }
      var W = c.chEl.clientWidth;
      return left ? { x0: w, x1: W } : { x0: 0, x1: W - w };
    }
    /** The alert nearest to y (within tol px) on chart c: its price line, or a line / zone alert of the overlay at t. */
    function hit(c, y, tol, dragOnly, t) {
      var best = null, bd = tol;
      (c.alertHits || []).forEach(function (h) {
        if (dragOnly && !h.drag) return;
        var yy = c.series.priceToCoordinate(h.price); if (yy === null) return;
        var d = Math.abs(yy - y); if (d <= bd) { bd = d; best = h; }
      });
      if (dragOnly || t == null) return best;
      shapes(c.cfg.symbol).forEach(function (a) {
        var g = a.geom, ps = g.kind === "zone" ? [g.high, g.low] : g.t2 !== g.t1 ? [g.p1 + (g.p2 - g.p1) * (t - g.t1) / (g.t2 - g.t1)] : [];
        ps.forEach(function (p) {
          var yy = c.series.priceToCoordinate(p); if (yy === null) return;
          var d = Math.abs(yy - y); if (d <= bd) { bd = d; best = { id: a.id, price: p }; }
        });
      });
      return best;
    }
    function attach(c) {
      var el = c.chEl;
      el.addEventListener("pointerdown", function (e) {
        if (e.button !== 0 || A.drag || (c.dm && c.dm.tool())) return;
        var r = el.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, b = plotBox(c);
        if (x < b.x0 || x > b.x1) return;
        var h = hit(c, y, 5, true); if (!h) return;
        e.preventDefault(); e.stopPropagation();                  // the chart does not pan, no drawing is picked
        A.drag = { c: c, h: h, y0: y, price: h.price, moved: false, pid: e.pointerId };
        try { el.setPointerCapture(e.pointerId); } catch (er) { /* fine */ }
        c.chart.applyOptions({ handleScroll: false, handleScale: false });
      }, true);
      el.addEventListener("pointermove", function (e) {
        var d = A.drag, r = el.getBoundingClientRect(), y = e.clientY - r.top;
        if (d && d.c === c) {
          e.stopPropagation();
          var p = c.series.coordinateToPrice(y); if (p === null || !isFinite(p)) return;
          d.price = round(p, c.cfg.symbol); d.moved = d.moved || Math.abs(y - d.y0) > 2;
          d.h.pl.applyOptions({ price: d.price, title: "🔔 " + X.fmtP(d.price, c.cfg.symbol) });
          return;
        }
        var x = e.clientX - r.left, b = plotBox(c);
        c.root.classList.toggle("alHover", !e.buttons && !(c.dm && c.dm.tool()) && x >= b.x0 && x <= b.x1 && !!hit(c, y, 5, true));
      }, true);
      function end(e) {
        var d = A.drag; if (!d || d.c !== c) return;
        e.stopPropagation(); A.drag = null;
        try { el.releasePointerCapture(d.pid); } catch (er) { /* fine */ }
        c.chart.applyOptions({ handleScroll: true, handleScale: true });
        if (!d.moved) { paintLines(c); return; }
        X.put("/api/alerts/" + d.h.id, { geom: { kind: "level", price: d.price } }).then(function () {
          X.toast("alert moved to " + X.fmtP(d.price, c.cfg.symbol) + ": armed again from now");
          X.broadcast({ type: "alerts" }); return refresh();
        }).catch(function (er) { X.toast(er.message, true); paintLines(c); });
      }
      el.addEventListener("pointerup", end, true);
      el.addEventListener("pointercancel", end, true);
      // "+" at the crosshair, on the right of the chart (TradingView's): an alert or a horizontal line at that price
      var plus = c.alPlus = X.el("div", "alPlus hide", "+");
      plus.title = "Add an alert or a horizontal line at this price (Alt+A: an alert)";
      c.root.appendChild(plus);
      plus.addEventListener("pointerdown", function (e) { e.stopPropagation(); });
      plus.onpointerenter = function () { clearTimeout(c.alPlusT); };
      plus.onpointerleave = function () { hidePlus(c, 250); };
      plus.onclick = function () {
        var p = c.alPlusPrice, sym = c.cfg.symbol; if (p == null) return;
        var ps = X.fmtP(p, sym), r = plus.getBoundingClientRect();
        X.popup(r.left - 160, r.bottom + 2, [
          { label: "🔔 Add alert at " + ps + "…", run: function () { dialog({ symbol: sym, price: p }); } },
          { label: "Horizontal line at " + ps, run: function () { X.addHLine(c, p); } }]);
      };
    }
    function hidePlus(c, ms) {
      clearTimeout(c.alPlusT);
      c.alPlusT = setTimeout(function () { if (c.alPlus && !c.alPlus.matches(":hover")) c.alPlus.classList.add("hide"); }, ms);
    }
    /** The crosshair moved on chart c (price null: it left). */
    function onCross(c, price, y) {
      if (!c.alPlus) return;
      if (price == null || !isFinite(price) || A.drag || (c.dm && c.dm.tool())) { hidePlus(c, 250); return; }
      clearTimeout(c.alPlusT);
      var b = plotBox(c), left = (S().look || {}).scaleSide === "left";
      c.alPlusPrice = round(price, c.cfg.symbol);
      c.alPlus.style.left = (left ? b.x0 + 3 : b.x1 - 21) + "px";
      c.alPlus.style.top = (c.chEl.offsetTop + y - 9) + "px";
      c.alPlus.classList.remove("hide");
    }
    /** Right-click: the alert near y (at UTC time t) - edit, pause / resume, delete. */
    function menuItems(c, y, t) {
      var h = hit(c, y, 6, false, t), a = h && byId(h.id);
      if (!a) return [];
      return [{ label: "🔔 Edit alert: " + a.name + "…", run: function () { dialog({ edit: a }); } },
        { label: (a.status === "active" ? "⏸ Pause" : "▶ Resume") + " this alert", run: function () { setStatus(a, a.status === "active" ? "paused" : "active"); } },
        { label: "✕ Delete this alert", run: function () { remove(a); } }];
    }
    /** Right-click on a selected drawing (UTC times): the alerts it can carry. */
    function drawingItems(sym, d) {
      var k = d && DRAW_KINDS[d.kind];
      if (!k) return [];
      var what = k === "fib" ? "a fib level…" : k === "position" ? "the position's entry / stop / target…" : "the selected " + String(X.kindLabel(d.kind)).toLowerCase() + "…";
      return [{ label: "🔔 Alert on " + what, run: function () { dialog({ symbol: sym, drawing: d }); } }];
    }

    // ---------------------------------------------------------------- the dialog (create and edit)
    function dialog(pre) {
      return whenMeta().then(function () { build(pre || {}); }).catch(function (e) { X.toast("alerts: " + e.message, true); });
    }
    function srcHtml(id, s, allowValue) {
      var M = A.meta.indicators, kind = s.src || "ind", iid = M[s.id] ? s.id : "EMA", ind = M[iid];
      var h = "<select id='" + id + "_src'>" + opt("close", "price (close)", kind) + opt("ind", "indicator", kind) + (allowValue ? opt("value", "a value", kind) : "") + "</select> ";
      if (kind === "ind") {
        h += "<select id='" + id + "_id'>" + Object.keys(M).map(function (k) { return opt(k, M[k].name, iid); }).join("") + "</select> ";
        Object.keys(ind.params).forEach(function (p) {
          var v = s.params && s.params[p] != null ? s.params[p] : ind.params[p];
          h += "<label class='ck'>" + esc(p) + " <input id='" + id + "_p_" + p + "' value='" + esc(String(v)) + "' style='width:46px'></label>";
        });
        if (ind.keys.length > 1) h += "<select id='" + id + "_key'>" + ind.keys.map(function (k) { return opt(k, k, s.key || ind.keys[0]); }).join("") + "</select>";
      } else if (kind === "value") h += "<input id='" + id + "_val' value='" + (s.value != null ? s.value : 70) + "' style='width:80px'>";
      return h;
    }
    function srcRead(id) {
      var kind = val(id + "_src");
      if (kind === "close") return { src: "close" };
      if (kind === "value") return { src: "value", value: $(id + "_val") ? num(id + "_val") : 70 };
      var iid = A.meta.indicators[val(id + "_id")] ? val(id + "_id") : "EMA", ind = A.meta.indicators[iid], p = {};
      Object.keys(ind.params).forEach(function (k) { p[k] = $(id + "_p_" + k) ? num(id + "_p_" + k) : ind.params[k]; });
      var out = { src: "ind", id: iid, params: p };
      if ($(id + "_key")) out.key = val(id + "_key");
      return out;
    }
    function bindSrc(id, allowValue) {
      var box = $(id + "_box"); if (!box) return;
      var re = function () { var s = srcRead(id); box.innerHTML = srcHtml(id, s, allowValue); bindSrc(id, allowValue); };
      $(id + "_src").onchange = re;
      if ($(id + "_id")) $(id + "_id").onchange = function () { var s = srcRead(id); s.params = null; s.key = null; box.innerHTML = srcHtml(id, s, allowValue); bindSrc(id, allowValue); };
    }
    /** The inputs of one condition kind, ids prefixed P (the main condition: "a", so its price is aPrice). */
    function fieldsHtml(kind, P, g, sym, px) {
      g = g || {};
      var fp = function (v) { return v != null && isFinite(v) ? X.fmtP(v, sym) : ""; };
      if (kind === "level") return "<input id='" + P + "Price' value='" + fp(g.price != null ? g.price : px) + "' style='width:110px'>";
      if (kind === "zone") return "low <input id='" + P + "Low' value='" + fp(g.low != null ? g.low : px) + "' style='width:100px'> high <input id='" + P + "High' value='" + fp(g.high) + "' style='width:100px'>";
      if (kind === "period") return "<select id='" + P + "PLv'>" + Object.keys(A.meta.period_levels).map(function (k) { return opt(k, k, g.level || "high"); }).join("") + "</select> of " +
        "<select id='" + P + "PTf'>" + A.meta.period_tfs.map(function (k) { return opt(k, k === "D1" ? "the day (D1)" : k === "W1" ? "the week (W1)" : "the month (MN)", g.tf || "D1"); }).join("") + "</select>" +
        " <span class='muted small'>(previous period's; open = this period's)</span>";
      if (kind === "indicator") return "<span id='" + P + "A_box'>" + srcHtml(P + "A", g.a || { src: "close" }, false) + "</span><br><span class='muted'>against</span> <span id='" +
        P + "B_box'>" + srcHtml(P + "B", g.b || { src: "ind", id: "EMA", params: { length: 50 } }, true) + "</span>";
      if (kind === "move") return "<input id='" + P + "Amt' value='" + (g.amount != null ? g.amount : 20) + "' style='width:60px'> <select id='" + P + "Unit'>" +
        opt("pips", "pips", g.unit || "pips") + opt("pct", "%", g.unit || "pips") + "</select> within <input id='" + P + "Min' value='" + (g.minutes || 15) + "' style='width:56px'> min";
      return "";
    }
    function bindFields(kind, P) { if (kind === "indicator") { bindSrc(P + "A", false); bindSrc(P + "B", true); } }
    function readGeom(kind, P) {
      if (kind === "level") return { kind: "level", price: num(P + "Price") };
      if (kind === "zone") return { kind: "zone", low: num(P + "Low"), high: num(P + "High") };
      if (kind === "period") return { kind: "period", tf: val(P + "PTf"), level: val(P + "PLv") };
      if (kind === "indicator") return { kind: "indicator", a: srcRead(P + "A"), b: srcRead(P + "B") };
      if (kind === "move") return { kind: "move", amount: num(P + "Amt"), unit: val(P + "Unit"), minutes: parseInt(val(P + "Min"), 10) };
      return null;
    }
    function condOpts(kind, cur) {
      var L = kind === "indicator" ? IND_LABEL : COND_LABEL, list = A.meta.for_geom[kind === "fib" || kind === "position" ? "level" : kind] || [];
      return list.map(function (k) { return opt(k, L[k] || k, cur); }).join("");
    }
    function daysHtml(attr, days) {
      return DAYS.map(function (d, i) { return "<label class='ck'><input type='checkbox' " + attr + "='" + i + "'" + (days.indexOf(i) >= 0 ? " checked" : "") + ">" + d + "</label>"; }).join("");
    }
    function readDays(attr) {
      return Array.prototype.filter.call(document.querySelectorAll("#mBody [" + attr + "]"), function (x) { return x.checked; }).map(function (x) { return +x.getAttribute(attr); });
    }
    function zoneOpts(cur) { var Z = A.meta.zones; return Object.keys(Z).map(function (k) { return opt(k, Z[k], cur); }).join(""); }
    function fibPrice(d, r) {
      var p = d.points || [], st = d.style || {}; if (p.length < 2) return null;
      var u = st.reverse ? p[0].price : p[1].price, x = st.reverse ? p[1].price : p[0].price;
      return u + r * (x - u);
    }
    function posPrice(d, which) {
      var p = d.points || [], st = d.style || {}; if (!p.length) return null;
      var e = p[0].price, side = d.kind === "long-position" ? 1 : -1, span = p.length > 1 ? Math.abs(p[1].price - e) : 0;
      var sd = st.stopLevel != null ? +st.stopLevel : span, pd = st.profitLevel != null ? +st.profitLevel : span;
      return which === "stop" ? e - side * sd : which === "target" ? e + side * pd : e;
    }
    function findDrawing(sym, id) {
      var cs = X.cells();
      for (var i = 0; i < cs.length; i++) {
        if (cs[i].cfg.symbol !== sym || !cs[i].dm) continue;
        var d = cs[i].dm.get(id); if (d) return X.utcDrawing(d);
      }
      return null;
    }

    function build(pre) {
      var M = A.meta, c = X.activeCell(), ed = pre.edit || null;
      var sym = ed ? ed.symbol || c.cfg.symbol : pre.symbol || c.cfg.symbol;
      var drawing = pre.drawing || (ed && ed.drawing ? findDrawing(sym, ed.drawing.id) : null);
      var dk = drawing ? DRAW_KINDS[drawing.kind] : ed && ed.drawing ? DRAW_KINDS[ed.drawing.kind] || "level" : null;
      var part = ed && ed.drawing ? ed.drawing.part || {} : {};
      var g = ed ? ed.geom : pre.zone ? { kind: "zone", low: pre.zone.low, high: pre.zone.high } : {};
      var kind0 = dk ? "drawing" : ed ? g.kind : pre.kind || (pre.zone ? "zone" : "level");
      var px = pre.price != null ? pre.price : X.lastPrice(sym);
      var lnames = lists(), scope0 = ed && ed.scope ? "list:" + ed.scope.list : pre.list ? "list:" + pre.list : "";
      var cfg = A.cfg || {}, on = function (ch) { return ch === "app" || (cfg[ch] || {}).enabled; };
      var chans0 = ed ? ed.channels : ["app"].concat(["telegram", "email", "webhook"].filter(on));
      var hours = ed && ed.hours || null, tz = (cfg.tz || "MYT");
      var tfs = (X.SYMS[sym] || {}).timeframes || ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN"];
      var tf0 = ed && family(g.kind, ed.cond) === "bar" ? ed.tf : tfs.indexOf(c.cfg.tf) >= 0 ? c.cfg.tf : "H1";
      var tg = g.kind === "time" ? g : { daily: "08:00", tz: tz, days: [0, 1, 2, 3, 4] };
      var exp = ed && ed.expires ? X.fmtTime(ed.expires) : "";
      var dName = drawing ? (drawing.name || X.kindLabel(drawing.kind)) : ed && ed.drawing ? X.kindLabel(ed.drawing.kind) : "";
      var partHtml = "";
      if (dk === "fib") {
        var lv = drawing && drawing.style && Array.isArray(drawing.style.levels) ? drawing.style.levels.filter(function (x) { return x.visible !== false; }).map(function (x) { return +x.coeff; }) : FIB_DEFAULT;
        if (part.ratio != null && lv.indexOf(+part.ratio) < 0) lv.push(+part.ratio);
        partHtml = " level <select id='aRatio'>" + lv.map(function (r) {
          var p = drawing ? fibPrice(drawing, r) : null; return opt(r, r + (p != null ? "  (" + X.fmtP(p, sym) + ")" : ""), part.ratio != null ? part.ratio : 0.618); }).join("") + "</select>";
      } else if (dk === "position") {
        partHtml = " <select id='aWhich'>" + ["entry", "stop", "target"].map(function (w) {
          var p = drawing ? posPrice(drawing, w) : null; return opt(w, w + (p != null ? "  (" + X.fmtP(p, sym) + ")" : ""), part.which || "stop"); }).join("") + "</select>";
      } else if (dk === "zone") {
        partHtml = " <label class='ck'><input type='checkbox' id='aSpan'" + (ed ? (part.span ? " checked" : "") : " checked") + "> only within its own time span</label>";
      }
      var presets = (cfg.presets || []);
      modal((ed ? "Edit alert · " : "New alert · ") + (scope0 ? scope0.slice(5) : sym || "reminder"), "<div class='form'>" +
        "<span class='r-scope'>On</span><select class='r-scope' id='aScope'>" + opt("", sym + " (this chart)", scope0) +
          lnames.map(function (n) { return opt("list:" + n, "every symbol of watchlist " + n, scope0); }).join("") + "</select>" +
        (dk ? "<span>Drawing</span><span><b>" + esc(dName) + "</b>" + partHtml + " <span class='muted small'>(the alert follows it when it moves)</span></span>" :
          "<span>Alert on</span><select id='aKind'>" + KINDS.map(function (k) { return opt(k[0], k[1], kind0); }).join("") + "</select>") +
        "<span class='r-cond'>Condition</span><select class='r-cond' id='aCond'></select>" +
        "<span class='r-where'>Where</span><span class='r-where' id='aWhere'></span>" +
        "<span class='r-time'>When</span><span class='r-time'><select id='aWhen'>" + opt("daily", "every day at", g.at ? "once" : "daily") + opt("once", "once at", g.at ? "once" : "daily") + "</select> " +
          "<input id='aAt' class='t-once' placeholder='YYYY-MM-DD HH:MM (" + esc(S().tz) + ")' value='" + (g.at ? X.fmtTime(g.at) : "") + "' style='width:170px'>" +
          "<input id='aDaily' class='t-daily' value='" + esc(tg.daily || "08:00") + "' style='width:60px'> <select id='aZone' class='t-daily'>" + zoneOpts(tg.tz || tz) + "</select></span>" +
        "<span class='r-time t-daily'>Days</span><span class='r-time t-daily'>" + daysHtml("data-day", tg.days || [0, 1, 2, 3, 4]) + "</span>" +
        "<span class='r-multi'>Conditions</span><span class='r-multi'>" + [0, 1, 2].map(function (k) { return "<div class='part' id='aP" + k + "'></div>"; }).join("") + "</span>" +
        "<span class='r-tf'>Timeframe</span><span class='r-tf'><select id='aTf'>" + tfs.map(function (t) { return opt(t, t, tf0); }).join("") + "</select> <span class='muted small'>judged when its bar closes</span></span>" +
        "<span class='r-trig'>Fires</span><select class='r-trig' id='aTrig'>" + opt("touch", "intrabar, as price touches", ed ? ed.trigger : "touch") + opt("close", "when the M1 bar closes", ed ? ed.trigger : "touch") + "</select>" +
        "<span class='r-rep'>Trigger</span><span class='r-rep'><select id='aRep'></select> <span class='r-cool'><input id='aCool' type='number' min='1' value='" + (ed ? ed.cooldown_min : 60) + "' style='width:64px'> min</span></span>" +
        "<span class='r-sched'>Only</span><span class='r-sched'><label class='ck'><input type='checkbox' id='aHOn'" + (hours ? " checked" : "") + "> between</label>" +
          "<input id='aHFrom' value='" + esc(hours ? hours.from : "08:00") + "' style='width:56px'> and <input id='aHTo' value='" + esc(hours ? hours.to : "17:00") + "' style='width:56px'> " +
          "<select id='aHZone'>" + zoneOpts(hours ? hours.tz : "Europe/London") + "</select><br>" + daysHtml("data-hday", hours ? hours.days : [0, 1, 2, 3, 4]) + "</span>" +
        "<span>Expires</span><input id='aExp' placeholder='never (or YYYY-MM-DD HH:MM, " + esc(S().tz) + ")' value='" + esc(exp) + "'>" +
        "<span>Name</span><input id='aLabel' placeholder='(made from the condition)' value='" + esc(ed && ed.label && !ed.drawing ? ed.label : "") + "'>" +
        "<span>Message</span><span><input id='aMsg' placeholder='optional, e.g. {{symbol}} at {{price}}' value='" + esc(ed ? ed.message || "" : "") + "' style='width:100%'><br>" +
          "<span class='muted small'>" + M.placeholders.map(function (p) { return "<a class='lnk ph' data-ph='" + p + "'>{{" + p + "}}</a>"; }).join(" ") + "</span><br>" +
          "<select id='aPreset'><option value=''>presets…</option>" + presets.map(function (p, i) { return opt(i, p.name, ""); }).join("") + "</select> <a class='lnk' id='aSavePre'>save as preset…</a></span>" +
        "<span>Send to</span><span>" + [["app", "This page"], ["telegram", "Telegram"], ["email", "E-mail"], ["webhook", "Webhook"]].map(function (ch) {
          var ok = on(ch[0]);
          return "<label class='ck'><input type='checkbox' data-ch='" + ch[0] + "'" + (chans0.indexOf(ch[0]) >= 0 && ok ? " checked" : "") + (ok ? "" : " disabled") + "> " + ch[1] +
            (ok ? "" : " <span class='muted'>(off)</span>") + "</label>"; }).join("") + " <a id='aChan' class='lnk'>channels…</a></span>" +
        "<span>Sound</span><span><select id='aSound'>" + opt("", "the page's (" + ((S().notify || {}).soundName || "beep") + ")", ed ? ed.sound : "") +
          M.sounds.map(function (s) { return opt(s, s, ed ? ed.sound : ""); }).join("") + opt("off", "none", ed ? ed.sound : "") + "</select> <a class='lnk' id='aPlay'>▶ play</a></span>" +
        "</div><p class='muted small' id='aNote'></p>" +
        "<p><button class='tb on' id='aGo'>" + (ed ? "Save" : "Create alert") + "</button> <span id='aErr' style='color:var(--down)'></span></p>");
      var drew = {}, repTouched = !!ed;        // kind -> geometry typed so far (switching kinds keeps it); a repeat picked
      function curKind() { return dk ? "drawing" : val("aKind"); }
      function geomKind() { var k = curKind(); return k === "drawing" ? (dk === "fib" || dk === "position" ? "level" : dk) : k; }
      function scoped() { return val("aScope").indexOf("list:") === 0; }
      function paintWhere(first) {
        var k = curKind(), w = $("aWhere");
        if (["level", "zone", "period", "indicator", "move"].indexOf(k) >= 0) {
          w.innerHTML = fieldsHtml(k, "a", first ? g : drew[k] || {}, sym, px); bindFields(k, "a");
        } else w.innerHTML = "";
        if (k === "multi") [0, 1, 2].forEach(function (i) { paintPart(i, first && g.kind === "multi" ? g.parts[i] : null); });
      }
      function paintPart(i, p) {
        var box = $("aP" + i), kinds = PART_KINDS.filter(function (x) { return !scoped() || LIST_KINDS.indexOf(x[0]) >= 0; });
        var k = p ? p.geom.kind : box.dataset.k || (i === 0 ? (scoped() ? "period" : "level") : i === 1 ? "indicator" : "");
        if (scoped() && k && LIST_KINDS.indexOf(k) < 0) k = "period";
        box.dataset.k = k;
        box.innerHTML = "<select id='aP" + i + "_kind'>" + (i === 2 ? opt("", "(none)", k) : "") + kinds.map(function (x) { return opt(x[0], x[1], k); }).join("") + "</select> " +
          (k ? "<select id='aP" + i + "_cond'>" + condOpts(k, p ? p.cond : k === "indicator" ? "above" : k === "move" ? "move" : k === "zone" ? "inside" : "close_above") + "</select> " +
            fieldsHtml(k, "aP" + i, p ? p.geom : {}, sym, px) : "");
        bindFields(k, "aP" + i);
        $("aP" + i + "_kind").onchange = function () { box.dataset.k = val("aP" + i + "_kind"); paintPart(i, null); };
      }
      function fill(first) {
        var k = curKind(), gk = geomKind(), sel = $("aCond"), cur = first ? (ed ? ed.cond : "") : sel.value;
        if (!dk)                                     // a watchlist alert: period, indicator, move or multi only
          Array.prototype.forEach.call($("aKind").options, function (o) { o.disabled = scoped() && LIST_KINDS.indexOf(o.value) < 0; });
        sel.innerHTML = condOpts(dk ? dk : gk, cur);
        if (!cur || !Array.prototype.some.call(sel.options, function (o) { return o.value === cur; }))
          sel.value = gk === "zone" ? "enter" : gk === "indicator" ? "cross" : gk === "move" ? "move" : sel.options.length ? sel.options[0].value : "";
        var cond = sel.value, fam = family(gk, cond);
        show("r-scope", !dk && k !== "time" && lnames.length > 0);
        show("r-cond", k !== "time" && k !== "multi");
        show("r-where", ["level", "zone", "period", "indicator", "move"].indexOf(k) >= 0);
        show("r-time", k === "time"); show("r-multi", k === "multi");
        show("r-tf", fam === "bar"); show("r-trig", fam === "m1");
        show("r-rep", k !== "time"); show("r-sched", k !== "time");
        if (k === "time") { var once = val("aWhen") === "once"; show("t-once", once); show("t-daily", !once); }
        var rep = $("aRep"), rc = first && ed ? ed.repeat : repTouched ? rep.value : scoped() ? (gk === "period" ? "period" : "every") : "once";
        rep.innerHTML = opt("once", "only once", rc) + opt("every", "every time, at most every", rc) + (gk === "period" ? opt("period", "once per period (each " + (val("aPTf") || "D1") + ")", rc) : "");
        if (!Array.prototype.some.call(rep.options, function (o) { return o.value === rc; })) rep.value = "once";
        show("r-cool", rep.value === "every");
        $("aNote").textContent = k === "time" ? "A reminder: the server sends it at that time (LATE if ChartLab was not running then)." :
          fam === "bar" ? "Judged on each complete " + val("aTf") + " bar from now on (the bar holding this moment included), as the chart computes it." :
          X.live() ? "LIVE: checked every second on priceData's live layer (the FTMO terminal); only price after now counts." :
          "Checked on priceData's M1 bars as they arrive (start the server with --live for real time); only bars from now on count.";
      }
      paintWhere(true); fill(true);
      var curKindPrev = curKind();
      function kindChanged() { drew[curKindPrev] = readGeom(curKindPrev, "a"); curKindPrev = curKind(); paintWhere(false); fill(false); }
      if (!dk) $("aKind").onchange = kindChanged;
      $("aScope").onchange = function () {
        if (!dk && scoped() && LIST_KINDS.indexOf(curKind()) < 0) { $("aKind").value = "period"; kindChanged(); } else fill(false);
        if (curKind() === "multi") [0, 1, 2].forEach(function (i) { paintPart(i, null); });
      };
      $("aCond").onchange = function () { fill(false); };
      $("aRep").onchange = function () { repTouched = true; show("r-cool", val("aRep") === "every"); };
      $("aWhen").onchange = function () { fill(false); };
      $("aTf").onchange = function () { fill(false); };
      $("aWhere").addEventListener("change", function (e) { if (e.target.id === "aPTf") fill(false); });
      $("aChan").onclick = channels;
      $("aPlay").onclick = function () { var s = val("aSound") || (S().notify || {}).soundName || "beep"; if (s !== "off") play(s); };
      Array.prototype.forEach.call(document.querySelectorAll("#mBody .ph"), function (a) {
        a.onclick = function () {
          var m = $("aMsg"), t = "{{" + a.dataset.ph + "}}", i = m.selectionStart != null ? m.selectionStart : m.value.length;
          m.value = m.value.slice(0, i) + t + m.value.slice(m.selectionEnd != null ? m.selectionEnd : i); m.focus(); m.selectionStart = m.selectionEnd = i + t.length;
        };
      });
      $("aPreset").onchange = function () {
        var p = presets[+val("aPreset")]; if (!p) return;
        $("aMsg").value = p.message || "";
        Array.prototype.forEach.call(document.querySelectorAll("#mBody [data-ch]"), function (x) { if (!x.disabled) x.checked = (p.channels || []).indexOf(x.dataset.ch) >= 0; });
      };
      $("aSavePre").onclick = function () {
        var name = window.prompt("Preset name (message + channels)"); if (!name) return;
        var list = presets.filter(function (p) { return p.name !== name; }).concat([{ name: name, message: val("aMsg"), channels: chansRead() }]);
        X.put("/api/alerts/config", { presets: list }).then(function (c2) {
          A.cfg = c2; presets = c2.presets || [];
          $("aPreset").innerHTML = "<option value=''>presets…</option>" + presets.map(function (p, i) { return opt(i, p.name, ""); }).join("");
          X.toast("preset saved: " + name);
        }).catch(function (e) { $("aErr").textContent = e.message; });
      };
      function chansRead() { return Array.prototype.filter.call(document.querySelectorAll("#mBody [data-ch]"), function (x) { return x.checked; }).map(function (x) { return x.dataset.ch; }); }
      $("aGo").onclick = function () {
        var k = curKind(), err = function (m) { $("aErr").textContent = m; };
        var body = { message: val("aMsg"), channels: chansRead(), sound: val("aSound"), label: val("aLabel").trim() };
        if (k !== "time") {
          body.cond = val("aCond"); body.repeat = val("aRep"); body.cooldown_min = +val("aCool") || 60;
          var fam = family(geomKind(), body.cond);
          if (fam === "bar") body.tf = val("aTf"); else body.trigger = val("aTrig");
          if (!ed) body.chart_tf = c.cfg.tf;            // the picture's timeframe for a price alert (round 6)
          body.hours = $("aHOn").checked ? { from: val("aHFrom"), to: val("aHTo"), tz: val("aHZone"), days: readDays("data-hday") } : null;
        }
        var ex = val("aExp").trim();
        if (ex) { var et = C.parseTime(ex, X.off()); if (!isFinite(et)) { err("expiry: YYYY-MM-DD HH:MM"); return; } body.expires = et; } else body.expires = null;
        if (k === "drawing") {
          body.drawing_id = drawing ? drawing.id : ed.drawing.id;
          body.part = dk === "fib" ? { ratio: +val("aRatio") } : dk === "position" ? { which: val("aWhich") } : dk === "zone" && $("aSpan").checked ? { span: true } : null;
          body.symbol = sym;
        } else if (k === "time") {
          if (val("aWhen") === "once") {
            var at = C.parseTime(val("aAt"), X.off()); if (!isFinite(at)) { err("the time: YYYY-MM-DD HH:MM"); return; }
            body.geom = { kind: "time", at: at };
          } else body.geom = { kind: "time", daily: val("aDaily"), tz: val("aZone"), days: readDays("data-day") };
          body.symbol = ""; body.cond = "time";
        } else if (k === "multi") {
          body.cond = "all";
          body.geom = { kind: "multi", parts: [0, 1, 2].filter(function (i) { return $("aP" + i).dataset.k; }).map(function (i) {
            var pk = $("aP" + i).dataset.k; return { cond: val("aP" + i + "_cond"), geom: readGeom(pk, "aP" + i) }; }) };
        } else body.geom = readGeom(k, "a");
        if (k !== "drawing" && k !== "time") {
          if (scoped()) { body.scope = { list: val("aScope").slice(5) }; body.symbol = ""; }
          else { body.scope = null; body.symbol = sym; }
        }
        var ready = Promise.resolve();
        if (k === "drawing" && !ed) ready = c.flushDrawings(true);
        ready.then(function () { return ed ? X.put("/api/alerts/" + ed.id, body) : X.post("/api/alerts", body); }).then(function (j) {
          X.closeModal(); X.toast((ed ? "alert saved: " : "alert set: ") + j.alert.name); refresh(); X.broadcast({ type: "alerts" });
          if (body.channels.indexOf("app") >= 0 && "Notification" in window && Notification.permission === "default") Notification.requestPermission();
        }).catch(function (e) { err(e.message); });
      };
    }
    function modal(t, h) { X.modal(t, h); }

    // ---------------------------------------------------------------- actions
    function setStatus(a, status) {
      return X.put("/api/alerts/" + a.id, { status: status }).then(function () { X.broadcast({ type: "alerts" }); return refresh(); })
        .catch(function (e) { X.toast(e.message, true); });
    }
    function remove(a) {
      return X.del("/api/alerts/" + a.id).then(function () { X.broadcast({ type: "alerts" }); return refresh(); }).catch(function (e) { X.toast(e.message, true); });
    }
    function clone(a) {
      return X.post("/api/alerts/" + a.id + "/clone", {}).then(function (j) { X.toast("cloned: " + j.alert.name); X.broadcast({ type: "alerts" }); return refresh(); })
        .catch(function (e) { X.toast(e.message, true); });
    }
    function bulk(action, ids) {
      return X.post("/api/alerts/bulk", { action: action, ids: ids }).then(function (j) {
        X.toast(action.replace("_", " ") + ": " + j.count + " alert(s)"); X.broadcast({ type: "alerts" }); return refresh();
      }).catch(function (e) { X.toast(e.message, true); });
    }

    // ---------------------------------------------------------------- the side panel: list and Log
    function distText(id) {
      var d = A.dist[id];
      if (!d || d.dist_pips == null) return "";
      var v = d.dist_pips;
      return Math.abs(v) < 0.05 ? "at the level" : Math.abs(v).toFixed(1) + " pips away " + (v > 0 ? "↑" : "↓");
    }
    function shown() {
      var q = A.q.toLowerCase().split(/\s+/).filter(Boolean);
      var out = A.list.filter(function (a) {
        if (A.status === "error" ? !a.error : A.status !== "all" && a.status !== A.status) return false;
        if (A.sym && (a.scope ? "list:" + a.scope.list : a.symbol) !== A.sym) return false;
        var hay = (a.name + " " + (a.label || "") + " " + (a.message || "")).toLowerCase();
        return q.every(function (w) { return hay.indexOf(w) >= 0; });
      });
      var dist = function (a) { var d = A.dist[a.id]; return d && d.dist_pips != null ? Math.abs(d.dist_pips) : Infinity; };
      var key = { newest: function (a, b) { return (b.created || 0) - (a.created || 0); },
        name: function (a, b) { return a.name < b.name ? -1 : a.name > b.name ? 1 : 0; },
        fired: function (a, b) { return (b.last_fired || 0) - (a.last_fired || 0); },
        distance: function (a, b) { return dist(a) - dist(b); } }[A.sort] || null;
      return key ? out.sort(key) : out;
    }
    function paintSide(force) {
      var w = $("sideAlerts"); if (!w || X.side() !== "alerts") return;
      if (force || w.dataset.tab !== A.tab || !$("alTabs")) {
        w.dataset.tab = A.tab;
        w.innerHTML = "<div class='row'><button class='tb on' id='alNew'>+ Alert</button><button class='tb' id='alCheck' title='Check every alert now'>Check now</button>" +
          "<button class='tb' id='alBulk' title='Pause, resume or delete several'>⋯</button><span class='flex'></span><button class='tb' id='alChan'>Channels…</button></div>" +
          "<div class='row small muted' id='alEng'></div>" +
          "<div class='altabs' id='alTabs'><button class='tb" + (A.tab === "list" ? " on" : "") + "' data-t='list'>Alerts</button><button class='tb" + (A.tab === "log" ? " on" : "") + "' data-t='log'>Log</button></div>" +
          (A.tab === "list" ?
            "<div class='alfilt'><input id='alQ' placeholder='Search' value='" + esc(A.q) + "'>" +
            "<select id='alSt'>" + [["all", "all"], ["active", "active"], ["paused", "paused"], ["triggered", "triggered"], ["expired", "expired"], ["error", "error"]].map(function (x) { return opt(x[0], x[1], A.status); }).join("") + "</select>" +
            "<select id='alSym'></select><select id='alSort'>" + [["newest", "newest"], ["name", "name"], ["fired", "last fired"], ["distance", "distance"]].map(function (x) { return opt(x[0], x[1], A.sort); }).join("") + "</select></div>" +
            "<div id='alRows'></div>" :
            "<div class='alfilt'><input id='lgQ' placeholder='Search the log' value='" + esc(A.log.q) + "'><label class='ck'><input type='checkbox' id='lgFail'" + (A.log.failed ? " checked" : "") + "> failed / retrying</label></div>" +
            "<div id='lgRows'></div><div class='row'><button class='tb' id='lgMore'>Load more</button><span class='muted small' id='lgTot'></span></div>");
        $("alNew").onclick = function () { dialog({ symbol: X.activeCell().cfg.symbol }); };
        $("alCheck").onclick = function () { X.post("/api/alerts/check", {}).then(function (j) { X.toast("checked: " + j.fired.length + " fired"); refresh(); }).catch(function (er) { X.toast(er.message, true); }); };
        $("alChan").onclick = channels;
        $("alBulk").onclick = function () {
          var ids = shown().map(function (a) { return a.id; }), r = $("alBulk").getBoundingClientRect();
          X.popup(r.left, r.bottom + 2, [
            { label: "Pause the " + ids.length + " shown", run: function () { bulk("pause", ids); } },
            { label: "Resume the " + ids.length + " shown", run: function () { bulk("resume", ids); } },
            { label: "Delete the triggered / expired", run: function () { bulk("delete_triggered", null); } },
            { label: "Delete the " + ids.length + " shown…", run: function () { if (window.confirm("Delete " + ids.length + " alert(s)?")) bulk("delete", ids); } }]);
        };
        Array.prototype.forEach.call(w.querySelectorAll("#alTabs button"), function (b) {
          b.onclick = function () { A.tab = b.dataset.t; paintSide(true); if (A.tab === "log") loadLog(true); };
        });
        if (A.tab === "list") {
          $("alQ").oninput = function () { A.q = $("alQ").value; paintRows(); };
          $("alSt").onchange = function () { A.status = val("alSt"); paintRows(); };
          $("alSym").onchange = function () { A.sym = val("alSym"); paintRows(); };
          $("alSort").onchange = function () { A.sort = val("alSort"); paintRows(); };
        } else {
          var lt = null;
          $("lgQ").oninput = function () { clearTimeout(lt); lt = setTimeout(function () { A.log.q = val("lgQ"); loadLog(true); }, 300); };
          $("lgFail").onchange = function () { A.log.failed = $("lgFail").checked; loadLog(true); };
          $("lgMore").onclick = function () { loadLog(false); };
        }
      }
      var e = A.engine || {};
      $("alEng").innerHTML = (e.running ? "Engine on" : "Engine OFF") + " · checks every " + (e.interval_s || "?") + " s" +
        (e.last_check ? " · last " + X.fmtTime(e.last_check) : "") + (e.outbox ? " · " + e.outbox + " to send" : "") +
        (e.last_error ? " · <span style='color:var(--down)'>error</span>" : "");
      if (A.tab === "list") paintRows(); else paintLogRows();
    }
    function paintRows() {
      var w = $("alRows"); if (!w) return;
      var syms = {};
      A.list.forEach(function (a) { syms[a.scope ? "list:" + a.scope.list : a.symbol || ""] = 1; });
      var ss = $("alSym");
      ss.innerHTML = opt("", "every symbol", A.sym) + Object.keys(syms).sort().map(function (k) { return opt(k, k.indexOf("list:") === 0 ? "watchlist " + k.slice(5) : k || "reminders", A.sym); }).join("");
      var list = shown(), dl = (A.engine || {}).data_last || {};
      if (!A.list.length) { w.innerHTML = "<div class='row small muted'>No alerts. Right-click the chart (Add alert at …), use + at the crosshair, Alt+A, or + Alert.</div>"; return; }
      if (!list.length) { w.innerHTML = "<div class='row small muted'>No alert matches.</div>"; return; }
      w.innerHTML = list.map(function (a) {
        var st = a.status, dot = a.error ? "err" : st === "active" ? "on" : st === "triggered" ? "hit" : "off";
        return "<div class='al' data-id='" + esc(a.id) + "'><i class='" + dot + "'></i><div class='k'><div>" + esc(a.label && !a.drawing && a.name.indexOf(a.label) < 0 ? a.label + " · " + a.name : a.name) + "</div><div class='muted'>" + st +
          (a.fired ? " · fired " + a.fired + "×, last " + X.fmtTime(a.last_fired) : "") + (a.drawing_missing ? " · drawing removed" : "") +
          (a.hours ? " · " + esc(a.hours.from + "-" + a.hours.to) : "") + " · " + esc(a.channels.join(", ")) +
          (!a.scope && dl[a.symbol] ? " · data to " + X.fmtTime(dl[a.symbol]) : "") +
          " <span class='dist' data-dist='" + esc(a.id) + "'>" + esc(distText(a.id)) + "</span>" +
          (a.error ? "<div style='color:var(--down)'>" + esc(a.error) + "</div>" : "") + "</div></div>" +
          "<a data-a='edit' title='Edit'>✎</a><a data-a='clone' title='Clone'>⧉</a>" +
          (st === "active" || st === "paused" ? "<a data-a='pause' title='Pause / resume'>" + (st === "active" ? "⏸" : "▶") + "</a>" : "<a data-a='again' title='Arm again from now'>↻</a>") +
          "<a data-a='del' title='Delete'>✕</a></div>";
      }).join("");
      Array.prototype.forEach.call(w.querySelectorAll(".al"), function (r) {
        var a = byId(r.dataset.id); if (!a) return;
        r.querySelector(".k").onclick = function () { if (a.symbol && X.SYMS[a.symbol]) X.pickSymbol(a.symbol); };
        Array.prototype.forEach.call(r.querySelectorAll("a[data-a]"), function (b) {
          b.onclick = function () {
            var k = b.dataset.a;
            if (k === "edit") dialog({ edit: a });
            else if (k === "clone") clone(a);
            else if (k === "del") remove(a);
            else setStatus(a, k === "pause" && a.status === "active" ? "paused" : "active");
          };
        });
      });
    }
    function paintDistances() {
      Array.prototype.forEach.call(document.querySelectorAll("#alRows [data-dist]"), function (s) { s.textContent = distText(s.dataset.dist); });
      if (A.sort === "distance" && X.side() === "alerts" && A.tab === "list") paintRows();
    }
    function loadLog(reset) {
      if (A.log.busy) return Promise.resolve();
      var L = A.log, before = !reset && L.rows.length ? L.rows[L.rows.length - 1].seq : null;
      L.busy = true;
      return X.api("/api/alerts/log?limit=50" + (before != null ? "&before=" + before : "") + (L.q ? "&q=" + encodeURIComponent(L.q) : "") + (L.failed ? "&failed=1" : ""))
        .then(function (j) { L.rows = reset ? j.events : L.rows.concat(j.events); L.more = j.more; L.total = j.total; paintLogRows(); })
        .catch(function (e) { X.toast("log: " + e.message, true); }).then(function () { L.busy = false; });
    }
    function paintLogRows() {
      var w = $("lgRows"); if (!w) return;
      var L = A.log;
      $("lgMore").classList.toggle("hide", !L.more);
      $("lgTot").textContent = L.rows.length + " shown of " + L.total + " logged";
      if (!L.rows.length) { w.innerHTML = "<div class='row small muted'>Nothing logged" + (L.q || L.failed ? " matches" : " yet") + ".</div>"; return; }
      w.innerHTML = L.rows.map(function (ev) {
        var sent = ev.sent || {}, ext = (ev.channels || []).some(function (ch) { return ch !== "app"; });
        var res = Object.keys(sent).map(function (k) {
          var v = String(sent[k]), cls = /^(error|failed)/.test(v) ? "dn" : /^retry/.test(v) ? "wn" : /^sent|^shown/.test(v) ? "up" : "muted";
          return "<span class='" + cls + "'>" + esc(k) + ": " + esc(v) + "</span>";
        }).join(" · ");
        return "<div class='ev lg' data-seq='" + ev.seq + "'><div><b>" + esc(ev.name) + "</b> <span class='muted'>#" + ev.seq + " · " + X.fmtTime(ev.detected) + (ev.late ? " · LATE" : "") + "</span></div>" +
          "<div class='muted small'>" + esc(String(ev.text || "").split("\n").slice(1, 3).join(" · ")) + "</div><div class='small'>" + res + "</div>" +
          "<div class='small'>" + (ev.symbol && ev.bar_t ? "<a class='lnk' data-a='show'>Show on chart</a> " : "") + (ext ? "<a class='lnk' data-a='resend'>Re-send</a>" : "") + "</div></div>";
      }).join("");
      Array.prototype.forEach.call(w.querySelectorAll(".lg"), function (r) {
        var seq = +r.dataset.seq, ev = L.rows.filter(function (x) { return x.seq === seq; })[0];
        var sh = r.querySelector("[data-a=show]"), rs = r.querySelector("[data-a=resend]");
        if (sh) sh.onclick = function () { X.showAt(ev.symbol, ev.tf && ev.tf !== "M1" ? ev.tf : "M5", ev.bar_t); };
        if (rs) rs.onclick = function () {
          rs.textContent = "sending…";
          X.post("/api/alerts/resend", { seq: seq }).then(function (j) {
            X.toast("re-sent #" + seq + ": " + Object.keys(j.sent).map(function (k) { return k + " " + j.sent[k]; }).join(", "));
            loadLog(true);
          }).catch(function (e) { rs.textContent = "Re-send"; X.toast(e.message, true); });
        };
      });
    }

    // ---------------------------------------------------------------- channels (settings)
    function channels() {
      return Promise.all([X.api("/api/alerts/config"), whenMeta()]).then(function (r) {
        var cfg = A.cfg = r[0], t = cfg.telegram, m = cfg.email, w = cfg.webhook, q = cfg.quiet || {}, hb = cfg.heartbeat || {}, n = S().notify || {};
        var pc = cfg.pictures || {}, ps = cfg.picture_status || {};
        var ext = function (id, cur) { return ["telegram", "email", "webhook"].map(function (ch) { return "<label class='ck'><input type='checkbox' data-" + id + "='" + ch + "'" + ((cur || []).indexOf(ch) >= 0 ? " checked" : "") + "> " + ch + "</label>"; }).join(""); };
        var readExt = function (id) { return Array.prototype.filter.call(document.querySelectorAll("#mBody [data-" + id + "]"), function (x) { return x.checked; }).map(function (x) { return x.getAttribute("data-" + id); }); };
        modal("Alert channels", "<div class='form'>" +
          "<span>Times in messages</span><select id='cTz'>" + opt("MYT", "MYT", cfg.tz) + opt("UTC", "UTC", cfg.tz) + "</select>" +
          "<span>Check every</span><span><input id='cInt' type='number' min='5' value='" + cfg.interval_s + "' style='width:70px'> s <span class='muted small'>(live: every second)</span></span>" +
          "<span>Messages</span><span><label class='ck'><input type='checkbox' id='cLink'" + (cfg.link !== false ? " checked" : "") + "> a link to the chart at the bar</label>" +
            "<label class='ck'><input type='checkbox' id='cStop'" + (cfg.notify_stop !== false ? " checked" : "") + "> \"ChartLab stopped\" when it stops</label></span>" +
          "<b class='sh'>This page</b><span><label class='ck'><input type='checkbox' id='cDesk'" + (n.desktop ? " checked" : "") + "> desktop notification</label>" +
            "<label class='ck'><input type='checkbox' id='cSnd'" + (n.sound ? " checked" : "") + "> sound</label> <select id='cSndName'>" + A.meta.sounds.map(function (s) { return opt(s, s, n.soundName || "beep"); }).join("") + "</select>" +
            " <a class='lnk' id='cPlay'>▶</a> <label class='ck'><input type='checkbox' id='cRep'" + (n.repeat ? " checked" : "") + "> repeat until dismissed</label></span>" +
          "<b class='sh'>Telegram</b><span><label class='ck'><input type='checkbox' id='tOn'" + (t.enabled ? " checked" : "") + "> on</label></span>" +
          "<span>Bot token</span><input id='tTok' type='password' autocomplete='off' placeholder='" + (t.token_set ? "set " + esc(t.token_hint) + (t.token_from_env ? " (environment)" : "") + " · leave empty to keep" : "from @BotFather") + "'>" +
          "<span>Chat id</span><span><input id='tChat' value='" + esc(t.chat_id || "") + "' style='width:140px'> <button class='tb' id='tFind'>Find my chat id</button> <button class='tb' id='tTest'>Send test</button></span>" +
          "<span></span><span class='muted small'>Create a bot with @BotFather in Telegram, paste its token, send your bot any message, then Find my chat id.</span>" +
          "<b class='sh'>E-mail</b><span><label class='ck'><input type='checkbox' id='eOn'" + (m.enabled ? " checked" : "") + "> on</label></span>" +
          "<span>SMTP host / port</span><span><input id='eHost' value='" + esc(m.host || "") + "' placeholder='smtp.gmail.com' style='width:180px'> <input id='ePort' type='number' value='" + (m.port || 587) + "' style='width:70px'> " +
            "<select id='eSec'>" + ["starttls", "ssl", "none"].map(function (x) { return opt(x, x, m.security); }).join("") + "</select></span>" +
          "<span>User / password</span><span><input id='eUser' value='" + esc(m.user || "") + "' style='width:180px'> <input id='ePw' type='password' autocomplete='off' placeholder='" + (m.password_set ? "set · empty keeps it" : "app password") + "' style='width:150px'></span>" +
          "<span>From / to</span><span><input id='eFrom' value='" + esc(m.from || "") + "' placeholder='(the user)' style='width:180px'> <input id='eTo' value='" + esc(m.to || "") + "' style='width:180px'> <button class='tb' id='eTest'>Send test</button></span>" +
          "<span></span><span class='muted small'>Gmail: an App Password (Google account › Security › App passwords), smtp.gmail.com, 587, starttls.</span>" +
          "<b class='sh'>Webhook</b><span><label class='ck'><input type='checkbox' id='wOn'" + (w.enabled ? " checked" : "") + "> on</label></span>" +
          "<span>URL / format</span><span><input id='wUrl' value='" + esc(w.url || "") + "' placeholder='https://…' style='width:260px'> <select id='wFmt'>" +
            A.meta.webhook_formats.map(function (x) { return opt(x, x === "message" ? "message (the alert's message is the body)" : x, w.format); }).join("") + "</select> <button class='tb' id='wTest'>Send test</button></span>" +
          "<b class='sh'>Chart pictures</b><span><label class='ck'><input type='checkbox' id='pTg'" + (pc.telegram !== false ? " checked" : "") + "> Telegram</label>" +
            "<label class='ck'><input type='checkbox' id='pEm'" + (pc.email !== false ? " checked" : "") + "> e-mail</label>" +
            " <button class='tb' id='tTestP'>Telegram test + picture</button> <button class='tb' id='eTestP'>E-mail test + picture</button>" +
            "<br><span class='small' id='pSt' style='color:" + (ps.ok ? "var(--up)" : "var(--muted)") + "'>" + (ps.ok ?
              "on: " + esc(ps.name) + " draws the chart at the moment each alert fired (120 bars, the alert's level or zone marked)." :
              "off: " + esc(ps.why || "no browser found") + ". Messages go as text.") + "</span></span>" +
          "<b class='sh'>Quiet hours</b><span><label class='ck'><input type='checkbox' id='qOn'" + (q.enabled ? " checked" : "") + "> on</label>" + ext("q", q.channels) +
            " from <input id='qFrom' value='" + esc(q.from || "23:00") + "' style='width:56px'> to <input id='qTo' value='" + esc(q.to || "07:00") + "' style='width:56px'> <select id='qTz'>" + zoneOpts(q.tz || "MYT") + "</select>" +
            "<br><span class='muted small'>The page still shows and logs them.</span></span>" +
          "<b class='sh'>Heartbeat</b><span><label class='ck'><input type='checkbox' id='hOn'" + (hb.enabled ? " checked" : "") + "> \"ChartLab alive\" daily at</label>" +
            "<input id='hAt' value='" + esc(hb.at || "08:00") + "' style='width:56px'> <select id='hTz'>" + zoneOpts(hb.tz || "MYT") + "</select> on " + ext("h", hb.channels) + "</span>" +
          "<b class='sh'>Presets</b><span id='cPre'></span>" +
          "</div><p class='muted small'>Saved in workspace/alerts/config.json on this PC (git-ignored). The page never gets the token or password back. " +
          "A message that cannot be sent is kept (also over a restart) and tried again after " + A.meta.backoff_s.join(", ") + " s; " + A.meta.digest_min + " or more due at once on Telegram / e-mail go as one digest.</p>" +
          "<p><button class='tb on' id='cSave'>Save</button> <span id='cMsg'></span></p>");
        var presets = (cfg.presets || []).slice();
        function paintPresets() {
          $("cPre").innerHTML = presets.length ? presets.map(function (p, i) { return "<span class='ck'>" + esc(p.name) + " <a class='lnk' data-pd='" + i + "'>✕</a></span>"; }).join("") :
            "<span class='muted small'>none (save one from the alert dialog's message)</span>";
          Array.prototype.forEach.call(document.querySelectorAll("#cPre [data-pd]"), function (a) { a.onclick = function () { presets.splice(+a.dataset.pd, 1); paintPresets(); }; });
        }
        paintPresets();
        function body() {
          return { tz: val("cTz"), interval_s: +val("cInt") || 15, link: $("cLink").checked, notify_stop: $("cStop").checked,
            telegram: { enabled: $("tOn").checked, token: val("tTok"), chat_id: val("tChat") },
            email: { enabled: $("eOn").checked, host: val("eHost"), port: +val("ePort") || 587, security: val("eSec"), user: val("eUser"),
              password: val("ePw"), from: val("eFrom"), to: val("eTo") },
            webhook: { enabled: $("wOn").checked, url: val("wUrl"), format: val("wFmt") },
            pictures: { telegram: $("pTg").checked, email: $("pEm").checked },
            quiet: { enabled: $("qOn").checked, from: val("qFrom"), to: val("qTo"), tz: val("qTz"), channels: readExt("q") },
            heartbeat: { enabled: $("hOn").checked, at: val("hAt"), tz: val("hTz"), channels: readExt("h") },
            presets: presets };
        }
        function msg(tx, bad) { $("cMsg").textContent = tx; $("cMsg").style.color = bad ? "var(--down)" : "var(--up)"; }
        function save() {
          S().notify = { desktop: $("cDesk").checked, sound: $("cSnd").checked, soundName: val("cSndName"), repeat: $("cRep").checked }; X.scheduleSave();
          if (S().notify.desktop && "Notification" in window && Notification.permission === "default") Notification.requestPermission();
          return X.put("/api/alerts/config", body()).then(function (c2) { A.cfg = c2; $("tTok").value = ""; $("ePw").value = ""; return c2; });
        }
        $("cPlay").onclick = function () { play(val("cSndName")); };
        $("cSave").onclick = function () { save().then(function () { msg("saved"); }).catch(function (e) { msg(e.message, true); }); };
        [["tTest", "telegram"], ["eTest", "email"], ["wTest", "webhook"], ["tTestP", "telegram", 1], ["eTestP", "email", 1]].forEach(function (x) {
          $(x[0]).onclick = function () {
            msg(x[2] ? "drawing the picture and sending…" : "sending…");
            save().then(function () { return X.post("/api/alerts/test", { channel: x[1], picture: !!x[2] }); })
              .then(function (j) { msg(x[1] + ": " + (j.result || "test sent")); }).catch(function (e) { msg(e.message, true); });
          };
        });
        $("tFind").onclick = function () {
          save().then(function () { return X.post("/api/alerts/chats", {}); }).then(function (j) {
            if (!j.chats.length) { msg("no chats yet: send your bot a message in Telegram first", true); return; }
            $("tChat").value = j.chats[0].id; msg("chat: " + j.chats.map(function (ch) { return ch.name + " (" + ch.id + ")"; }).join(", ") + " · Save to keep it");
          }).catch(function (e) { msg(e.message, true); });
        };
      }).catch(function (e) { X.toast(e.message, true); });
    }

    // ---------------------------------------------------------------- the module
    return {
      start: function () {
        X.api("/api/alerts/config").then(function (c) { A.cfg = c; }).catch(function () { /* set later */ });
        whenMeta().catch(function () { /* asked again by the dialog */ });
        poll(); setTimeout(pollDistance, 1500);
      },
      refresh: refresh, dialog: dialog, channels: channels, paintSide: paintSide, paintLines: paintLines, attach: attach, onCross: onCross,
      shapes: shapes, menuItems: menuItems, drawingItems: drawingItems, play: play,
      list: function () { return A.list; },
      seq: function () { return A.seq; }, wantDistance: wantDistance, takeEvents: takeEvents, takeDistance: takeDistance,
      hello: function (j) { if (j.seq != null && A.seq != null && j.seq < A.seq) A.seq = j.seq; },
      followsDrawingOn: function (sym) { return A.list.some(function (a) { return a.drawing && a.symbol === sym; }); },
      openLog: openLog,
      debug: function () {
        return { alerts: A.list.map(function (a) { return { id: a.id, status: a.status, symbol: a.symbol, cond: a.cond, fired: a.fired, kind: a.geom.kind, scope: a.scope || null }; }),
          alertSeq: A.seq, alertEvents: A.events.length, cards: A.cards.map(function (x) { return { seq: x.ev.seq, n: x.n, ring: x.ring }; }), ringing: !!A.ring,
          dist: A.dist, tab: A.tab, log: A.log.rows.map(function (e) { return e.seq; }), drag: !!A.drag };
      }
    };
  }
  window.ChartLabAlerts = { install: install };
})();
