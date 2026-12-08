/* ChartLab Workstation: the Setups tab (round 5 Phase 7, owner request 12; guide: docs/SETUPS_GUIDE.md).
 *
 * The inbox is workspace/setups/<system>/<date>_<study>.json (setups_io.publish), and the old flat files. The tab
 * groups by system, then study (newest first), then symbol. A new or rewritten file shows without a reload: the
 * listing's stamp is polled, every 3 s while the tab is open, else every 15 s; a rewritten open file is read again in
 * place (the current setup kept, the chart redrawn where it is). Filters: side, result, review mark and date (the day
 * on screen). ↑ / ↓ (the list focused) or [ and ] step through what is shown. Each setup opens on its symbol and
 * timeframe with its zone, entry, SL, TP and exit. Review marks (✓ ✗ ?) and notes are saved beside the file
 * (<file>.review.json, with a revision; a stale write takes the saved review and puts this window's edits on top), so
 * a re-run of the system keeps them. The list draws PAGE rows at a time, more as it scrolls. A page is a picture, not
 * evidence.
 */
(function () {
  "use strict";
  var MARKS = [["good", "✓", "good"], ["bad", "✗", "bad"], ["maybe", "?", "unsure"]];
  var POLL_OPEN_MS = 3000, POLL_IDLE_MS = 15000, NOTE_MS = 600, PAGE = 200, RETRY_MS = 5000, MAX_CONFLICTS = 5;
  var NO_FILTER = { side: "", res: "", mark: "", from: "", to: "" };
  var HELP = "Click a setup to show it on the chart. ↑ / ↓ (the list focused) or [ and ] step through what is shown. " +
    "✓ ✗ ? mark a setup; the note box keeps a note on the current one. Marks and notes are saved beside the file " +
    "(<file>.review.json) and survive a re-run of the system.";

  function install(X) {
    var $ = X.$, esc = X.esc;
    var U = {
      items: [], stamp: "", folder: "", sys: null, name: null, label: "", clock: "", list: [], byId: {}, view: [], cur: -1,
      shown: 0, sym: "", f: Object.assign({}, NO_FILTER), review: { marks: {}, notes: {}, rev: 0 }, ops: [], meta: {},
      mtime: null, size: null, tried: "", gone: false, focus: false, saving: false, loading: false, failing: false, conflicts: 0,
      noteT: null, noteId: null, retryT: null, built: false, loads: 0, polls: 0
    };
    var io = window.IntersectionObserver ? new IntersectionObserver(function (es) {
      if (es.some(function (e) { return e.isIntersecting; })) grow();
    }) : null;

    function url(rel) { return "/api/setups/" + String(rel).split("/").map(encodeURIComponent).join("/"); }
    function sysOf(it) { return it.system || ""; }
    function sysLabel(s) { return s || "(no system)"; }
    function split(rel) {
      var parts = String(rel).split("/"), stem = parts[parts.length - 1], m = /^(\d{4}-\d{2}-\d{2})_(.+)$/.exec(stem);
      return { system: parts.length === 2 ? parts[0] : "", date: m ? m[1] : "", study: m ? m[2] : stem };
    }
    function normReview(j) {
      return { marks: Object.assign({}, j && j.marks), notes: Object.assign({}, j && j.notes), rev: (j && j.rev) || 0 };
    }

    // ---------------------------------------------------------------- the listing
    function refresh() {
      U.polls++;
      return X.api("/api/setups").then(function (j) {
        var changed = j.stamp !== U.stamp;
        U.items = j.items || []; U.stamp = j.stamp; U.folder = j.folder;
        if (U.sys === null || (U.sys !== "*" && !U.items.some(function (it) { return sysOf(it) === U.sys; })))
          U.sys = U.name ? split(U.name).system : U.items.length ? sysOf(U.items[0]) : "*";
        var open = U.name && U.items.filter(function (it) { return it.name === U.name; })[0];
        var key = open ? open.mtime + "|" + open.size : "";
        if (open && U.mtime !== null && (open.mtime !== U.mtime || open.size !== U.size) && key !== U.tried) {
          U.tried = key;                                   // one try per version: a damaged file is not re-read every poll
          load(U.name, null, true);
        }
        if (U.name && U.mtime !== null && !open !== U.gone) { U.gone = !open; paintInfo(); }
        if (changed || !U.built) paintStudies();
      }).catch(function () { /* the server may be restarting: the next poll tries again */ });
    }
    function poll() {
      var fast = X.side() === "setups";
      (document.hidden ? Promise.resolve() : refresh()).then(function () {
        setTimeout(poll, fast ? POLL_OPEN_MS : POLL_IDLE_MS);
      });
    }

    // ---------------------------------------------------------------- one file
    /** Open a file (``rel`` as the listing names it); ``focusId`` shows that setup. ``keep``: the open file was
     *  rewritten by its system (or clicked again): read it in place, the current setup and the filters kept, the chart
     *  redrawn where it is. */
    function load(rel, focusId, keep) {
      if (!rel) return Promise.resolve();
      var other = rel !== U.name;
      if (!other && !focusId) keep = true;
      if (keep && U.loading) return Promise.resolve();
      flushNote();
      U.loading = true;
      return (other ? settled(0) : Promise.resolve()).then(function () { return X.api(url(rel)); }).then(function (j) {
        U.loads++;
        var keepId = !other && U.list[U.cur] ? U.list[U.cur].id : null;
        if (other && U.ops.length) X.toast(U.ops.length + " review edit(s) on " + U.name + " could not be saved", true);
        U.byId = {};
        j.setups.forEach(function (s, k) { s._file = rel; U.byId[s.id] = k; });
        U.name = rel; U.list = j.setups; U.label = j.label; U.clock = j.clock; U.meta = j.meta || {};
        U.mtime = j.mtime; U.size = j.size; U.gone = false; U.tried = j.mtime + "|" + j.size;
        if (other || !(U.saving || U.ops.length)) { U.review = normReview(j.review); U.ops = []; U.conflicts = 0; }
        if (other) { U.sym = ""; U.f = Object.assign({}, NO_FILTER); if (U.sys !== "*") U.sys = j.system || ""; }
        var want = focusId || keepId;
        U.cur = want && U.byId.hasOwnProperty(want) ? U.byId[want] : -1;
        build(); computeView(keep); paintStudies(); paintOpen();
        if (keep) { if (U.cur >= 0) X.redrawSetup(U.list[U.cur]); return; }
        if (U.cur >= 0) {
          if (U.view.indexOf(U.cur) < 0) { U.sym = ""; U.f = Object.assign({}, NO_FILTER); computeView(); paintOpen(); }
          return show(U.cur);
        }
      }).catch(function (e) {
        build(); $("setInfo").textContent = e.message; X.toast(e.message, true);
        // a 4xx is the file itself (damaged JSON, bad rows): read again only when it changes. Anything else (the
        // server busy or restarting) may pass: once more, slowly.
        if (keep && !(e.status >= 400 && e.status < 500)) setTimeout(function () { U.tried = ""; }, POLL_IDLE_MS);
      })
        .then(function (r) { U.loading = false; return r; });
    }
    /** Before another file opens: the review of this one saved (at most 5 s), a note being typed included. */
    function settled(n) {
      if ((!U.saving && !U.ops.length) || n > 50) return Promise.resolve();
      return new Promise(function (r) { setTimeout(r, 100); }).then(function () { return settled(n + 1); });
    }
    /** Rows pasted in the page (no file: no review). */
    function setPasted(j) {
      flushNote();
      U.name = null; U.list = j.setups; U.byId = {}; U.label = "pasted"; U.clock = j.clock; U.meta = {};
      U.list.forEach(function (s, k) { U.byId[s.id] = k; });
      U.mtime = U.size = null; U.gone = false; U.review = normReview(null); U.ops = []; U.sym = "";
      U.f = Object.assign({}, NO_FILTER); U.cur = -1;
      build(); computeView(); paintStudies(); paintOpen();
      if (U.list.length) show(0);
    }

    // ---------------------------------------------------------------- filters
    function day(t) { return X.fmtTime(t).slice(0, 10); }               // the day on screen (MYT / UTC button)
    function result(s) { return s.net == null ? "open" : s.net > 0 ? "win" : s.net < 0 ? "loss" : "flat"; }
    function passes(s) {
      var f = U.f;
      if (U.sym && (s.symbol || "") !== U.sym) return false;
      if (f.side && s.dir !== f.side) return false;
      if (f.res && result(s) !== f.res) return false;
      if (f.mark && (U.review.marks[s.id] || "none") !== f.mark) return false;
      if (f.from && day(s.entry_time) < f.from) return false;
      if (f.to && day(s.entry_time) > f.to) return false;
      return true;
    }
    /** ``keepShown``: the same rows stay drawn (a mark or a reload), else the list starts again at the top. */
    function computeView(keepShown) {
      U.view = [];
      for (var k = 0; k < U.list.length; k++) if (passes(U.list[k])) U.view.push(k);
      if (!keepShown) U.shown = 0;
    }

    // ---------------------------------------------------------------- painting
    function build() {
      var w = $("sideSetups");
      if (!w || U.built) return;
      U.built = true;
      w.innerHTML =
        "<div class='row'><select id='setSys' title='System'></select><span class='flex'></span>" +
        "<button class='tb' id='setPaste' title='Paste setup rows (JSON)'>Paste</button></div>" +
        "<div id='setStudies' class='sustudies'></div>" +
        "<div class='small' id='setInfo'></div>" +
        "<div class='row suchips' id='setSyms'></div>" +
        "<div class='row sufilt'><select id='setSide' title='Side'><option value=''>any side</option><option value='long'>long</option><option value='short'>short</option></select>" +
        "<select id='setRes' title='Result'><option value=''>any result</option><option value='win'>win</option><option value='loss'>loss</option><option value='flat'>flat</option><option value='open'>no result</option></select>" +
        "<select id='setMark' title='Your review mark'><option value=''>any mark</option><option value='good'>✓ good</option><option value='bad'>✗ bad</option><option value='maybe'>? unsure</option><option value='none'>not marked</option></select></div>" +
        "<div class='row sufilt'><span class='muted'>from</span><input type='date' id='setFrom' title='First day (the day on screen)'><span class='muted'>to</span><input type='date' id='setTo' title='Last day (the day on screen)'></div>" +
        "<div class='row small sucount'><span class='muted' id='setCount'></span><span class='flex'></span><a class='suhelp' id='setHelp'>?</a></div>" +
        "<div id='setNote' class='sunote hide'><div class='muted small' id='setNoteFor'></div>" +
        "<textarea id='setNoteText' placeholder='Your note on this setup (saved beside the file)'></textarea></div>" +
        "<div id='setList'></div>";
      $("setHelp").title = HELP;
      $("setHelp").onclick = function () { X.toast(HELP); };
      $("setPaste").onclick = function () { if (X.pasteSetups) X.pasteSetups(); };
      $("setSys").onchange = function () { U.sys = $("setSys").value; paintStudies(); };
      [["setSide", "side"], ["setRes", "res"], ["setMark", "mark"], ["setFrom", "from"], ["setTo", "to"]].forEach(function (p) {
        $(p[0]).onchange = function () { U.f[p[1]] = $(p[0]).value; computeView(); paintOpen(); };
      });
      $("setNoteText").oninput = function () {
        var s = U.list[U.cur]; if (!s || !U.name) return;
        U.noteId = s.id;
        clearTimeout(U.noteT);
        U.noteT = setTimeout(flushNote, NOTE_MS);
      };
      $("setList").onclick = function (e) {                            // one handler for every row
        var t = e.target;
        if (!t.closest) return;
        if (t.closest("#setMore")) { grow(); return; }
        var r = t.closest(".su"); if (!r) return;
        var k = +r.dataset.k, a = t.closest("[data-m]");
        if (a) { var id = U.list[k].id; edit("mark", id, U.review.marks[id] === a.dataset.m ? null : a.dataset.m); return; }
        show(k);
      };
    }
    function paintStudies() {
      build();
      var sel = $("setSys"); if (!sel) return;
      var systems = {}, n = 0;
      U.items.forEach(function (it) { var s = sysOf(it); systems[s] = (systems[s] || 0) + 1; n++; });
      sel.innerHTML = "<option value='*'>every system (" + n + ")</option>" + Object.keys(systems).sort(function (a, b) {
        return a === "" ? 1 : b === "" ? -1 : a.toLowerCase() < b.toLowerCase() ? -1 : 1;
      }).map(function (s) { return "<option value='" + esc(s) + "'>" + esc(sysLabel(s)) + " (" + systems[s] + ")</option>"; }).join("");
      sel.value = U.sys === null ? "*" : U.sys;
      var rows = U.items.filter(function (it) { return U.sys === "*" || sysOf(it) === U.sys; });
      $("setStudies").innerHTML = rows.length ? rows.map(function (it) {
        var syms = Object.keys(it.symbols || {}), sy = syms.slice(0, 3).join(" ") + (syms.length > 3 ? " +" + (syms.length - 3) : "");
        return "<div class='sust" + (it.name === U.name ? " cur" : "") + (it.error ? " err" : "") + "' data-n='" + esc(it.name) + "' title='" + esc(it.name) +
          (it.meta && it.meta.generated_at ? " · generated " + esc(it.meta.generated_at) : "") + (it.error ? " · " + esc(it.error) : "") + "'>" +
          "<span class='nm'>" + (U.sys === "*" ? "<span class='muted'>" + esc(sysLabel(sysOf(it))) + "</span> " : "") +
          "<b>" + esc(it.study) + "</b> <span class='muted'>" + esc(it.date || "") + "</span></span>" +
          "<span class='muted cnt'>" + (it.error ? "⚠" : it.count + " · " + esc(sy)) + "</span></div>";
      }).join("") : "<div class='muted small' style='padding:6px 8px'>No setups yet. A system publishes with setups_io.publish(...) into " +
        esc(U.folder || "workspace/setups") + "\\<system>\\<date>_<study>.json (docs/SETUPS_GUIDE.md), or Paste.</div>";
      Array.prototype.forEach.call($("setStudies").querySelectorAll(".sust"), function (r) {
        r.onclick = function () { load(r.dataset.n); };
      });
    }
    function paintInfo() {
      if (!$("setInfo")) return;
      if (!U.name) { $("setInfo").textContent = U.label === "pasted" ? U.list.length + " pasted setups · clock " + U.clock : ""; return; }
      var m = U.meta || {}, sp = split(U.name), bits = [];
      bits.push("<b>" + esc(sysLabel(sp.system)) + " / " + esc(sp.study) + "</b>" + (sp.date ? " " + esc(sp.date) : ""));
      if (m.data_end) bits.push("data to " + esc(m.data_end));
      if (m.commit) bits.push("commit " + esc(String(m.commit).slice(0, 10)));
      bits.push(U.list.length + " setups · rows clock " + esc(U.clock || "?") + " (shown in " + esc(X.S().tz) + ")");
      if (m.notes) bits.push("<span class='muted'>" + esc(m.notes) + "</span>");
      if (U.gone) bits.push("<span class='warn'>⚠ no longer in the inbox</span>");
      $("setInfo").innerHTML = bits.join(" · ");
    }
    function paintOpen() {
      build();
      if (!$("setInfo")) return;
      paintInfo();
      var counts = {};
      U.list.forEach(function (s) { var k = s.symbol || ""; counts[k] = (counts[k] || 0) + 1; });
      var syms = Object.keys(counts).sort();
      $("setSyms").innerHTML = syms.length > 1 ? [""].concat(syms).map(function (s) {
        return "<a class='chip" + (U.sym === s ? " on" : "") + "' data-s='" + esc(s) + "'>" + (s ? esc(s) + " " + counts[s] : "all " + U.list.length) + "</a>";
      }).join("") : "";
      Array.prototype.forEach.call($("setSyms").querySelectorAll(".chip"), function (a) {
        a.onclick = function () { U.sym = a.dataset.s; computeView(); paintOpen(); };
      });
      $("setSide").value = U.f.side; $("setRes").value = U.f.res; $("setMark").value = U.f.mark; $("setFrom").value = U.f.from; $("setTo").value = U.f.to;
      $("setCount").textContent = U.list.length ? U.view.length + " shown of " + U.list.length : "";
      paintRows();
      paintNote();
    }
    function rowHtml(k) {
      var s = U.list[k], mk = U.review.marks[s.id], note = U.review.notes[s.id];
      var n = s.net != null ? "<span class='n " + (s.net >= 0 ? "up" : "dn") + "'>" + X.fmtNet(s) + "</span>" : "";
      return "<div class='su" + (k === U.cur ? " cur" : "") + "' data-k='" + k + "'><div class='a'><span class='d " + s.dir + "'>" + (s.dir === "long" ? "L" : "S") +
        "</span><b>" + esc(s.symbol || "") + "</b><span class='t'>" + X.fmtTime(s.entry_time) + "</span>" +
        "<span class='flex'></span><span class='mk'>" + MARKS.map(function (q) {
          return "<a data-m='" + q[0] + "' class='" + q[0] + (mk === q[0] ? " on" : "") + "' title='" + q[2] + "'>" + q[1] + "</a>";
        }).join("") + "</span></div><div class='a muted'><span class='lb'>" + (note ? "📝 " : "") + esc(s.tf) + " · " + esc(s.label || s.id) +
        (s.rr ? " · RR " + s.rr : "") + "</span><span class='flex'></span>" + n + "</div></div>";
    }
    function moreHtml(n) {
      return n < U.view.length ? "<div id='setMore' class='sumore'>" + (U.view.length - n) + " more (scroll, or click)</div>" : "";
    }
    function observeMore() {
      if (!io) return;
      io.disconnect();
      var m = $("setMore"); if (m) io.observe(m);
    }
    /** The rows drawn so far, again (at least PAGE, and up to the current setup). */
    function paintRows() {
      var w = $("setList"); if (!w) return;
      var pos = U.view.indexOf(U.cur);
      U.shown = Math.min(U.view.length, Math.max(U.shown, PAGE, pos >= 0 ? pos + 1 : 0));
      w.innerHTML = U.view.slice(0, U.shown).map(rowHtml).join("") + moreHtml(U.shown);
      observeMore();
    }
    /** The next rows (or up to view position ``upto``), appended. */
    function grow(upto) {
      var w = $("setList"); if (!w) return;
      var n = Math.min(U.view.length, Math.max(U.shown + PAGE, upto || 0));
      if (n <= U.shown) return;
      var m = $("setMore"); if (m) m.remove();
      w.insertAdjacentHTML("beforeend", U.view.slice(U.shown, n).map(rowHtml).join("") + moreHtml(n));
      U.shown = n;
      observeMore();
    }
    function rowEl(k) { var w = $("setList"); return w ? w.querySelector(".su[data-k='" + k + "']") : null; }
    function paintRow(k) { var r = rowEl(k); if (r) r.outerHTML = rowHtml(k); }
    function paintNote() {
      var s = U.list[U.cur], box = $("setNote"); if (!box) return;
      box.classList.toggle("hide", !(s && U.name));
      if (!s) return;
      $("setNoteFor").textContent = "Note on " + (s.label || s.id);
      if (document.activeElement !== $("setNoteText")) $("setNoteText").value = U.review.notes[s.id] || "";
    }
    function markCur() {
      var w = $("setList"); if (!w) return;
      var old = w.querySelector(".su.cur"); if (old) old.classList.remove("cur");
      var r = rowEl(U.cur);
      if (r) { r.classList.add("cur"); if (r.scrollIntoView) r.scrollIntoView({ block: "nearest" }); }
    }

    // ---------------------------------------------------------------- stepping
    function show(k) {
      var s = U.list[k]; if (!s) return Promise.resolve();
      flushNote();
      U.cur = k;
      var pos = U.view.indexOf(k);
      if (pos >= U.shown) grow(pos + PAGE / 2);
      markCur(); paintNote();
      return X.showSetup(s);
    }
    function step(d) {
      if (!U.view.length) return;
      var at = U.view.indexOf(U.cur);
      var n = at < 0 ? (d > 0 ? 0 : U.view.length - 1) : Math.max(0, Math.min(U.view.length - 1, at + d));
      show(U.view[n]);
    }
    document.addEventListener("pointerdown", function (e) {
      var w = $("sideSetups"); U.focus = !!(w && w.contains(e.target));
    }, true);
    function onKey(e) {
      if (!U.focus || X.side() !== "setups" || e.ctrlKey || e.metaKey || e.altKey) return false;
      if (e.key === "ArrowUp" || e.key === "ArrowDown") { step(e.key === "ArrowDown" ? 1 : -1); return true; }
      return false;
    }

    // ---------------------------------------------------------------- the review
    function apply(rv, op) {
      var map = op.kind === "mark" ? rv.marks : rv.notes;
      if (op.value == null || op.value === "") delete map[op.id]; else map[op.id] = op.value;
    }
    function flushNote() {
      if (!U.noteT) return;
      clearTimeout(U.noteT); U.noteT = null;
      if (U.name && U.noteId != null && $("setNoteText")) edit("note", U.noteId, $("setNoteText").value);
    }
    function edit(kind, id, value) {
      if (!U.name) return;
      var op = { kind: kind, id: id, value: value };
      apply(U.review, op); U.ops.push(op);
      if (kind === "mark" && U.f.mark) { computeView(true); paintRows(); markCur(); $("setCount").textContent = U.view.length + " shown of " + U.list.length; }
      else if (U.byId.hasOwnProperty(id)) paintRow(U.byId[id]);
      save();
    }
    /** All marks after a merge: the rows drawn, the count and the note box. */
    function repaintReview() {
      computeView(true); paintRows(); markCur(); paintNote();
      $("setCount").textContent = U.list.length ? U.view.length + " shown of " + U.list.length : "";
    }
    /** One write at a time, with the revision it was based on. A stale revision (another window saved meanwhile):
     *  the saved review, this window's unsaved edits on top, written again. Anything else: tried again in RETRY_MS. */
    function save() {
      clearTimeout(U.retryT); U.retryT = null;
      if (!U.name || !U.ops.length || U.saving) return;
      U.saving = true;
      var name = U.name, sent = U.ops.length, wait = 0;
      X.put("/api/setup-review?name=" + encodeURIComponent(name), { marks: U.review.marks, notes: U.review.notes, base: U.review.rev },
            U.unloading)                                   // keepalive while the tab closes
        .then(function (j) {
          if (U.name !== name) return;
          if (U.failing) X.toast("the review of " + name + " is saved");
          U.failing = false; U.conflicts = 0;
          U.ops = U.ops.slice(sent);
          U.review = normReview(j);
          U.ops.forEach(function (op) { apply(U.review, op); });
        }).catch(function (e) {
          if (U.name !== name) return;
          if (e.status === 409 && e.body) {
            var theirs = normReview(e.body);
            U.ops.forEach(function (op) { apply(theirs, op); });
            U.review = theirs;
            repaintReview();
            if (++U.conflicts > MAX_CONFLICTS) wait = RETRY_MS;
          } else {
            wait = RETRY_MS;
            if (!U.failing) X.toast("the review of " + name + " is not saved yet (" + e.message + "); trying again every " + RETRY_MS / 1000 + " s", true);
            U.failing = true;
          }
        }).then(function () {
          U.saving = false;
          if (wait) U.retryT = setTimeout(save, wait);
          else if (U.ops.length) save();
        });
    }
    window.addEventListener("pagehide", function () { U.unloading = true; flushNote(); });
    window.addEventListener("beforeunload", function (e) {
      U.unloading = true;
      flushNote();
      if (U.ops.length) { e.preventDefault(); e.returnValue = "Review marks or notes are not saved yet."; return e.returnValue; }
    });

    return {
      start: function () { build(); refresh(); setTimeout(poll, POLL_OPEN_MS); },
      refresh: refresh, load: load, setPasted: setPasted, paint: function () { build(); paintStudies(); paintOpen(); },
      show: show, step: step, onKey: onKey,
      state: function () { return { name: U.name, list: U.list, cur: U.cur, label: U.label, clock: U.clock, view: U.view.slice() }; },
      debug: function () {
        return { items: U.items.map(function (it) { return { name: it.name, system: it.system, study: it.study, date: it.date, count: it.count, mtime: it.mtime }; }),
          stamp: U.stamp, sys: U.sys, name: U.name, count: U.list.length, view: U.view.slice(), shown: U.shown, cur: U.cur, sym: U.sym,
          f: Object.assign({}, U.f), review: JSON.parse(JSON.stringify(U.review)), ops: U.ops.length, saving: U.saving,
          failing: U.failing, mtime: U.mtime, gone: U.gone, loads: U.loads, polls: U.polls,
          rows: document.querySelectorAll("#setList .su").length };
      }
    };
  }
  window.ChartLabSetups = { install: install };
})();
