/* ChartLab workstation: the drawing style bar (round 7, owner 2026-12-10: "when draw rectangle and press on it no pop
 * up or anything to change its style or colour").
 *
 * Click a drawing (one selected) and a small bar floats over it, as in TradingView:
 *   line colour · fill colour + opacity (shapes with a fill) · text colour + size (text tools) · line width · line style
 *   · lock · delete · ⚙ every setting (a double-click on the drawing opens it too).
 * A change is an ordinary drawing change (lightweight-charts-drawing's `dm.update`): saved, undoable, sent to the other
 * charts and windows. New drawings of a tool start with the last style chosen for it (Q2, as TradingView): the plugin's
 * `setDefaultStyleOverride`; ⚙ "Reset to default" forgets it. The style keys are the plugin's own (`color`, `width`,
 * `lineStyle`, `fillBackground`, `backgroundColor`, `transparency` 0-100, `textColor`, `fontSize`, ...).
 *
 * Round 8 (owner 2026-12-10: "be able to transparent the line or turn it and keep fill or line only"): the line
 * pop-over has an opacity (the colour's alpha, rgba) and, for shapes with a fill, "draw the outline" on / off (off =
 * width 0: the plugin draws no stroke and still selects the shape by its edge). With the fill on / off a shape is line
 * only, fill only or both, and each tool remembers it. The bar starts with the timeframe the drawing was drawn on
 * (`tf`, stamped by app.js; "–" for drawings older than 0.20.0).
 */
