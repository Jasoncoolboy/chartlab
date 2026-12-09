/* ChartLab workstation: static pages in closable tabs (round 6 Phase 3, v0.17.0; docs/ROUND6_PLAN.md §5).
 *
 * Owner, 2026-12-09: "opening static chart in workstation would be good maybe like in a tab which can be closed and not
 * disrupt usual analysis and or drawings". A tab strip above the desk: "Charts" (the desk, always first, never closed)
 * and one tab per opened static page (a ChartLab page, a setup page, a spec .json), each with ×.
 * - Open: Pages > Open file… (or drop a .html / .json file anywhere on the Workstation); Pages > Saved pages and
 *   exports…; Export opens its page here; ?page=<id> in the URL. The server keeps the file (workspace/pages/,
 *   pages.py); open tabs are kept with this window's layout (`pages`), so they come back after a reload.
 * - Isolation: each page runs in <iframe sandbox="allow-scripts ..."> WITHOUT same-origin (the server's own header
 *   says so too): it cannot write the desk's layout, drawings or alerts, nor read its storage. Its own drawings stay in
 *   the page and go with the tab (Q7).
 * - The desk stays loaded behind the tabs: while a page is in front its charts skip live painting (they are marked
 *   and catch up the moment Charts is shown again); the desk's keys are off, and a top-bar control brings Charts to the
 *   front before it acts. Live data and alerts keep running.
 */
