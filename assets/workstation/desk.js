/* ChartLab workstation: the desk (round 5 Phase 3, owner 2026-12-07).
 *
 * The parts of the top bar and the frame that make the page work like TradingView's:
 *   - the timeframe box: type 90, 4h, 2d, 3w, 3mn, 1y or an MT5 name; every timeframe grouped, with a star to put it on
 *     the top bar (favourite timeframes); recent custom timeframes; a digit typed on a chart opens it;
 *   - symbol search as you type (a letter typed on a chart opens it), recent symbols first;
 *   - the date-range bar (1D 5D 1M 3M 6M YTD 1Y 5Y All) in the status bar;
 *   - the countdown to the bar's close on live charts;
 *   - the data window (side panel "Data"): the bar and every indicator value under the crosshair;
 *   - Focus mode (Shift+F; Esc leaves): only the charts, the top bar slides in from a thin strip at the top; full screen
 *     only when the settings say so (off by default, owner Q10).
 * The pure parts (parsing, bar ends, ranges, search) are in core.js and tested in Node. This file only paints and wires;
 * app.js hands it what it needs (install(ctx)) and calls back into it.
 */
(function (root) {
  "use strict";

  function install(X) {
    var C = X.C, $ = X.$, el = X.el, esc = X.esc;
    var D = {};
    var FAV_DEFAULT = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"];

    // ---------------------------------------------------------------- timeframes
    /** Whether `sym` can show `tf`: one of its listed timeframes, or any multiple of a unit it has a source file for. */
    function allowed(sym, tf) {
      var s = X.SYMS[sym], c = C.tfCanonical(tf); if (!s || !c) return false;
      if (s.timeframes.indexOf(c) >= 0) return true;
      var p = C.tfSplit(c); return !!(p && (s.units || []).indexOf(p[0]) >= 0);
    }
    D.allowed = allowed;
    function listed(tf) { return X.GROUPS().some(function (g) { return g[1].indexOf(tf) >= 0; }); }
    function bySeconds(a, b) { return C.tfSeconds(a) - C.tfSeconds(b); }
    D.favs = function () { var S = X.S(); return Array.isArray(S.tfFav) ? S.tfFav : FAV_DEFAULT.slice(); };
    D.isFav = function (tf) { return D.favs().indexOf(tf) >= 0; };
    D.toggleFav = function (tf) {
      var S = X.S(), f = D.favs().slice(), i = f.indexOf(tf);
      if (i >= 0) f.splice(i, 1); else f.push(tf);
      S.tfFav = f.sort(bySeconds); X.scheduleSave(); X.paintHeader();
      return i < 0;
    };
    /** Pick a timeframe for the active chart; a custom one goes to the recent list (8 kept). */
    D.pickTF = function (tf) {
      var c = X.activeCell(), S = X.S(); tf = C.tfCanonical(tf);
      if (!c || !tf) return false;
      if (!allowed(c.cfg.symbol, tf)) { X.toast(c.cfg.symbol + " has no " + tf, true); return false; }
      if (!listed(tf)) {
        var r = (S.tfRecent || []).filter(function (x) { return x !== tf; }); r.unshift(tf); S.tfRecent = r.slice(0, 8);
      }
      X.hidePop(); c.setTF(tf);
      return true;
    };
    /** The top bar's timeframe buttons: the favourites (by length), and the current one when it is not a favourite.
     *  On H4 (2026-12-13) the H4 button carries the day it is cut on and a selector beside it switches between FTMO's
     *  own H4 and the other brokers' (``H4@UTC`` ...): the display clock does not change. */
    D.paintTfBar = function (c) {
      var q = $("tfQuick"); q.innerHTML = "";
      var cur = c.cfg.tf, v = C.tfVariant(cur), onH4 = v[0] === C.TF_VARIANT_BASE;
      var list = D.favs().filter(function (tf) { return allowed(c.cfg.symbol, tf); });
      if (list.indexOf(cur) < 0 && !(onH4 && list.indexOf(C.TF_VARIANT_BASE) >= 0)) list = list.concat([cur]);
      list.sort(bySeconds).forEach(function (tf) {
        var mine = tf === cur || (onH4 && tf === C.TF_VARIANT_BASE && list.indexOf(cur) < 0);
        var b = el("button", "tb" + (mine ? " on" : "") + (D.isFav(tf) ? "" : " nf"), esc(mine ? cur : tf));
        b.title = C.tfLabel(mine ? cur : tf) + (D.isFav(tf) ? "" : " (not a favourite: ☆ in the timeframe menu)");
        b.dataset.tf = tf; b.onclick = function () { D.pickTF(tf); }; q.appendChild(b);
        if (mine && onH4) q.appendChild(h4DaySelect(c, cur));
      });
    };
    /** The H4 day selector: FTMO (17:00 New York, MT5's own H4) or another broker's / provider's day. */
    function h4DaySelect(c, cur) {
      var s = el("select", "h4day", ""), base = C.TF_VARIANT_BASE;
      s.id = "h4Day";
      s.title = "Which day the H4 bars are cut on (the time axis stays " + (X.S().tz || "MYT") + ")";
      var opts = [[base, "FTMO (17:00 NY)", "FTMO's own H4: the day starts 17:00 New York (MT5)"]].concat(Object.keys(C.TF_VARIANTS).map(function (k) {
        return [base + "@" + k, C.TF_VARIANTS[k].menu, C.TF_VARIANTS[k].name]; }));
      opts.forEach(function (o) {
        var x = document.createElement("option"); x.value = o[0]; x.textContent = o[1]; x.title = o[2];
        if (o[0] === cur) x.selected = true; s.appendChild(x);
      });
      s.onchange = function () { D.pickTF(s.value); };
      return s;
    }
    /** A minutes / hours period that does not divide the day: its last bar of each day is shorter (bins restart at
     *  server midnight, as MT5's do). */
    function shortNote(tf) {
      var p = C.tfSplit(tf), m = p && (p[0] === "M" ? p[1] : p[0] === "H" ? p[1] * 60 : 0);
      return m && 1440 % m ? " · the last bar of each day is " + C.tfLabel("M" + (1440 % m)) : "";
    }
    D.shortNote = shortNote;
    function tfButton(tf, cur) {
      return "<span class='tfb'><button class='tb" + (tf === cur ? " on" : "") + "' data-tf='" + esc(tf) + "' title='" + esc(C.tfLabel(tf)) + "'>" +
        esc(tf) + "</button><a class='star" + (D.isFav(tf) ? " on" : "") + "' data-fav='" + esc(tf) + "' title='Favourite: on the top bar'>" +
        (D.isFav(tf) ? "★" : "☆") + "</a></span>";
    }
    function bindTf(w) {
      Array.prototype.forEach.call(w.querySelectorAll("button[data-tf]"), function (b) { b.onclick = function () { D.pickTF(b.dataset.tf); }; });
      Array.prototype.forEach.call(w.querySelectorAll("a[data-fav]"), function (a) {
        a.onclick = function (e) { e.stopPropagation(); var on = D.toggleFav(a.dataset.fav); a.textContent = on ? "★" : "☆"; a.classList.toggle("on", on); };
      });
    }
    /** The timeframe menu: a box to type any timeframe in, the recent custom ones, then every group. */
    D.tfMenu = function (anchor, typed) {
      var c = X.activeCell(); if (!c) return;
      var r = anchor.getBoundingClientRect(), sym = c.cfg.symbol, items = [];
      items.push({ html: "<div class='tfsearch'><input id='tfIn' spellcheck='false' autocomplete='off' placeholder='Type: 90, 4h, 2d, 3w, 3mn, 1y'>" +
        "<div id='tfHits'></div></div>", bind: function (w) {
          var inp = w.querySelector("#tfIn"), hits = w.querySelector("#tfHits"), first = null;
          function show() {
            var all = C.tfParse(inp.value), ok = all.filter(function (tf) { return allowed(sym, tf); });
            first = ok[0] || null;
            hits.innerHTML = !inp.value.trim() ? "" : ok.length ? ok.slice(0, 6).map(function (tf, k) {
              return "<div class='hit" + (k === 0 ? " on" : "") + "' data-tf='" + esc(tf) + "'><b>" + esc(tf) + "</b> <span class='muted'>" + esc(C.tfLabel(tf)) +
                shortNote(tf) + "</span></div>"; }).join("")
              : "<div class='hit none muted'>" + (all.length ? esc(sym) + " has no " + esc(all[0]) : "not a timeframe (e.g. 90, 4h, 2d, 3w, 3mn, 1y)") + "</div>";
            Array.prototype.forEach.call(hits.querySelectorAll(".hit[data-tf]"), function (h) { h.onclick = function () { D.pickTF(h.dataset.tf); }; });
          }
          inp.oninput = show;
          inp.onkeydown = function (e) {
            if (e.key === "Enter") { if (first) D.pickTF(first); e.preventDefault(); }
            else if (e.key === "Escape") { X.hidePop(); e.preventDefault(); }
            e.stopPropagation();
          };
          if (typed) inp.value = typed;
          setTimeout(function () { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); show(); }, 0);
        } });
      var rec = (X.S().tfRecent || []).filter(function (tf) { return allowed(sym, tf); });
      if (rec.length) items.push({ html: "<div class='hd'>Recent</div><div class='tfrow'>" + rec.map(function (tf) { return tfButton(tf, c.cfg.tf); }).join("") + "</div>", bind: bindTf });
      X.GROUPS().forEach(function (g) {
        var list = g[1].filter(function (tf) { return allowed(sym, tf); }); if (!list.length) return;
        items.push({ html: "<div class='hd'>" + esc(g[0]) + "</div><div class='tfrow'>" + list.map(function (tf) { return tfButton(tf, c.cfg.tf); }).join("") + "</div>", bind: bindTf });
      });
      X.popup(r.left, r.bottom + 4, items);
    };

    // ---------------------------------------------------------------- symbol search
    var SY = { hits: [], k: 0 };
    function symDrop() { return $("symDrop"); }
    function paintSym() {
      var inp = $("symIn"), S = X.S(), q = inp.value;
      SY.hits = C.symbolSearch(X.SYMLIST(), q, S.symRecent || [], 40); SY.k = Math.min(SY.k, Math.max(0, SY.hits.length - 1));
      var d = symDrop(), r = inp.getBoundingClientRect();
      d.style.left = r.left + "px"; d.style.top = (r.bottom + 2) + "px";
      d.innerHTML = SY.hits.length ? SY.hits.map(function (s, k) {
        var rec = (S.symRecent || []).indexOf(s.symbol) >= 0;
        return "<div class='hit" + (k === SY.k ? " on" : "") + "' data-s='" + esc(s.symbol) + "'><b>" + esc(s.symbol) + "</b>" +
          "<span class='muted small'>" + (s.desc ? esc(s.desc) + " · " : "") + (s.group ? esc(s.group) + " · " : "") + (s.digits != null ? s.digits + " digits" : "") + (rec ? " · recent" : "") + "</span></div>";
      }).join("") : "<div class='hit none muted'>no symbol matches " + esc(q) + "</div>";
      d.classList.remove("hide");
      Array.prototype.forEach.call(d.querySelectorAll(".hit[data-s]"), function (h) {
        h.onmousedown = function (e) { e.preventDefault(); D.pickSymbol(h.dataset.s); };
      });
      var on = d.querySelector(".hit.on"); if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest" });
    }
    D.pickSymbol = function (sym) {
      var S = X.S(); sym = String(sym || "").toUpperCase();
      if (!X.SYMS[sym]) { X.toast("unknown symbol " + sym, true); return; }
      var r = (S.symRecent || []).filter(function (x) { return x !== sym; }); r.unshift(sym); S.symRecent = r.slice(0, 8);
      symDrop().classList.add("hide"); $("symIn").blur();
      X.pickSymbol(sym);
    };
    /** Open the symbol search, optionally with a first letter typed on a chart. */
    D.openSymbol = function (typed) {
      var inp = $("symIn"); inp.value = typed || ""; inp.focus();
      if (!typed) inp.select();
      SY.k = 0; paintSym();
    };
    function bindSymbol() {
      var inp = $("symIn");
      inp.removeAttribute("list");
      inp.onfocus = function () { SY.k = 0; inp.select(); paintSym(); };
      inp.oninput = function () { SY.k = 0; paintSym(); };
      inp.onblur = function () { setTimeout(function () { symDrop().classList.add("hide"); X.paintHeader(); }, 120); };
      inp.onkeydown = function (e) {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { SY.k = Math.max(0, Math.min(SY.hits.length - 1, SY.k + (e.key === "ArrowDown" ? 1 : -1))); paintSym(); e.preventDefault(); }
        else if (e.key === "Enter") { var s = SY.hits[SY.k]; D.pickSymbol(s ? s.symbol : inp.value); e.preventDefault(); }
        else if (e.key === "Escape") { symDrop().classList.add("hide"); inp.blur(); e.preventDefault(); }
        e.stopPropagation();
      };
      inp.onchange = null;
    }

    // ---------------------------------------------------------------- date ranges
    /** TradingView's range buttons: the timeframe that shows the span in a few hundred bars, then that span back from
     *  the newest bar. "All" starts at the symbol's first clean bar (pre-clean when it is shown). */
    D.applyRange = function (key) {
      var c = X.activeCell(); if (!c) return null;
      if (X.replaying()) { X.toast("Leave replay to use the date range", true); return null; }
      var r0 = C.rangeFor(key, 0); if (!r0) return null;
      var tf = allowed(c.cfg.symbol, r0.tf) ? r0.tf : c.cfg.tf, s = X.SYMS[c.cfg.symbol] || {}, S = X.S();
      c.cfg.tf = tf;
      X.scheduleSave(); X.paintHeader();
      // the span ends where the new timeframe's data does: the close of its newest bar (a D1 chart's newest bar can be
      // a day older than the H1 chart's), never after now; so it is measured once that chart is loaded
      return c.load(null).then(function () {
        var n = c.B.t.length; if (!n || c.cfg.tf !== tf) return;
        var t0 = c.B.t[n - 1], last = Math.min(Math.floor(Date.now() / 1000), C.barEnd(t0, tf) || t0 + C.tfSeconds(tf));
        var r = C.rangeFor(key, last);
        var from = r.from != null ? r.from : ((S.preClean && s.pre_clean_from) || s.clean_from || c.B.t[0]);
        c.showRange(from, last + 3 * Math.min(C.tfSeconds(tf), 86400));
        D.lastRange = { key: key, tf: tf, from: from, to: last };
      });
    };
    function buildRangeBar() {
      var b = $("rangeBar"); if (!b) return;
      b.innerHTML = C.RANGES.map(function (r) { return "<button class='tb' data-r='" + r[0] + "' title='The last " + r[0] + " on " + r[2] + "'>" + r[0] + "</button>"; }).join("");
      Array.prototype.forEach.call(b.querySelectorAll("button"), function (x) { x.onclick = function () { D.applyRange(x.dataset.r); }; });
    }

    // ---------------------------------------------------------------- countdown
    /** The time left in the active chart's newest bar, while it follows the live layer. */
    function cellCountdown(c, now) {
      if (!c || !c.isLive() || !c.B.t.length) return null;
      var e = C.barEnd(c.B.t[c.B.t.length - 1], c.cfg.tf);
      return e != null && e > now && e - now <= C.tfSeconds(c.cfg.tf) * 1.2 ? { tf: c.cfg.tf, left: e - now, text: C.fmtCountdown(e - now) } : null;
    }
    /** Under the last-price label on the price axis (as TradingView), on every live chart; and in the status bar. */
    function paintCellCountdown(c, cd) {
      var S = X.S(), e = c.cdEl;
      if (!e) { e = c.cdEl = el("div", "cdown hide", ""); c.root.appendChild(e); }
      var n = c.B.t.length, y = cd && S.show.countdown !== false && n ? c.series.priceToCoordinate(c.B.c[n - 1]) : null;
      if (y == null || !isFinite(y)) { e.classList.add("hide"); return; }
      var side = S.look.scaleSide === "left" ? "left" : "right", w = 0;
      try { w = c.chart.priceScale(side).width(); } catch (x) { w = 0; }
      e.style.top = Math.round(y + 10) + "px"; e.style.left = side === "left" ? "0px" : "auto"; e.style.right = side === "right" ? "0px" : "auto";
      e.style.width = (w || 64) + "px";
      e.style.background = c.B.c[n - 1] >= c.B.o[n - 1] ? S.look.up : S.look.down;
      e.textContent = cd.text; e.title = "Time left in the forming " + C.tfLabel(cd.tf) + " bar";
      e.classList.remove("hide");
    }
    D.countdown = function (now) {
      var a = X.activeCell(), out = null;
      now = now != null ? now : Date.now() / 1000;
      X.cells().forEach(function (c) { var cd = cellCountdown(c, now); if (c === a) out = cd; paintCellCountdown(c, cd); });
      var b = $("stCount");
      if (b) {
        b.classList.toggle("hide", !out || X.S().show.countdown === false);
        if (out) { b.textContent = "⏱ " + out.tf + " " + out.text; b.title = "Time left in the forming " + C.tfLabel(out.tf) + " bar" + (C.tfVariant(out.tf)[1] ? "" : " (FTMO server clock)"); }
      }
      return out;
    };

    // ---------------------------------------------------------------- data window
    /** The bar at index `i` of chart `c` (the newest when null) and every indicator value there, in the side panel. */
    D.dataWindow = function (c, i) {
      var w = $("sideData"), S = X.S(); if (!w || !c || !S.sideOpen || S.side !== "data") return;
      var B = c.B, n = B.t.length, sym = c.cfg.symbol; if (i == null || i < 0 || i >= n) i = n - 1;
      if (i < 0) { w.innerHTML = "<div class='row muted'>No bars.</div>"; return; }
      var s = X.SYMS[sym] || {}, pip = s.pip || Math.pow(10, -(s.digits || 5) + 1), prev = i > 0 ? B.c[i - 1] : null;
      var ch = prev != null ? B.c[i] - prev : B.c[i] - B.o[i], pc = (prev != null ? prev : B.o[i]) ? ch / (prev != null ? prev : B.o[i]) * 100 : 0;
      function row(k, v, cls) { return "<tr><td>" + esc(k) + "</td><td class='" + (cls || "") + "'>" + v + "</td></tr>"; }
      var cls = B.c[i] >= B.o[i] ? "up" : "dn", end = C.barEnd(B.t[i], c.cfg.tf);
      var h = "<table class='dw'>" + row("Symbol", "<b>" + esc(sym) + "</b> " + esc(c.cfg.tf) + " <span class='muted'>" + esc(C.tfLabel(c.cfg.tf)) + "</span>") +
        row("Opens", esc(X.fmtTime(B.t[i])) + " " + esc(S.tz)) + (end != null ? row("Closes", esc(X.fmtTime(end)) + " " + esc(S.tz)) : "") +
        row("Open", X.fmtP(B.o[i], sym), cls) + row("High", X.fmtP(B.h[i], sym), cls) + row("Low", X.fmtP(B.l[i], sym), cls) + row("Close", X.fmtP(B.c[i], sym), cls) +
        row("Change", (ch >= 0 ? "+" : "") + X.fmtP(ch, sym) + " (" + (ch >= 0 ? "+" : "") + pc.toFixed(2) + "%)", ch >= 0 ? "up" : "dn") +
        row("Range", ((B.h[i] - B.l[i]) / pip).toFixed(1) + " pips") + row("Body", ((B.c[i] - B.o[i]) / pip).toFixed(1) + " pips") +
        row("Tick volume", B.v && B.v[i] != null ? Number(B.v[i]).toLocaleString() : "—") +
        row("Bar", (i + 1).toLocaleString() + " of " + n.toLocaleString() + " loaded" + (c.liveForm != null && i === n - 1 && B.t[i] === c.liveForm ? " · forming" : ""));
      (c.indSeries || []).forEach(function (o) {
        var p = o.ind.params, args = Object.keys(p).map(function (k) { return p[k]; }).join(" ");
        h += "<tr class='ih'><td colspan='2'>" + esc(o.def.name + " " + args) + (o.ind.on ? "" : " <span class='muted'>(hidden)</span>") + "</td></tr>";
        o.outs.forEach(function (s) {
          var v = s.values[i];
          h += row(s.key || o.def.name, v === null || v === undefined || !isFinite(v) ? "—" : (o.def.digits != null ? Number(v).toFixed(o.def.digits) : X.fmtP(v, sym)));
        });
      });
      w.innerHTML = h + "</table><div class='row small muted'>Under the crosshair; the newest bar when the cursor is off the chart. FTMO BID.</div>";
    };

    // ---------------------------------------------------------------- focus mode
    D.focused = function () { return document.body.classList.contains("focus"); };
    D.focus = function (on) {
      if (on === undefined) on = !D.focused();
      document.body.classList.toggle("focus", !!on); document.body.classList.remove("peek");
      var full = !!X.S().look.focusFull;
      try {
        if (on && full && document.documentElement.requestFullscreen && !document.fullscreenElement) document.documentElement.requestFullscreen().catch(function () { /* refused */ });
        if (!on && document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(function () { /* gone */ });
      } catch (e) { /* no full screen here */ }
      var b = $("btnFocus"); if (b) b.classList.toggle("on", !!on);
      var S = X.S(); if (!!S.focus !== !!on) { S.focus = !!on; X.scheduleSave(); }      // each window remembers it
      if (on) X.toast("Focus: only the charts. Move to the top edge for the bar; Esc or Shift+F leaves.");
      X.relayout();
      return !!on;
    };
    function bindFocus() {
      var hot = $("focusHot"), top = $("top");
      if (hot) hot.onmouseenter = function () { if (D.focused()) document.body.classList.add("peek"); };
      if (top) top.onmouseleave = function (e) {
        if (!D.focused()) return;
        var to = e.relatedTarget; if (to && ($("pop").contains(to) || (symDrop() && symDrop().contains(to)))) return;
        if (document.activeElement === $("symIn")) return;
        document.body.classList.remove("peek");
      };
      var b = $("btnFocus"); if (b) b.onclick = function () { D.focus(); };
      document.addEventListener("fullscreenchange", function () { if (!document.fullscreenElement && D.focused() && X.S().look.focusFull) D.focus(false); });
    }

    // ---------------------------------------------------------------- keys typed on a chart
    /** A digit opens the timeframe box, a letter the symbol search (TradingView); returns true when it took the key. */
    D.onKey = function (e) {
      var k = e.key, mod = e.ctrlKey || e.metaKey || e.altKey;
      if (k === "Escape" && D.focused()) { D.focus(false); return true; }
      if (mod) return false;
      if (e.shiftKey && (k === "F" || k === "f")) { D.focus(); return true; }
      if (e.shiftKey) return false;
      if (/^[0-9]$/.test(k)) { D.tfMenu($("tfMore"), k); return true; }
      if (/^[a-zA-Z]$/.test(k)) { D.openSymbol(k.toUpperCase()); return true; }
      return false;
    };

    D.start = function () {
      bindSymbol(); buildRangeBar(); bindFocus();
      if (X.S().focus) D.focus(true);
      setInterval(function () { D.countdown(); }, 1000);
    };
    return D;
  }

  root.ChartLabDesk = { install: install };
})(typeof window !== "undefined" ? window : this);