(function () {
  "use strict";
  var PALETTE = ["#ffffff", "#d1d4dc", "#9598a1", "#5d606b", "#2a2e39", "#000000",
    "#f23645", "#ff9800", "#ffeb3b", "#4caf50", "#089981", "#00bcd4", "#2962ff", "#673ab7", "#9c27b0", "#e91e63",
    "#f7525f", "#ffb74d", "#fff176", "#81c784", "#4db6ac", "#4dd0e1", "#5b9cf6", "#9575cd", "#ba68c8", "#f06292",
    "#b22833", "#e65100", "#f57f17", "#388e3c", "#056656", "#0097a7", "#1848cc", "#512da8", "#7b1fa2", "#c2185b"];
  var WIDTHS = [1, 2, 3, 4];
  var LSTYLES = [["solid", "Solid"], ["dashed", "Dashed"], ["dotted", "Dotted"]];
  var LABELS = { color: "Line colour", width: "Line width", lineStyle: "Line style", fillBackground: "Fill",
    backgroundColor: "Fill colour", transparency: "Fill transparency (%)", textColor: "Text colour", fontSize: "Font size",
    extendLeft: "Extend left", extendRight: "Extend right", showLabels: "Labels", bold: "Bold", italic: "Italic",
    showPriceLabels: "Price labels", showLeftLabels: "Left labels", showRightLabels: "Right labels" };

  function install(X) {
    var $ = X.$, esc = X.esc, el = X.el;
    var DS = { cell: null, id: null, pop: null, lastOn: {} };     // lastOn: id -> the width before "no line"
    var bar = el("div", "dsbar hide"); bar.id = "dsBar";
    document.body.appendChild(bar);
    var pop = el("div", "dspop hide"); pop.id = "dsPop";
    document.body.appendChild(pop);

    // ------------------------------------------------------------ defaults for new drawings (Q2)
    function styles() { return X.drawStyles(); }
    if (X.DR && typeof X.DR.setDefaultStyleOverride === "function") {
      X.DR.setDefaultStyleOverride(function (kind) {
        var s = styles()[kind];
        return s && typeof s === "object" ? JSON.parse(JSON.stringify(s)) : {};
      });
    }
    function remember(kind, patch) {
      var all = styles(), cur = Object.assign({}, all[kind] || {});
      Object.keys(patch).forEach(function (k) { if (["text", "points"].indexOf(k) < 0) cur[k] = patch[k]; });
      all[kind] = cur; X.saveDrawStyles();
    }

    // ------------------------------------------------------------ colours
    function parseColor(c) {
      var m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(c || "").trim());
      if (m) {
        var h = m[1].length === 3 ? m[1].replace(/./g, function (x) { return x + x; }) : m[1];
        return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16), a: 1 };
      }
      m = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)$/i.exec(String(c || "").trim());
      if (m) return { r: +m[1], g: +m[2], b: +m[3], a: m[4] == null ? 1 : +m[4] };
      return null;
    }
    function hex(c) {
      var p = parseColor(c); if (!p) return "#2962ff";
      return "#" + [p.r, p.g, p.b].map(function (v) { var s = Math.round(v).toString(16); return s.length < 2 ? "0" + s : s; }).join("");
    }
    /** `hx` with the alpha `like` had (a gann box's rgba colour keeps its 0.8). */
    function withAlpha(hx, like) {
      var p = parseColor(like), q = parseColor(hx);
      if (!q || !p || p.a >= 1) return hx;
      return "rgba(" + q.r + "," + q.g + "," + q.b + "," + p.a + ")";
    }
    function isColorKey(k, v) { return /color$/i.test(k) && typeof v === "string" && !!parseColor(v); }
    /** `c` (any colour) at opacity `a` (0..1): hex when opaque, else rgba. */
    function atAlpha(c, a) {
      var q = parseColor(c); if (!q) return c;
      a = Math.max(0, Math.min(1, +a));
      return a >= 1 ? hex(c) : "rgba(" + q.r + "," + q.g + "," + q.b + "," + (Math.round(a * 100) / 100) + ")";
    }
    function alphaOf(c) { var p = parseColor(c); return p ? p.a : 1; }

    // ------------------------------------------------------------ the selected drawing
    function cur() {
      if (!DS.cell || !DS.id || !DS.cell.dm) return null;
      return DS.cell.dm.get(DS.id) || null;
    }
    function kindOf(d) { return d && d.kind; }
    function hasFill(d) { var s = d.style || {}; return "backgroundColor" in s || "fillBackground" in s; }
    function hasText(d) { var s = d.style || {}; return "textColor" in s || typeof d.text === "string"; }
    function hasLine(d) { var s = d.style || {}; return "color" in s; }
    /** A shape with a fill may drop its outline (fill only); a line drawing may not (it would vanish). */
    function canDropLine(d) { return hasFill(d) && "width" in (d.style || {}); }
    function lineOff(d) { return canDropLine(d) && +(d.style || {}).width === 0; }
    /** The width to come back to when the outline is turned on again: the tool's remembered one, else its own. */
    function onWidth(d) {
      if (+DS.lastOn[d.id] > 0) return +DS.lastOn[d.id];
      var mine = (styles()[d.kind] || {}).width;
      if (+mine > 0) return +mine;
      var f = X.DR && X.DR.factoryStyleFor ? (X.DR.factoryStyleFor(d.kind) || {}).width : null;
      return +f > 0 ? +f : 1;
    }
    /** The timeframe chip: what the drawing was drawn on (round 8), else "–". */
    function tfTitle(d) {
      if (!d.tf) return "Timeframe not recorded (drawn before ChartLab 0.20.0)";
      return "Drawn on " + d.tf + (d.at ? " · " + X.fmtTime(d.at) : "");
    }
    /** Change the selected drawing's style (one drawing change: saved, undoable, synced) and remember it for its tool. */
    function apply(patch, top) {
      var c = DS.cell, d = cur(); if (!c || !d) return;
      var nd = Object.assign({}, d, top || {}, { style: Object.assign({}, d.style || {}, patch || {}) });
      c.dm.update(nd);
      if (patch && Object.keys(patch).length) remember(d.kind, patch);
      paint();
    }

    // ------------------------------------------------------------ the bar
    function swatch(color, icon, title, key) {
      return "<button class='dsb sw' data-k='" + key + "' title='" + esc(title) + "'><span class='ic'>" + icon + "</span>" +
        "<i style='background:" + esc(color) + "'></i></button>";
    }
    function paint() {
      var d = cur();
      if (!d || d.hidden) { hide(); return; }
      var s = d.style || {}, h = "<span class='grip' title='Drag to move this bar'>⋮⋮</span>" +
        "<span class='tfchip" + (d.tf ? "" : " none") + "' title='" + esc(tfTitle(d)) + "'>" + esc(d.tf || "–") + "</span>";
      if (hasLine(d)) h += swatch(lineOff(d) ? "transparent" : s.color, "✎", "Line: colour, opacity" + (canDropLine(d) ? ", on / off" : ""), "color");
      if (hasFill(d)) h += swatch(s.fillBackground === false ? "transparent" : (s.backgroundColor || s.color), "◧",
        "Fill colour and opacity", "fill");
      if (hasText(d) && "textColor" in s) h += swatch(s.textColor, "T", "Text colour and size", "text");
      if ("width" in s || hasLine(d)) h += "<button class='dsb' data-k='width' title='Line width'>" + (lineOff(d) ? "<span class='n'>no line</span>" :
        "<span class='lw' style='height:" + Math.max(1, +s.width || 1) + "px'></span><span class='n'>" + (+s.width || 1) + "px</span>") + "</button>";
      if ("lineStyle" in s || hasLine(d)) h += "<button class='dsb' data-k='lineStyle' title='Line style'><span class='ls " + esc(s.lineStyle || "solid") + "'></span></button>";
      h += "<span class='sep'></span>" +
        "<button class='dsb' data-k='lock' title='" + (d.locked ? "Unlock" : "Lock") + "'>" + (d.locked ? "🔒" : "🔓") + "</button>" +
        "<button class='dsb' data-k='settings' title='Every setting (or double-click the drawing)'>⚙</button>" +
        "<button class='dsb del' data-k='delete' title='Delete (Del)'>🗑</button>";
      bar.innerHTML = h;
      Array.prototype.forEach.call(bar.querySelectorAll(".dsb"), function (b) {
        b.onclick = function (e) { e.stopPropagation(); act(b.dataset.k, b); };
      });
      bindGrip();
      bar.classList.remove("hide");
      place();
    }
    function act(k, b) {
      var d = cur(); if (!d) return;
      if (k === "color") linePop(b);
      else if (k === "fill") fillPop(b);
      else if (k === "text") textPop(b);
      else if (k === "width") listPop(b, WIDTHS.map(function (w) {
        return ["<span class='lw' style='height:" + w + "px'></span> " + w + " px", !lineOff(d) && w === (+d.style.width || 1), function () { apply({ width: w }); }];
      }).concat(canDropLine(d) ? [["<span class='n'>No line (fill only)</span>", lineOff(d), function () {
        if (+d.style.width > 0) DS.lastOn[d.id] = +d.style.width;
        apply({ width: 0 });
      }]] : []));
      else if (k === "lineStyle") listPop(b, LSTYLES.map(function (x) {
        return ["<span class='ls " + x[0] + "'></span> " + x[1], (d.style.lineStyle || "solid") === x[0], function () { apply({ lineStyle: x[0] }); }];
      }));
      else if (k === "lock") apply(null, { locked: !d.locked });
      else if (k === "delete") { closePop(); DS.cell.dm.remove(d.id); hide(); }
      else if (k === "settings") dialog();
    }
    /** Over the drawing (its box's top edge, centred), else under it, else the chart's top; always inside the chart. */
    function place() {
      var c = DS.cell, d = cur(); if (!c || !d || bar.classList.contains("hide")) return;
      var r = c.root.getBoundingClientRect(), bw = bar.offsetWidth, bh = bar.offsetHeight, box = boxOf(c, d), x, y;
      if (DS.moved) { x = r.left + DS.moved.x; y = r.top + DS.moved.y; }
      else if (box) {
        x = r.left + (box.x0 + box.x1) / 2 - bw / 2;
        y = r.top + box.y0 - bh - 10;
        if (y < r.top + 34) y = r.top + box.y1 + 10;
        if (y + bh > r.bottom - 34) y = r.top + 40;
      } else { x = r.left + (r.width - bw) / 2; y = r.top + 40; }
      x = Math.max(r.left + 4, Math.min(r.right - bw - 64, x)); y = Math.max(r.top + 4, Math.min(r.bottom - bh - 30, y));
      bar.style.left = Math.round(x) + "px"; bar.style.top = Math.round(y) + "px";
    }
    function boxOf(c, d) {
      var pts = d.points || [], xs = [], ys = [], ts = c.chart.timeScale(), off = X.off();
      pts.forEach(function (p) {
        if (typeof p.time === "number") { var x = c.xOf(p.time - off); if (x === null) x = ts.timeToCoordinate(p.time); if (x !== null) xs.push(x); }
        if (isFinite(p.price)) { var y = c.series.priceToCoordinate(p.price); if (y !== null) ys.push(y); }
      });
      if (!ys.length) return null;
      var W = c.chEl.clientWidth;
      return { x0: xs.length ? Math.max(0, Math.min.apply(null, xs)) : 0, x1: xs.length ? Math.min(W - 60, Math.max.apply(null, xs)) : W - 60,
        y0: Math.min.apply(null, ys), y1: Math.max.apply(null, ys) };
    }
    function bindGrip() {
      var g = bar.querySelector(".grip"); if (!g) return;
      g.onpointerdown = function (e) {
        e.preventDefault(); e.stopPropagation();
        var c = DS.cell, r = c.root.getBoundingClientRect(), b = bar.getBoundingClientRect(), dx = e.clientX - b.left, dy = e.clientY - b.top;
        try { g.setPointerCapture(e.pointerId); } catch (x) { /* old */ }
        g.onpointermove = function (ev) {
          DS.moved = { x: ev.clientX - dx - r.left, y: ev.clientY - dy - r.top }; place();
        };
        g.onpointerup = function () { g.onpointermove = g.onpointerup = null; };
      };
    }
    function hide() { bar.classList.add("hide"); closePop(); }

    // ------------------------------------------------------------ pop-overs
    function closePop() { pop.classList.add("hide"); pop.innerHTML = ""; DS.pop = null; }
    function openPop(anchor, html, bind) {
      pop.innerHTML = html; pop.classList.remove("hide");
      var r = anchor.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
      var y = r.bottom + 6; if (y + h > innerHeight - 6) y = r.top - h - 6;
      pop.style.left = Math.max(6, Math.min(innerWidth - w - 6, r.left)) + "px"; pop.style.top = Math.max(6, y) + "px";
      DS.pop = anchor;
      if (bind) bind(pop);
    }
    function paletteHtml(color) {
      var hx = hex(color).toLowerCase();
      return "<div class='pal'>" + PALETTE.map(function (c) {
        return "<a class='c" + (c.toLowerCase() === hx ? " on" : "") + "' data-c='" + c + "' style='background:" + c + "' title='" + c + "'></a>";
      }).join("") + "</div><div class='custom'><label>Custom <input type='color' value='" + hx + "'></label></div>";
    }
    function bindPalette(w, fn) {
      Array.prototype.forEach.call(w.querySelectorAll(".pal .c"), function (a) { a.onclick = function () { fn(a.dataset.c); }; });
      var inp = w.querySelector(".custom input"); if (inp) inp.onchange = function () { fn(inp.value); };   // once, when picked
    }
    /** The line: on / off (shapes with a fill), colour, opacity. A colour or opacity picked turns the line on. */
    function linePop(anchor) {
      var d = cur(), s = d.style, op = Math.round(alphaOf(s.color) * 100), can = canDropLine(d), off = lineOff(d);
      openPop(anchor, "<div class='hd'>Line</div>" +
        (can ? "<label class='ck'><input type='checkbox' id='dsLineOn'" + (off ? "" : " checked") + "> draw the outline</label>" : "") +
        paletteHtml(s.color) +
        "<div class='op'>Opacity <input type='range' id='dsLop' min='0' max='100' value='" + op + "'> <span id='dsLopV'>" + op + "%</span></div>",
        function (w) {
          function on(p) { var x = cur(); if (lineOff(x)) p.width = onWidth(x); if ($("dsLineOn")) $("dsLineOn").checked = true; return p; }
          bindPalette(w, function (c) { var x = cur(); apply(on({ color: atAlpha(c, alphaOf(x.style.color)) })); });
          if ($("dsLineOn")) $("dsLineOn").onchange = function () {
            var x = cur();
            if (!$("dsLineOn").checked && +x.style.width > 0) DS.lastOn[x.id] = +x.style.width;
            apply($("dsLineOn").checked ? { width: onWidth(x) } : { width: 0 });
          };
          $("dsLop").oninput = function () { $("dsLopV").textContent = $("dsLop").value + "%"; };
          $("dsLop").onchange = function () { var x = cur(); apply(on({ color: atAlpha(x.style.color, +$("dsLop").value / 100) })); };
        });
    }
    function fillPop(anchor) {
      var d = cur(), s = d.style, on = s.fillBackground !== false, op = 100 - (s.transparency == null ? 92 : +s.transparency);
      openPop(anchor, "<div class='hd'>Fill</div><label class='ck'><input type='checkbox' id='dsFillOn'" + (on ? " checked" : "") + "> fill the shape</label>" +
        paletteHtml(s.backgroundColor || s.color) +
        "<div class='op'>Opacity <input type='range' id='dsOp' min='0' max='100' value='" + Math.round(op) + "'> <span id='dsOpV'>" + Math.round(op) + "%</span></div>",
        function (w) {
          bindPalette(w, function (c) { apply({ backgroundColor: withAlpha(c, s.backgroundColor), fillBackground: true }); $("dsFillOn").checked = true; });
          $("dsFillOn").onchange = function () { apply({ fillBackground: $("dsFillOn").checked }); };
          $("dsOp").oninput = function () { $("dsOpV").textContent = $("dsOp").value + "%"; };
          $("dsOp").onchange = function () { apply({ transparency: 100 - +$("dsOp").value, fillBackground: true }); $("dsFillOn").checked = true; };
        });
    }
    function textPop(anchor) {
      var d = cur(), s = d.style;
      openPop(anchor, "<div class='hd'>Text</div>" + paletteHtml(s.textColor) +
        ("fontSize" in s ? "<div class='op'>Size <select id='dsFs'>" + [10, 11, 12, 14, 16, 20, 24, 28, 32, 40].map(function (n) {
          return "<option" + (+s.fontSize === n ? " selected" : "") + ">" + n + "</option>"; }).join("") + "</select></div>" : ""),
        function (w) {
          bindPalette(w, function (c) { apply({ textColor: c }); });
          if ($("dsFs")) $("dsFs").onchange = function () { apply({ fontSize: +$("dsFs").value }); };
        });
    }
    function listPop(anchor, items) {
      openPop(anchor, items.map(function (it, i) { return "<div class='it" + (it[1] ? " on" : "") + "' data-i='" + i + "'>" + it[0] + "</div>"; }).join(""),
        function (w) {
          Array.prototype.forEach.call(w.querySelectorAll(".it"), function (x) { x.onclick = function () { items[+x.dataset.i][2](); closePop(); }; });
        });
    }

    // ------------------------------------------------------------ every setting
    function label(k) { return LABELS[k] || k.replace(/([A-Z])/g, " $1").replace(/^./, function (c) { return c.toUpperCase(); }); }
    function dialog() {
      var c = DS.cell, d = cur(); if (!d) return;
      closePop();
      var orig = JSON.parse(JSON.stringify(d)), s = d.style || {}, rows = [];
      if (typeof d.text === "string") rows.push("<span>Text</span><textarea data-top='text' rows='3'>" + esc(d.text) + "</textarea>");
      Object.keys(s).forEach(function (k) {
        var v = s[k];
        if (isColorKey(k, v) && k === "color") rows.push("<span>" + esc(label(k)) + "</span><span><input type='color' data-k='" + k + "' value='" + hex(v) + "'>" +
          " opacity <input type='number' data-alpha='color' min='0' max='100' value='" + Math.round(alphaOf(v) * 100) + "' style='width:60px'> %</span>");
        else if (isColorKey(k, v)) rows.push("<span>" + esc(label(k)) + "</span><span><input type='color' data-k='" + k + "' value='" + hex(v) + "'></span>");
        else if (k === "lineStyle") rows.push("<span>" + esc(label(k)) + "</span><select data-k='lineStyle'>" + LSTYLES.map(function (x) {
          return "<option value='" + x[0] + "'" + (v === x[0] ? " selected" : "") + ">" + x[1] + "</option>"; }).join("") + "</select>");
        else if (typeof v === "boolean") rows.push("<span>" + esc(label(k)) + "</span><label class='ck'><input type='checkbox' data-k='" + k + "'" + (v ? " checked" : "") + "> on</label>");
        else if (typeof v === "number" && isFinite(v)) rows.push("<span>" + esc(label(k)) + "</span><span><input type='number' data-k='" + k + "' value='" + v + "' style='width:80px'" +
          (k === "transparency" ? " min='0' max='100'" : k === "width" ? " min='" + (canDropLine(d) ? 0 : 1) + "' max='10'" : "") + ">" +
          (k === "width" && canDropLine(d) ? " <span class='muted small'>0 = no line (fill only)</span>" : "") + "</span>");
      });
      X.modal((X.kindLabel(d.kind) || d.kind) + " · " + (d.tf ? "drawn on " + d.tf : "timeframe not recorded") + " · settings",
        "<div class='form dsform'>" + rows.join("") + "</div>" +
        "<p class='muted small'>Changes show at once. New " + esc(X.kindLabel(d.kind) || d.kind) + " drawings start with the style you apply here.</p>" +
        "<p><button class='tb on' id='dsOk'>Apply</button> <button class='tb' id='dsCancel'>Cancel</button> " +
        "<button class='tb' id='dsReset' title='The tool&#39;s own style; new drawings of this tool start with it again'>Reset to default</button></p>");
      var body = $("mBody");
      function read() {
        var st = Object.assign({}, cur().style || {}), top = {};
        Array.prototype.forEach.call(body.querySelectorAll("[data-k]"), function (e) {
          var k = e.dataset.k;
          if (e.type === "checkbox") st[k] = e.checked;
          else if (e.type === "color") {
            var a = body.querySelector("[data-alpha='" + k + "']");
            st[k] = a && isFinite(+a.value) && a.value !== "" ? atAlpha(e.value, +a.value / 100) : withAlpha(e.value, orig.style[k]);
          }
          else if (e.type === "number") { var n = +e.value; if (isFinite(n)) st[k] = n; }
          else st[k] = e.value;
        });
        Array.prototype.forEach.call(body.querySelectorAll("[data-top]"), function (e) { top[e.dataset.top] = e.value; });
        return { style: st, top: top };
      }
      function preview() {                                 // shown at once, saved once on Apply
        var r = read(); c.suppress++;
        try { c.dm.update(Object.assign({}, cur(), r.top, { style: r.style })); } finally { c.suppress--; }
      }
      Array.prototype.forEach.call(body.querySelectorAll("[data-k],[data-top],[data-alpha]"), function (e) { e.oninput = e.onchange = preview; });
      var done = false;
      function restore() { if (done) return; done = true; c.suppress++; try { c.dm.update(orig); } finally { c.suppress--; } }
      $("dsCancel").onclick = function () { restore(); X.closeModal(); paint(); };
      $("dsOk").onclick = function () {
        var r = read(); done = true;
        c.suppress++; try { c.dm.update(orig); } finally { c.suppress--; }      // one undo step from the original
        c.dm.update(Object.assign({}, orig, r.top, { style: r.style }));
        var changed = {};
        Object.keys(r.style).forEach(function (k) { if (JSON.stringify(r.style[k]) !== JSON.stringify(orig.style[k])) changed[k] = r.style[k]; });
        if (Object.keys(changed).length) remember(d.kind, changed);
        X.closeModal(); paint();
      };
      $("dsReset").onclick = function () {
        var f = X.DR && X.DR.factoryStyleFor ? X.DR.factoryStyleFor(d.kind) : null;
        delete styles()[d.kind]; X.saveDrawStyles(); done = true;
        c.suppress++; try { c.dm.update(orig); } finally { c.suppress--; }
        if (f) c.dm.update(Object.assign({}, orig, { style: f }));
        X.closeModal(); paint();
      };
      DS.dialogOpen = { restore: restore };
    }
    /** The modal closes (Esc, ✕, Apply, Cancel): an un-applied preview goes back. */
    DS.onModalClose = function () { var o = DS.dialogOpen; DS.dialogOpen = null; if (o) o.restore(); };

    // ------------------------------------------------------------ wiring (app.js calls these)
    /** A chart's drawing selection changed. */
    DS.selection = function (c) {
      var sel = c.dm ? c.dm.selection() : [];
      if (c.dm && c.dm.tool()) { if (DS.cell === c) { DS.cell = null; DS.id = null; } hide(); return; }   // placing points
      if (sel.length === 1) {
        if (DS.cell !== c || DS.id !== sel[0]) DS.moved = null;
        DS.cell = c; DS.id = sel[0]; paint();
      } else if (DS.cell === c || !DS.cell) { DS.cell = sel.length ? c : null; DS.id = null; hide(); }
    };
    /** Something moved (a drawing dragged, the chart scrolled): keep the bar over the drawing, or drop it. */
    DS.follow = function (c) {
      if (c !== DS.cell) return;
      var d = cur();
      if (!d) { hide(); return; }
      if (!bar.classList.contains("hide")) { place(); }
    };
    DS.changed = function (c) { if (c === DS.cell && cur() && !bar.classList.contains("hide")) paint(); else if (c === DS.cell && !cur()) hide(); };
    DS.dblclick = function (c) {
      var sel = c.dm ? c.dm.selection() : [];
      if (sel.length !== 1) return false;
      var d = c.dm.get(sel[0]); if (!d || typeof d.text === "string") return false;   // a text tool edits its text
      DS.cell = c; DS.id = sel[0]; dialog(); return true;
    };
    DS.hide = function () { DS.cell = null; DS.id = null; hide(); };
    DS.onKey = function (e) { if (e.key === "Escape" && !pop.classList.contains("hide")) { closePop(); return true; } return false; };
    document.addEventListener("pointerdown", function (e) {
      if (!pop.classList.contains("hide") && !pop.contains(e.target) && !(DS.pop && DS.pop.contains(e.target))) closePop();
    }, true);
    window.addEventListener("resize", function () { place(); });
    DS.debug = function () {
      var d = cur();
      return { shown: !bar.classList.contains("hide"), id: DS.id, kind: d ? d.kind : null, style: d ? d.style : null,
        buttons: Array.prototype.map.call(bar.querySelectorAll(".dsb"), function (b) { return b.dataset.k; }),
        pop: !pop.classList.contains("hide"), defaults: JSON.parse(JSON.stringify(styles())),
        rect: bar.classList.contains("hide") ? null : (function () { var r = bar.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; })() };
    };
    return DS;
  }
  window.ChartLabDrawStyle = { install: install };
})();
