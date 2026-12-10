/* ChartLab workstation: the watchlist (round 5 Phase 4, owner 2026-12-07; docs/ROUND5_PLAN.md §4.1).
 *
 * Your lists (workspace/watchlists.json through /api/watchlists): several named lists, sections, your order.
 * "+" searches every symbol FTMO offers (/api/catalog, grouped by FTMO's folders, recent picks first). A row is removed
 * with its ✕, the Delete key or a right-click; rows are dragged to reorder; ↑ / ↓ walk the list and switch the active
 * chart. Columns: last, change, change %, and the live spread in live mode. State: ● live, ○ not live, ⚠ not in
 * priceData (no chart: FTMO prices come from priceData only), ⬇ being added to priceData (with its step), ⊘ priceData
 * holds it but FTMO no longer lists it.
 * Adding (round 5 Phase 5): a ⚠ symbol's card has "Add to priceData". It asks priceData's own add job
 * (POST /api/pricedata/add); its progress comes from /api/pricedata/additions, every 3 s while a request is active. A
 * row kept under FTMO's name takes priceData's once priceData holds it (US100.CASH -> US100).
 * Round 7 (owner 2026-12-10: "no progress no ntg showing if running or what"): the card first asks priceData whether
 * its job can add the symbol (/api/pricedata/check: the reason in a red box, no button, when it cannot; the "+" search
 * marks those ⊘); once asked, it shows every step (✓ done, the running one with its time and the expected time, the
 * ones to come), the job's last log lines, why it waits, "Start again" when nothing runs it
 * (/api/pricedata/progress, /api/pricedata/start); the status bar shows "⬇ Adding SYM · step · N min" (click: the card).
 * Saving: kept in this browser until the server confirms (as the drawings), a stale write is refused (409).
 * The server keeps priceData's live set = this list + open charts + active alerts (watchlists.py).
 */