(function () {
  "use strict";
  var SANDBOX = "allow-scripts allow-downloads allow-popups";

  function install(X) {
    var $ = X.$, esc = X.esc;
    var P = { front: null, frames: {}, opened: {} };

    function tabs() { var S = X.S(); if (!Array.isArray(S.pages)) S.pages = []; return S.pages; }
    function find(id) { var t = tabs(); for (var i = 0; i < t.length; i++) if (t[i].id === id) return t[i]; return null; }
    function save() { X.scheduleSave(); }

    // ---------------------------------------------------------------- the strip and the frames
    function paint() {
      var bar = $("pageTabs"), t = tabs();
      bar.classList.toggle("hide", !t.length);
      document.body.classList.toggle("pageFront", P.front != null);
      if (!t.length) { bar.innerHTML = ""; return; }
      bar.innerHTML = "<button class='ptab" + (P.front == null ? " on" : "") + "' data-id='' title='The desk: your charts, drawings and alerts'>Charts</button>" +
        t.map(function (p) {
          return "<span class='ptab" + (P.front === p.id ? " on" : "") + "' data-id='" + esc(p.id) + "' title='" + esc(p.name) + "'>" +
            "<span class='pn'>" + esc(p.name) + "</span><button class='px' data-x='" + esc(p.id) + "' title='Close this tab'>×</button></span>";
        }).join("");
      Array.prototype.forEach.call(bar.querySelectorAll(".ptab"), function (b) {
        b.onclick = function (e) { if (e.target.dataset.x) return; show(b.dataset.id || null); };
        b.onauxclick = function (e) { if (e.button === 1 && b.dataset.id) { e.preventDefault(); close(b.dataset.id); } };
      });
      Array.prototype.forEach.call(bar.querySelectorAll(".px"), function (b) {
        b.onclick = function (e) { e.stopPropagation(); close(b.dataset.x); };
      });
    }
    function frame(p) {
      var f = P.frames[p.id];
      if (f) return f;
      f = document.createElement("iframe");
      f.setAttribute("sandbox", SANDBOX);
      f.className = "pframe";
      f.title = p.name;
      P.opened[p.id] = { start: performance.now(), loaded: null };
      f.onload = function () { var o = P.opened[p.id]; if (o && o.loaded == null) o.loaded = performance.now() - o.start; };
      f.src = p.url;
      $("pages").appendChild(f);
      return (P.frames[p.id] = f);
    }
    /** Bring a tab to the front (null: the desk). */
    function show(id) {
      var was = P.front;
      P.front = id && find(id) ? id : null;
      Object.keys(P.frames).forEach(function (k) { P.frames[k].classList.toggle("on", k === P.front); });
      if (P.front) frame(find(P.front)).classList.add("on");
      $("pages").classList.toggle("on", P.front != null);
      paint();
      if (was != null && P.front == null) X.deskShown();          // live bars that came meanwhile: at once
    }
    /** Open a page in a tab (or bring its tab to the front). */
    function open(p) {
      if (!p || !p.url) return;
      var have = null;
      tabs().forEach(function (t) { if (t.url === p.url) have = t; });
      if (!have) {
        have = { id: p.id || ("x_" + String(p.url).replace(/[^A-Za-z0-9]+/g, "_")).slice(0, 90), name: p.name || p.id, url: p.url };
        tabs().push(have);
        save();
      }
      show(have.id);
      return have;
    }
    function close(id) {
      var t = tabs(), i = -1;
      t.forEach(function (p, k) { if (p.id === id) i = k; });
      if (i < 0) return;
      t.splice(i, 1);
      var f = P.frames[id];
      if (f) { f.src = "about:blank"; f.remove(); delete P.frames[id]; }       // the page's memory goes with its tab
      if (P.front === id) show(null); else paint();
      save();
    }

    // ---------------------------------------------------------------- adding a page
    /** Keep a file on the server (POST /api/pages, the raw bytes) and open it. */
    function upload(file) {
      var name = file.name || "page.html", kind = /\.json$/i.test(name) ? "spec" : "html";
      X.toast("opening " + name + "…");
      return fetch("/api/pages?name=" + encodeURIComponent(name) + "&kind=" + kind, {
        method: "POST", body: file, headers: { "Content-Type": kind === "spec" ? "application/json" : "text/html" }
      }).then(function (r) {
        return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || ("HTTP " + r.status)); return j; });
      }).then(function (j) { j.name = name.replace(/\.(html?|json)$/i, ""); open(j); return j; })
        .catch(function (e) { X.toast(name + ": " + e.message, true); throw e; });
    }
    function pick() {
      var i = document.createElement("input");
      i.type = "file"; i.accept = ".html,.htm,.json"; i.multiple = true;
      i.onchange = function () { Array.prototype.forEach.call(i.files, function (f) { upload(f).catch(function () { /* toasted */ }); }); };
      i.click();
    }
    function fmtSize(n) { return n > 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " kB"; }
    /** The saved pages (open, delete) and the exports (open). */
    function listModal() {
      return X.api("/api/pages").then(function (j) {
        var row = function (p, del) {
          return "<div class='prow'><span class='pn' title='" + esc(p.url) + "'>" + esc(p.name) + "</span><span class='muted'>" + fmtSize(p.size) + " · " +
            esc(X.fmtTime(p.t)) + "</span><button class='tb' data-open='" + esc(p.url) + "' data-name='" + esc(p.name) + "' data-id='" + esc(p.id) + "'>Open</button>" +
            (del ? "<button class='tb' data-del='" + esc(p.id) + "' title='Delete the file'>Delete</button>" : "") + "</div>";
        };
        X.modal("Pages", "<div class='plist'><h4>Saved pages</h4>" + (j.pages.length ? j.pages.map(function (p) { return row(p, true); }).join("") : "<p class='muted'>none yet: Open file…, or drop a .html / .json file on the Workstation</p>") +
          "<h4>Exports</h4>" + (j.exports.length ? j.exports.map(function (p) { return row(p, false); }).join("") : "<p class='muted'>none (Export freezes the active chart)</p>") +
          "<p class='muted'>" + esc(j.folder) + "</p></div>");
        Array.prototype.forEach.call(document.querySelectorAll("#mBody [data-open]"), function (b) {
          b.onclick = function () { X.closeModal(); open({ id: b.dataset.id, name: b.dataset.name, url: b.dataset.open }); };
        });
        Array.prototype.forEach.call(document.querySelectorAll("#mBody [data-del]"), function (b) {
          b.onclick = function () {
            fetch("/api/pages/" + encodeURIComponent(b.dataset.del), { method: "DELETE" }).then(function () {
              tabs().slice().forEach(function (t) { if (t.id === b.dataset.del) close(t.id); });
              listModal();
            });
          };
        });
      }).catch(function (e) { X.toast("pages: " + e.message, true); });
    }
    function menu(anchor) {
      var r = anchor.getBoundingClientRect();
      X.popup(r.left, r.bottom + 2, [
        { label: "Open file…", hint: ".html / .json", run: pick },
        { label: "Saved pages and exports…", run: listModal }
      ].concat(tabs().length ? [{ label: "Back to the charts", run: function () { show(null); } }] : []), "Static pages in tabs");
    }

    // ---------------------------------------------------------------- the top bar acts on the charts: show them first
    // A click on a desk control (symbol, timeframe, Alert, Replay, Layout...) while a page is in front brings Charts to
    // the front, then does what it does: nothing on the desk changes unseen. Pages, Settings and ? stay on the page.
    document.getElementById("top").addEventListener("click", function (e) {
      if (P.front == null) return;
      if (e.target.closest && e.target.closest("#btnPages, #btnSettings, #btnHelp")) return;
      if (e.target.closest && e.target.closest("button, input, select, .tb, [data-tf]")) show(null);
    }, true);

    // ---------------------------------------------------------------- drop a file anywhere
    function pageFiles(e) {
      var dt = e.dataTransfer;
      if (!dt || !dt.types || Array.prototype.indexOf.call(dt.types, "Files") < 0) return null;
      return dt;
    }
    document.addEventListener("dragover", function (e) { if (pageFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } });
    document.addEventListener("drop", function (e) {
      var dt = pageFiles(e); if (!dt) return;
      e.preventDefault();
      Array.prototype.forEach.call(dt.files, function (f) {
        if (/\.(html?|json)$/i.test(f.name)) upload(f).catch(function () { /* toasted */ });
        else X.toast(f.name + ": only .html pages or .json specs open as tabs", true);
      });
    });

    return {
      start: function (qs) {
        paint();
        var want = qs && qs.get("page");
        if (want) {
          var t = find(want);
          if (t) show(t.id);
          else open({ id: want, name: want, url: "/pages/" + encodeURIComponent(want) + ".html" });
        }
      },
      front: function () { return P.front; },
      open: open, close: close, show: show, upload: upload, menu: menu, list: listModal, paint: paint,
      debug: function () {
        return { tabs: tabs().map(function (t) { return { id: t.id, name: t.name, url: t.url }; }), front: P.front,
          frames: Object.keys(P.frames), opened: JSON.parse(JSON.stringify(P.opened)) };
      }
    };
  }
  window.ChartLabPages = { install: install };
})();