(function () {
  "use strict";
  var BACKUP = "chartlab.ws.watch";

  function install(X) {
    var C = X.C, $ = X.$, esc = X.esc;
    var W = { doc: null, rev: "0", cat: {}, catList: [], catInfo: null, quotes: {}, sel: null, focus: false,
              timer: null, qt: null, saving: false, again: false, drag: null, recent: [] };
    try { W.recent = JSON.parse(localStorage.getItem(BACKUP + ".recent") || "[]") || []; } catch (e) { W.recent = []; }

    // ---------------------------------------------------------------- the document
    function list(name) {
      var d = W.doc; if (!d) return null;
      name = name || d.active;
      for (var i = 0; i < d.lists.length; i++) if (d.lists[i].name === name) return d.lists[i];
      return d.lists[0];
    }
    function rows() { var l = list(); return l ? l.rows : []; }
    /** The symbols of the active list, in order (sections left out). */
    W.symbols = function () { return rows().filter(function (r) { return r.symbol; }).map(function (r) { return r.symbol; }); };
    /** The names of every list (a watchlist alert picks one). */
    W.listNames = function () { return W.doc ? W.doc.lists.map(function (l) { return l.name; }) : []; };
    function held(sym) { return !!X.SYMS[sym]; }
    /** Rows shown: a collapsed section hides the symbols under it. */
    function shown() {
      var out = [], hide = false;
      rows().forEach(function (r, i) {
        if (r.section) { hide = !!r.collapsed; out.push(i); }
        else if (!hide) out.push(i);
      });
      return out;
    }

    function backup() { try { localStorage.setItem(BACKUP, JSON.stringify({ doc: W.doc, base: W.rev, t: Date.now() })); } catch (e) { /* private */ } }
    function readBackup() { try { return JSON.parse(localStorage.getItem(BACKUP) || "null"); } catch (e) { return null; } }
    function dropBackup(t) { var b = readBackup(); if (b && b.t <= t) try { localStorage.removeItem(BACKUP); } catch (e) { /* private */ } }

    /** A change: painted at once, kept in this browser, written 0.4 s later (one write in flight at a time). */
    function changed() {
      backup(); X.saveState("watch", "pending");
      clearTimeout(W.timer); W.timer = setTimeout(save, 400);
      W.paint(); W.quoteTick(true);
    }
    function save(keepalive) {
      clearTimeout(W.timer); W.timer = null;
      if (W.saving) { W.again = true; return Promise.resolve(); }
      var b = readBackup(); if (!b) { X.saveState("watch", "ok"); return Promise.resolve(); }
      W.saving = true;
      return X.put("/api/watchlists", { doc: b.doc, base: b.base }, keepalive).then(function (j) {
        W.rev = j.rev; dropBackup(b.t);
        var nb = readBackup(); if (nb) { nb.base = j.rev; try { localStorage.setItem(BACKUP, JSON.stringify(nb)); } catch (e) { /* private */ } }
        X.saveState("watch", nb ? "pending" : "ok");
        X.broadcast({ type: "watch", rev: j.rev });
      }).catch(function (e) {
        if (e.status === 409 && e.body && e.body.doc) {          // changed in another window: theirs wins, shown
          W.doc = e.body.doc; W.rev = e.body.rev; dropBackup(Date.now()); X.saveState("watch", "ok"); W.paint();
          X.toast("The watchlist was changed in another window: showing that version", true);
        } else X.saveState("watch", "failed", "watchlist: " + X.saveWhy(e), function () { return save(false); });
      }).then(function () { W.saving = false; if (W.again) { W.again = false; save(false); } });
    }
    W.flush = function (keepalive) { if (W.timer) save(keepalive); };

    /** Boot: the lists (a change this browser never got confirmed is sent again) and the catalogue. */
    W.load = function () {
      return Promise.all([X.api("/api/watchlists"), X.api("/api/catalog").catch(function () { return null; })]).then(function (r) {
        W.doc = r[0].doc; W.rev = r[0].rev;
        var b = readBackup();
        if (b && b.doc && b.base === W.rev) { W.doc = b.doc; X.saveState("watch", "pending"); save(false); }
        else if (b) dropBackup(Date.now());
        if (r[1]) setCatalog(r[1]);
        W.paint();
        W.pollAdds();                                  // what priceData is adding (and whether it can)
      });
    };
    W.reload = function () {
      return X.api("/api/watchlists").then(function (j) { if (!W.timer && !W.saving) { W.doc = j.doc; W.rev = j.rev; W.paint(); W.quoteTick(true); } });
    };
    function setCatalog(j) {
      W.cat = {}; W.catList = j.symbols || []; W.catInfo = j.catalog; W.toPd = {};
      W.catList.forEach(function (r) {
        W.cat[r.symbol] = r;
        if (r.held && r.broker && String(r.broker).toUpperCase() !== r.symbol) W.toPd[String(r.broker).toUpperCase()] = r.symbol;
        var s = X.SYMS[r.symbol];                    // categories and descriptions for the top symbol search too
        if (s) { s.group = r.group; if (r.desc && !s.desc) s.desc = r.desc; s.offered = r.offered; }
      });
      fixRows();
    }
    /** A row kept under FTMO's name (put in a list before priceData held it) takes priceData's name once priceData
     *  holds it (US100.CASH -> US100); a symbol then twice in one list keeps its first place. */
    function fixRows() {
      if (!W.doc) return false;
      var hit = false;
      W.doc.lists.forEach(function (l) {
        var seen = {};
        l.rows = l.rows.filter(function (r) {
          if (!r.symbol) return true;
          var pdn = W.toPd[r.symbol];
          if (pdn && held(pdn)) { r.symbol = pdn; hit = true; }
          if (seen[r.symbol]) { hit = true; return false; }
          seen[r.symbol] = 1; return true;
        });
      });
      if (hit) { if (W.sel != null && W.sel >= rows().length) W.sel = null; changed(); }
      return hit;
    }
    W.refreshCatalog = function () { return X.api("/api/catalog").then(function (j) { setCatalog(j); W.paint(); }); };

    // ---------------------------------------------------------------- editing
    function addSymbol(sym, at) {
      sym = String(sym || "").toUpperCase(); var l = list(); if (!l || !sym) return false;
      if (l.rows.some(function (r) { return r.symbol === sym; })) { X.toast(sym + " is already in " + l.name); return false; }
      var i = at != null ? at : (W.sel != null && W.sel < l.rows.length ? W.sel + 1 : l.rows.length);
      l.rows.splice(i, 0, { symbol: sym }); W.sel = i;
      W.recent = [sym].concat(W.recent.filter(function (x) { return x !== sym; })).slice(0, 12);
      try { localStorage.setItem(BACKUP + ".recent", JSON.stringify(W.recent)); } catch (e) { /* private */ }
      changed(); return true;
    }
    W.add = addSymbol;
    function removeAt(i) {
      var l = list(); if (!l || !l.rows[i]) return;
      l.rows.splice(i, 1);
      if (W.sel != null) W.sel = l.rows.length ? Math.min(W.sel, l.rows.length - 1) : null;
      changed();
    }
    W.remove = function (sym) { var i = rows().map(function (r) { return r.symbol; }).indexOf(String(sym).toUpperCase()); if (i >= 0) removeAt(i); };
    function move(from, to) {
      var l = list(); if (!l || from === to || from == null || to == null) return;
      var r = l.rows.splice(from, 1)[0]; if (to > from) to--;
      l.rows.splice(Math.max(0, Math.min(to, l.rows.length)), 0, r); W.sel = l.rows.indexOf(r); changed();
    }
    W.move = move;
    function ask(title, value, done) {
      X.modal(title, "<input id='wlAsk' style='width:100%' maxlength='40' value='" + esc(value || "") + "'>" +
        "<div class='row' style='margin-top:10px'><button id='wlOk' class='primary'>OK</button></div>");
      var i = $("wlAsk"); i.focus(); i.select();
      var go = function () { var v = i.value.trim(); if (!v) return; X.closeModal(); done(v); };
      $("wlOk").onclick = go;
      i.onkeydown = function (e) { if (e.key === "Enter") go(); else if (e.key === "Escape") X.closeModal(); e.stopPropagation(); };
    }
    function nameFree(n) { return !W.doc.lists.some(function (l) { return l.name.toLowerCase() === n.toLowerCase(); }); }
    W.newList = function (name) {
      var mk = function (n) {
        if (!nameFree(n)) { X.toast("a list called " + n + " exists", true); return; }
        W.doc.lists.push({ name: n, rows: [] }); W.doc.active = n; W.sel = null; changed();
      };
      if (name) mk(name); else ask("New watchlist", "", mk);
    };
    W.useList = function (name) { if (list(name) && list(name).name === name) { W.doc.active = name; W.sel = null; changed(); } };
    function renameList() {
      var l = list(); ask("Rename watchlist", l.name, function (n) {
        if (n !== l.name && !nameFree(n)) { X.toast("a list called " + n + " exists", true); return; }
        l.name = n; W.doc.active = n; changed();
      });
    }
    function deleteList() {
      if (W.doc.lists.length < 2) { X.toast("the last list stays (it can be emptied)", true); return; }
      var l = list(); if (!window.confirm("Delete the watchlist " + l.name + " (" + W.symbols().length + " symbols)?")) return;
      W.doc.lists.splice(W.doc.lists.indexOf(l), 1); W.doc.active = W.doc.lists[0].name; W.sel = null; changed();
    }
    function addSection(at) {
      ask("New section", "", function (n) {
        var l = list(), i = at != null ? at : (W.sel != null ? W.sel : l.rows.length);
        l.rows.splice(i, 0, { section: n }); W.sel = i; changed();
      });
    }
    function renameSection(i) { var r = rows()[i]; ask("Rename section", r.section, function (n) { r.section = n; changed(); }); }

    // ---------------------------------------------------------------- painting
    function state(sym) {
      var c = W.cat[sym], q = W.quotes[sym], a = addActive(sym), r, cp;
      if (!held(sym)) {
        if (a) return { k: "adding", dot: "⬇", label: a.label || a.state,
                        t: sym + " is being added to priceData: " + (a.label || a.state) + (a.why ? " - " + a.why : "") };
        r = addReq(sym);
        return { k: "missing", dot: "⚠", t: sym + " is not in priceData: no chart until it is added" +
                 (c && c.cannot_add ? " (priceData's job cannot add it: " + c.cannot_add + ")" : "") +
                 (r && r.state === "failed" ? " (the last try failed: " + (r.why || "see its report") + ")" : "") };
      }
      cp = (X.SYMS[sym] || {}).costs_pending ? " · no FTMO cost model yet (its costs wait for review)" : "";
      if (c && c.offered === false) return { k: "gone", dot: "⊘", t: "FTMO no longer lists " + sym + " (priceData keeps its bars)" + cp };
      if (X.live() && q && q.live) return { k: "live", dot: "●", t: "live" + cp };
      return { k: "off", dot: "○", t: (X.live() ? "not live yet" : "priceData's last complete bar (start with --live for real time)") + cp };
    }
    function rowHtml(r, i) {
      var cur = X.activeCell(), sel = W.sel === i ? " sel" : "";
      if (r.section) {
        return "<div class='wsec" + sel + "' draggable='true' data-i='" + i + "'><span class='tw'>" + (r.collapsed ? "▸" : "▾") + "</span>" + esc(r.section) +
          "<a class='x' title='Remove the section (its symbols stay)'>✕</a></div>";
      }
      var s = r.symbol, st = state(s), q = W.quotes[s], ch = q ? q.c - q.p : null, pc = q ? ch / q.p * 100 : null, cls = ch == null ? "" : ch >= 0 ? "up" : "dn";
      return "<div class='wl" + (cur && cur.cfg.symbol === s ? " cur" : "") + sel + " st-" + st.k + "' draggable='true' data-i='" + i + "' data-s='" + esc(s) + "'>" +
        "<span class='dot' title='" + esc(st.t) + "'>" + st.dot + "</span><span class='s' title='" + esc((W.cat[s] || {}).desc || "") + "'>" + esc(s) + "</span>" +
        "<span class='p'>" + (q ? X.fmtP(q.c, s) : st.k === "adding" ? "<span class='addl'>" + esc(st.label) + "</span>" : "") + "</span>" +
        "<span class='c " + cls + "'>" + (ch == null ? "" : (ch >= 0 ? "+" : "") + X.fmtP(ch, s)) + "</span>" +
        "<span class='c " + cls + "'>" + (pc == null ? "" : (pc >= 0 ? "+" : "") + pc.toFixed(2) + "%") + "</span>" +
        (X.live() ? "<span class='sp'>" + (q && q.sp != null ? q.sp.toFixed(1) : "") + "</span>" : "") +
        "<a class='x' title='Remove from the list (Delete)'>✕</a></div>";
    }
    W.paint = function () {
      var w = $("sideWatch"); if (!w || !W.doc) return;
      if (X.side() !== "watch") return;
      var opts = W.doc.lists.map(function (l) { return "<option" + (l.name === W.doc.active ? " selected" : "") + ">" + esc(l.name) + "</option>"; }).join("");
      var body = shown().map(function (i) { return rowHtml(rows()[i], i); }).join("");
      w.innerHTML = "<div class='wlhead'><select id='wlSel' title='Your watchlists'>" + opts + "</select>" +
        "<button id='wlAdd' title='Add a symbol (search every FTMO symbol)'>＋</button><button id='wlMenu' title='Lists and sections'>⋯</button></div>" +
        "<div class='wlcols'><span class='s'>Symbol</span><span class='p'>Last</span><span class='c'>Chg</span><span class='c'>Chg%</span>" +
        (X.live() ? "<span class='sp' title='The terminal&#39;s live spread in pips (display only; costs come from priceData)'>Spr</span>" : "") + "</div>" +
        "<div class='wlbody'>" + (body || "<div class='row small muted'>Empty. ＋ adds a symbol.</div>") + "</div>";
      $("wlSel").onchange = function () { W.useList($("wlSel").value); };
      $("wlAdd").onclick = function () { W.openAdd(); };
      $("wlMenu").onclick = function () { var r = $("wlMenu").getBoundingClientRect(); menu(r.left, r.bottom + 4); };
      Array.prototype.forEach.call(w.querySelectorAll(".wl, .wsec"), bindRow);
    };
    function bindRow(d) {
      var i = +d.dataset.i, r = rows()[i];
      d.onclick = function (e) {
        if (e.target.classList.contains("x")) { removeAt(i); return; }
        W.sel = i;
        if (r.section) {
          if (e.target.classList.contains("tw")) { r.collapsed = !r.collapsed; if (!r.collapsed) delete r.collapsed; changed(); } else W.paint();
          return;
        }
        open(r.symbol);
      };
      d.oncontextmenu = function (e) { e.preventDefault(); W.sel = i; W.paint(); rowMenu(i, e.clientX, e.clientY); };
      d.ondblclick = function () { if (r.section) renameSection(i); };
      d.ondragstart = function (e) { W.drag = i; d.classList.add("dragging"); try { e.dataTransfer.setData("text/plain", r.symbol || r.section); e.dataTransfer.effectAllowed = "move"; } catch (x) { /* old */ } };
      d.ondragend = function () { W.drag = null; d.classList.remove("dragging"); };
      d.ondragover = function (e) {
        if (W.drag == null) return; e.preventDefault();
        var b = d.getBoundingClientRect(), after = e.clientY > b.top + b.height / 2;
        d.classList.toggle("dropA", !after); d.classList.toggle("dropB", after);
      };
      d.ondragleave = function () { d.classList.remove("dropA", "dropB"); };
      d.ondrop = function (e) {
        e.preventDefault(); var after = d.classList.contains("dropB"); d.classList.remove("dropA", "dropB");
        if (W.drag != null) move(W.drag, i + (after ? 1 : 0));
        W.drag = null;
      };
    }
    function open(sym) {
      if (!held(sym)) { missingCard(sym); W.paint(); return; }
      X.pickSymbol(sym); W.paint();
    }
    W.open = open;

    // ---------------------------------------------------------------- adding a symbol to priceData (round 5 Phase 5)
    var ACTIVE = ["queued", "waiting", "probing", "dumping", "verifying", "building", "second_session", "costs"];
    W.adds = {}; W.addsOk = null; W.busy = null; W.aboutMin = 20; W.addTimer = null; W.toPd = {};
    /** priceData's latest request for `sym` (its priceData name or FTMO's), or null. */
    function addReq(sym) { return W.adds[String(sym || "").toUpperCase()] || null; }
    function addActive(sym) { var r = addReq(sym); return r && ACTIVE.indexOf(r.state) >= 0 ? r : null; }
    function anyActive(reqs) { return (reqs || []).some(function (r) { return ACTIVE.indexOf(r.state) >= 0; }); }
    /** /api/pricedata/additions: at load, every 3 s while a request is active, and when the terminal banner asks (every
     *  5 s while the terminal is closed). A request that ends is told; a built one reloads the symbols (it gets its
     *  chart) and the catalogue (its rows take priceData's name). */
    W.pollAdds = function () {
      clearTimeout(W.addTimer); W.addTimer = null;
      var wasActive = anyActive(Object.keys(W.adds).map(function (k) { return W.adds[k]; }));
      return X.api("/api/pricedata/additions").then(function (j) {
        var before = W.adds, now = {}, reqs = j.requests || [];
        reqs.forEach(function (r) { now[r.symbol] = r; if (r.broker) now[String(r.broker).toUpperCase()] = r; });
        W.adds = now; W.addsOk = !!j.available; W.busy = j.busy || null; W.aboutMin = j.about_min || W.aboutMin;
        var ended = reqs.filter(function (r) { var b = before[r.symbol]; return b && ACTIVE.indexOf(b.state) >= 0 && ACTIVE.indexOf(r.state) < 0; });
        ended.forEach(function (r) {
          if (r.state === "built") X.toast("⬇ " + r.symbol + " is in priceData now (" + (r.why || "added") + "). Its FTMO costs wait for review: ChartLab quotes none until then.");
          else if (r.state === "failed") X.toast("Adding " + r.symbol + " to priceData failed: " + (r.why || "see its report"), true);
        });
        var built = ended.some(function (r) { return r.state === "built"; });
        paintAddBadge(reqs);
        return (built ? X.reloadSymbols().then(W.refreshCatalog) : Promise.resolve()).then(function () {
          if (anyActive(reqs)) W.addTimer = setTimeout(W.pollAdds, 3000);
          var card = $("addCard"), shownCard = card && !$("modal").classList.contains("hide");
          if (shownCard) {
            if (held(card.dataset.s) || held(W.toPd[card.dataset.s])) X.closeModal();
            else if (addReq(card.dataset.s)) return fetchProgress(card.dataset.s).then(function () { missingCard(card.dataset.s); W.paint(); X.termBanner(); });
            else missingCard(card.dataset.s);
          }
          W.paint(); X.termBanner();
        });
      }).catch(function () { if (wasActive) W.addTimer = setTimeout(W.pollAdds, 10000); });
    };
    function when(t) { return t ? String(t).replace("T", " ").slice(0, 16) : "?"; }
    // ---- round 7: what the card shows (owner 2026-12-10: "no progress no ntg showing if running or what")
    W.checks = {}; W.prog = {};
    function ago(sec) {
      sec = Math.max(0, Math.round(sec || 0));
      if (sec < 60) return sec + " s";
      var m = Math.floor(sec / 60), s2 = sec % 60;
      if (m < 60) return m + " min" + (s2 && m < 10 ? " " + s2 + " s" : "");
      return Math.floor(m / 60) + " h " + (m % 60) + " min";
    }
    /** Seconds since a priceData time (its local clock, this PC's: "2026-12-09T03:03:20"). */
    function since(t) { var d = t ? new Date(String(t)) : null; return d && isFinite(d.getTime()) ? (Date.now() - d.getTime()) / 1000 : null; }
    function brokerOf(sym) { return (W.cat[sym] || {}).broker || sym; }
    /** Can priceData's job add it? priceData's own check, kept a minute. */
    function fetchCheck(sym) {
      var c = W.checks[sym];
      if (c && Date.now() - c.at < 60000) return Promise.resolve(c.doc);
      return X.api("/api/pricedata/check?symbol=" + encodeURIComponent(brokerOf(sym))).then(function (j) {
        W.checks[sym] = { at: Date.now(), doc: j }; return j;
      });
    }
    function fetchProgress(sym) {
      var r = addReq(sym); if (!r) return Promise.resolve(null);
      return X.api("/api/pricedata/progress?symbol=" + encodeURIComponent(r.symbol)).then(function (j) { W.prog[sym] = j; return j; })
        .catch(function (e) { W.prog[sym] = { error: e.message }; return null; });
    }
    W.fetchProgress = fetchProgress;
    var MARK = { done: "✓", running: "", next: "○", skipped: "–", not_run: "–", failed: "✗", cancelled: "✗" };
    function stepsHtml(p) {
      if (!p) return "<p class='muted small' id='addProg'>Reading priceData's progress…</p>";
      if (p.error) return "<div class='errbox' id='addProg'>Could not read the progress: " + esc(p.error) + "</div>";
      var done = 0, total = p.expected_total_s || 0;
      var lis = (p.steps || []).map(function (st) {
        var t = "";
        if (st.kind === "running") {
          t = ago(st.secs) + (st.expected_s ? " of about " + ago(st.expected_s) : "");
          done += Math.min(st.secs || 0, st.expected_s || 0);
        } else if (st.kind === "done" || st.kind === "failed" || st.kind === "cancelled") {
          t = st.secs != null ? ago(st.secs) : ""; if (st.kind === "done") done += st.expected_s || 0;
        } else if (st.kind === "next" && st.expected_s) t = "about " + ago(st.expected_s);
        return "<li class='" + st.kind + "' data-state='" + esc(st.state) + "'><span class='mk'>" + (st.kind === "running" ? "<i class='spin'></i>" : MARK[st.kind] || "") + "</span>" +
          "<span class='lb'>" + esc(st.label) + "</span><span class='tm'>" + esc(t) + "</span>" +
          (st.kind === "running" && st.why ? "<div class='sw'>" + esc(st.why) + "</div>" : "") + "</li>";
      }).join("");
      var pct = total ? Math.max(2, Math.min(100, Math.round(100 * done / total))) : 0, h = "<div id='addProg'>";
      if (p.active) h += "<div class='addbar' title='by the expected time of each step'><i style='width:" + pct + "%'></i></div>";
      h += "<ol class='addsteps'>" + lis + "</ol>";
      (p.waits || []).forEach(function (w) { h += "<div class='waitbox'>⏸ " + esc(w) + "</div>"; });
      if (p.stalled) h += "<div class='errbox'>Nothing is running this request: priceData's runner is not running and no priceData job holds the data. " +
        "<button class='tb on' id='addStart'>Start again</button></div>";
      if (p.state === "failed") h += "<div class='errbox'>Failed: " + esc(p.why || "see its report") + (p.result && p.result.report ? " <span class='small'>(priceData " + esc(p.result.report) + ")</span>" : "") + "</div>";
      if (p.active) h += "<p class='small muted'>Updated " + ago(p.idle_s) + " ago" + (p.left_s ? " · about " + ago(p.left_s) + " left" : "") +
        (p.runner ? " · runner pid " + esc(p.runner.pid) : "") + "</p>";
      var log = (p.step_log && p.step_log.length ? p.step_log : []).concat(p.log || []);
      if (log.length) h += "<details class='addlog'" + (p.active ? " open" : "") + "><summary>priceData's log</summary><pre>" + esc(log.slice(-6).join("\n")) + "</pre></details>";
      if (p.staged && p.staged.length) h += "<p class='small muted'>Staged so far: " + p.staged.map(function (f) { return esc(f.name) + " (" + f.mb + " MB)"; }).join(", ") + "</p>";
      return h + "</div>";
    }
    /** The status bar's badge while priceData adds a symbol: "⬇ Adding XPTUSD · downloading · 12 min" (click: its card). */
    function paintAddBadge(reqs) {
      var b = $("stAdd"); if (!b) return;
      var act = (reqs || []).filter(function (r) { return ACTIVE.indexOf(r.state) >= 0; });
      if (!act.length) { b.classList.add("hide"); b.textContent = ""; return; }
      var r = act[0], el = since(r.requested_at);
      b.textContent = "⬇ Adding " + r.symbol + " · " + (r.label || r.state) + (el != null ? " · " + ago(el) : "") + (act.length > 1 ? " (+" + (act.length - 1) + ")" : "");
      b.title = act.map(function (x) { return x.symbol + ": " + (x.label || x.state) + (x.why ? " - " + x.why : ""); }).join("\n") + "\nClick: the progress";
      b.classList.remove("hide");
      b.dataset.s = r.symbol;
      b.onclick = function () { W.showAdd(r.symbol); };
    }
    /** The card of `sym` (priceData's name or FTMO's), with its progress read first. */
    W.showAdd = function (sym) {
      var key = W.toPd[String(sym).toUpperCase()] || sym;
      if (held(key)) { X.pickSymbol(key); return Promise.resolve(); }
      missingCard(sym);
      return addReq(sym) ? fetchProgress(sym).then(function () { if ($("addCard") && $("addCard").dataset.s === sym) missingCard(sym); }) : Promise.resolve();
    };
    /** The card of a symbol priceData does not hold: why there is no chart, and "Add to priceData" or its progress. */
    function missingCard(sym) {
      var c = W.cat[sym] || {}, r = addReq(sym), a = addActive(sym), about = W.aboutMin || 20, chk = W.checks[sym];
      var h = "<div id='addCard' data-s='" + esc(sym) + "'><p>" + esc(sym) + (c.desc ? " (" + esc(c.desc) + (c.folder ? ", FTMO folder " + esc(c.folder) : "") + ")" : "") +
        " is offered by FTMO but priceData does not hold its bars.</p>" +
        "<p class='small muted'>FTMO prices come from priceData only, so there is no chart and no preview from another source until it is added to priceData.</p>";
      if (a) {
        var waiting = a.state === "queued" || a.state === "waiting";
        h += "<p class='addst'><b>⬇ Adding " + esc(a.symbol) + " to priceData: " + esc(a.label || a.state) + "</b></p>" + stepsHtml(W.prog[sym]) +
          "<p class='small muted'>Asked " + esc(when(a.requested_at)) + (a.requested_by ? " by " + esc(a.requested_by) : "") + " · about " + about + " min in all · " +
          (waiting ? "it starts by itself once the FTMO terminal is closed" : "keep the FTMO terminal closed until it finishes") + ".</p>" +
          (waiting ? "<p><button class='tb' id='addCancel'>Cancel the request</button></p>" : "");
      } else if (W.addsOk === false) {
        h += "<div class='errbox'>This priceData cannot add symbols by itself yet (no symbol registry): add it by hand (priceData README \"Add a New Symbol\").</div>";
      } else {
        if (r && r.state === "failed") h += stepsHtml(W.prog[sym]);
        if (r && r.state === "cancelled") h += "<p class='muted small'>The last request was cancelled.</p>";
        if (chk && chk.doc && chk.doc.ok === false) {
          h += "<div class='errbox' id='addNo'><b>⊘ Not something priceData's job can add.</b><br>" + esc(chk.doc.why) + "</div>" +
            "<p class='small muted'>Only some FTMO symbols can be added by the job (FX pairs, metals, USD-quoted US index CFDs, BTC); any other is added by hand " +
            "(priceData README \"Add a New Symbol\").</p>";
        } else {
          h += "<p>priceData's own job adds it: FTMO's spec, a download from 2019, every audit as a gate (nothing reaches priceData when one fails), " +
            "the build, a check in a second fresh session, then FTMO's costs, PREPARED for review (ChartLab quotes no cost for it until they are adopted). " +
            "About " + about + " minutes with the FTMO terminal CLOSED: if it is open, the job waits and starts by itself once you close it.</p>" +
            (chk && chk.doc && chk.doc.ok ? "<p class='small muted' id='addOk'>✓ priceData can add it: FTMO's " + esc(chk.doc.broker) + " becomes priceData's <b>" + esc(chk.doc.symbol) + "</b>" +
              (chk.doc["class"] ? " (" + esc(chk.doc["class"]) + ")" : "") + ".</p>" : "<p class='small muted' id='addOk'>" + (chk && chk.error ? "" : "Asking priceData whether its job can add it…") + "</p>") +
            "<p><button class='tb on' id='addGo'" + (chk && chk.doc ? "" : " disabled") + ">" + (r && r.state === "failed" ? "Try again" : "Add to priceData") + "</button></p>" +
            "<div class='errbox hide' id='addErr'></div>";
        }
      }
      h += "<p class='muted small'>It stays in your list, marked " + (a ? "⬇" : "⚠") + ".</p></div>";
      X.modal(sym + " is not in priceData yet", h);
      if ($("addGo")) $("addGo").onclick = function () { W.requestAdd(sym); };
      if ($("addCancel")) $("addCancel").onclick = function () { W.cancelAdd(a.symbol); };
      if ($("addStart")) $("addStart").onclick = function () { W.startAgain(sym); };
      if (!a && W.addsOk !== false && !(chk && chk.doc && Date.now() - chk.at < 60000)) {
        fetchCheck(sym).then(function () { if ($("addCard") && $("addCard").dataset.s === sym && !addActive(sym)) missingCard(sym); })
          .catch(function (e) {
            W.checks[sym] = { at: Date.now(), doc: null, error: e.message };
            var g = $("addGo"); if (g) g.disabled = false;              // the request itself checks again
            var m = $("addOk"); if (m) m.textContent = "Could not ask priceData first (" + e.message + "): the request checks it again.";
          });
      }
    }
    W.missingCard = missingCard;
    W.requestAdd = function (sym) {
      var b = $("addGo"); if (b) { b.disabled = true; b.textContent = "Asking priceData…"; }
      return X.post("/api/pricedata/add", { symbol: brokerOf(sym) }).then(function (j) {
        X.toast("⬇ " + j.request.symbol + ": " + (j.request.label || j.request.state) + (j.busy ? ". " + j.busy : ""));
        return W.pollAdds().then(function () { return W.showAdd(sym); });
      }).catch(function (e) {
        var m = $("addErr"); if (m) { m.textContent = "priceData refused it: " + e.message; m.classList.remove("hide"); }
        var b2 = $("addGo"); if (b2) { b2.disabled = false; b2.textContent = "Add to priceData"; }
        X.toast(sym + ": " + e.message, true);
      });
    };
    W.startAgain = function (sym) {
      var b = $("addStart"); if (b) { b.disabled = true; b.textContent = "Starting…"; }
      return X.post("/api/pricedata/start", {}).then(function (j) {
        X.toast(j.started ? "priceData's runner started (pid " + j.pid + ")" : "Not started: " + (j.why || "?"), !j.started);
        return W.pollAdds().then(function () { return W.showAdd(sym); });
      }).catch(function (e) { X.toast(e.message, true); if (b) { b.disabled = false; b.textContent = "Start again"; } });
    };
    W.cancelAdd = function (pdSym) {
      return X.post("/api/pricedata/cancel", { symbol: pdSym }).then(function () { X.toast(pdSym + ": the request is cancelled"); return W.pollAdds(); })
        .catch(function (e) { X.toast(e.message, true); return W.pollAdds(); });
    };
    function menu(x, y) {
      X.popup(x, y, [
        { label: "New list…", run: function () { W.newList(); } },
        { label: "Rename this list…", run: renameList },
        { label: "Add a section…", run: function () { addSection(); } },
        { label: "Delete this list", run: deleteList },
        { label: "Refresh FTMO's symbol list", hint: W.catInfo ? "from " + (W.catInfo.written || "") : "no catalogue yet", run: function () { W.refreshCatalog(); } }
      ], W.doc.active);
    }
    function rowMenu(i, x, y) {
      var r = rows()[i], items = [];
      if (r.symbol) {
        items.push({ label: "Open " + r.symbol, run: function () { open(r.symbol); } });
        items.push({ label: "Remove", hint: "Delete", run: function () { removeAt(i); } });
        items.push({ label: "Move to the top", run: function () { move(i, 0); } });
        W.doc.lists.forEach(function (l) {
          if (l.name !== W.doc.active && !l.rows.some(function (x) { return x.symbol === r.symbol; }))
            items.push({ label: "Copy to " + l.name, run: function () { l.rows.push({ symbol: r.symbol }); changed(); } });
        });
      } else {
        items.push({ label: "Rename section…", run: function () { renameSection(i); } });
        items.push({ label: "Remove section", hint: "symbols stay", run: function () { removeAt(i); } });
      }
      items.push({ label: "Add a section above…", run: function () { addSection(i); } });
      X.popup(x, y, items);
    }

    // ---------------------------------------------------------------- "+": every FTMO symbol
    W.openAdd = function () {
      var r = $("wlAdd") ? $("wlAdd").getBoundingClientRect() : { left: 200, bottom: 100 }, k = 0, hits = [];
      X.popup(r.left - 220, r.bottom + 4, [{ cls: "wladd", html: "<input id='wlQ' placeholder='Symbol, name or FTMO folder' autocomplete='off'><div id='wlHits' class='wlhits'></div>", bind: function (w) {
        var q = w.querySelector("#wlQ"), box = w.querySelector("#wlHits");
        var paint = function () {
          hits = W.search(q.value, 60); k = Math.min(k, Math.max(0, hits.length - 1));
          var g = null;
          box.innerHTML = hits.length ? hits.map(function (h, n) {
            var head = !q.value.trim() && h.group !== g ? "<div class='hd'>" + esc(h.recent ? "Recent" : h.group) + "</div>" : ""; g = h.recent ? g : h.group;
            if (h.recent) g = null;
            var inl = W.symbols().indexOf(h.symbol) >= 0;
            return head + "<div class='hit" + (n === k ? " on" : "") + (inl ? " inl" : "") + "' data-s='" + esc(h.symbol) + "'><b>" + esc(h.symbol) + "</b>" +
              "<span class='muted small'>" + esc(h.desc || "") + (h.folder ? " · " + esc(h.folder) : h.group ? " · " + esc(h.group) : "") + "</span>" +
              (h.held ? "" : addActive(h.symbol) ? "<span class='small addl' title='being added to priceData'> ⬇</span>" :
                h.cannot ? "<span class='muted small cannot' title='" + esc("not in priceData, and priceData's job cannot add it: " + h.cannot) + "'> ⊘</span>" :
                "<span class='warn small' title='not in priceData: no chart until it is added'> ⚠</span>") + (inl ? "<span class='muted small'> ✓</span>" : "") + "</div>";
          }).join("") : "<div class='hit none muted'>nothing matches " + esc(q.value) + "</div>";
          Array.prototype.forEach.call(box.querySelectorAll(".hit[data-s]"), function (h) {
            h.onmousedown = function (e) { e.preventDefault(); addSymbol(h.dataset.s); paint(); };
          });
          var on = box.querySelector(".hit.on"); if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest" });
        };
        q.oninput = function () { k = 0; paint(); };
        q.onkeydown = function (e) {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") { k = Math.max(0, Math.min(hits.length - 1, k + (e.key === "ArrowDown" ? 1 : -1))); paint(); e.preventDefault(); }
          else if (e.key === "Enter") { if (hits[k]) { addSymbol(hits[k].symbol); q.select(); paint(); } e.preventDefault(); }
          else if (e.key === "Escape") { X.hidePop(); e.preventDefault(); }
          e.stopPropagation();
        };
        paint(); setTimeout(function () { q.focus(); }, 0);
      } }], "Add to " + W.doc.active);
    };
    /** Catalogue search: priceData's symbols first, then the rest of FTMO's; with no text, recent picks then folders. */
    W.search = function (q, max) {
      var base = W.catList.length ? W.catList : X.SYMLIST().map(function (s) { return { symbol: s.symbol, group: s.group || "", desc: s.desc || "", held: true }; });
      var list = base.map(function (r) { return { symbol: r.symbol, desc: r.desc, group: r.group, folder: r.folder, held: r.held, cannot: r.cannot_add || null }; });
      if (!String(q || "").trim()) {
        var rec = W.recent.map(function (s) { var r = W.cat[s] || { symbol: s, held: held(s) }; return { symbol: s, desc: r.desc, group: r.group, folder: r.folder, held: r.held, cannot: r.cannot_add || null, recent: true }; });
        return rec.concat(list).slice(0, max || 60);
      }
      var withG = list.map(function (r) { return { symbol: r.symbol, desc: (r.desc || "") + " " + (r.folder || r.group || ""), _r: r }; });
      return C.symbolSearch(withG, q, W.recent, max || 60).map(function (x) { return x._r; })
        .sort(function (a, b) { return (b.held ? 1 : 0) - (a.held ? 1 : 0); });
    };

    // ---------------------------------------------------------------- prices
    /** /api/quotes for this list's priceData symbols: once after a change, and every 5 s in live mode while shown. */
    W.quoteTick = function (now) {
      if (now) { clearTimeout(W.qt); W.qt = null; }
      if (W.qt) return;
      if (X.side() !== "watch") return;
      if (!now && X.streamOk && X.streamOk()) { W.qt = setTimeout(function () { W.qt = null; W.quoteTick(); }, 5000); return; }
      var syms = W.symbols().filter(held);
      var p = syms.length ? X.api("/api/quotes?symbols=" + syms.join(",")).then(function (j) {
        Object.keys(j.quotes).forEach(function (s) { W.quotes[s] = j.quotes[s]; });
        syms.forEach(function (s) { if (!j.quotes[s] && W.quotes[s]) W.quotes[s].live = false; });
        W.paint();
      }).catch(function () { /* left as it was */ }) : Promise.resolve();
      p.then(function () { W.qt = X.live() ? setTimeout(function () { W.qt = null; W.quoteTick(); }, 5000) : null; });
    };

    /** The push stream (stream.js): the symbols whose quotes it sends (the list on screen, in live mode), and its
     *  message (only the quotes that changed). */
    W.streamQuotes = function () { return X.live() && X.side() === "watch" ? W.symbols().filter(held) : []; };
    W.takeQuotes = function (j) {
      Object.keys(j.quotes || {}).forEach(function (s) { W.quotes[s] = j.quotes[s]; });
      if (X.side() === "watch") W.paint();
    };

    // ---------------------------------------------------------------- keys (when the list has the focus)
    document.addEventListener("pointerdown", function (e) {
      var w = $("sideWatch"); W.focus = !!(w && w.contains(e.target));
    }, true);
    /** ↑ / ↓ walk the list (the active chart follows), Delete removes the selected row. Only while the list has the
     *  focus (the last click was in it), so the chart keeps its own keys. */
    W.onKey = function (e) {
      if (!W.focus || X.side() !== "watch" || e.ctrlKey || e.metaKey || e.altKey) return false;
      var k = e.key, sh = shown();
      if (k === "ArrowUp" || k === "ArrowDown") {
        var syms = sh.filter(function (i) { return rows()[i].symbol; });
        if (!syms.length) return true;
        var at = syms.indexOf(W.sel), n = at < 0 ? (k === "ArrowDown" ? 0 : syms.length - 1) : Math.max(0, Math.min(syms.length - 1, at + (k === "ArrowDown" ? 1 : -1)));
        W.sel = syms[n]; open(rows()[W.sel].symbol);
        var r = document.querySelector("#sideWatch [data-i='" + W.sel + "']"); if (r && r.scrollIntoView) r.scrollIntoView({ block: "nearest" });
        return true;
      }
      if ((k === "Delete" || k === "Backspace") && W.sel != null && rows()[W.sel]) { removeAt(W.sel); return true; }
      return false;
    };
    W.onBroadcast = function (m) { if (m.type === "watch" && m.rev !== W.rev) W.reload(); };
    W.debug = function () {
      return { active: W.doc && W.doc.active, lists: W.doc ? W.doc.lists.map(function (l) { return l.name; }) : [], rows: rows().slice(),
        rev: W.rev, sel: W.sel, focus: W.focus, quotes: W.quotes, catalog: W.catInfo, catalogSize: W.catList.length,
        adds: W.adds, addsOk: W.addsOk, busy: W.busy, polling: !!W.addTimer, card: $("addCard") ? $("addCard").dataset.s : null,
        checks: Object.keys(W.checks).reduce(function (o, k) { o[k] = W.checks[k].doc; return o; }, {}), prog: W.prog,
        badge: $("stAdd") && !$("stAdd").classList.contains("hide") ? $("stAdd").textContent : null,
        states: W.symbols().reduce(function (o, s) { o[s] = state(s).k; return o; }, {}) };
    };
    return W;
  }
  window.ChartLabWatch = { install: install };
})();
