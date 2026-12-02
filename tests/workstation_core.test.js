// node --test tests/workstation_core.test.js   (run by tests/test_workstation_page.py too)
// The workstation core: every indicator is causal (cut test), the replay Folder builds a forming bar from the
// revealed M1 bars only, and times round-trip through the display zone.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const C = require(path.join(__dirname, "..", "assets", "workstation", "core.js"));

function walk(n, seed) {
  let s = seed || 7, p = 1.1;
  const rnd = () => { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
  const b = { t: [], o: [], h: [], l: [], c: [], v: [] };
  for (let i = 0; i < n; i++) {
    const o = p, c = +(p + (rnd() - 0.5) * 0.002).toFixed(5);
    const h = +(Math.max(o, c) + rnd() * 0.0008).toFixed(5), l = +(Math.min(o, c) - rnd() * 0.0008).toFixed(5);
    b.t.push(1700000000 + i * 900); b.o.push(o); b.h.push(h); b.l.push(l); b.c.push(c); b.v.push(Math.round(rnd() * 500));
    p = c;
  }
  return b;
}
function cut(b, k) { const o = {}; for (const key in b) o[key] = b[key].slice(0, k); return o; }

test("every indicator value at bar i reads bars 0..i only (cut test)", () => {
  const b = walk(400, 11);
  for (const id of Object.keys(C.INDICATORS)) {
    const ind = C.INDICATORS[id], full = ind.calc(b, ind.params);
    for (const k of [1, 2, 30, 61, 137, 260, 400]) {
      const part = ind.calc(cut(b, k), ind.params);
      full.forEach((s, j) => {
        for (let i = 0; i < k; i++) {
          assert.equal(part[j].values[i], s.values[i], `${id} ${s.key} at ${i} with the data cut at ${k}`);
        }
      });
    }
  }
});

test("a planted look-ahead is caught by the same cut test (audit power)", () => {
  const b = walk(200, 3);
  const leaky = (x) => x.c.map((v, i) => (i + 1 < x.c.length ? x.c[i + 1] : v));   // reads the next bar
  const full = leaky(b), part = leaky(cut(b, 100));
  let differs = false;
  for (let i = 0; i < 100; i++) if (part[i] !== full[i]) differs = true;
  assert.ok(differs);
});

test("indicators: known values", () => {
  const a = [1, 2, 3, 4, 5, 6];
  assert.deepEqual(C.sma(a, 3), [null, null, 2, 3, 4, 5]);
  assert.deepEqual(C.ema(a, 3).slice(2), [2, 3, 4, 5]);           // SMA seed, then k = 0.5
  assert.deepEqual(C.highest(a, 2), [null, 2, 3, 4, 5, 6]);
  const r = C.rsi([1, 2, 3, 4, 5, 6, 7], 3);
  assert.equal(r[3], 100);                                         // only gains
  const ha = C.heikinAshi([1], [3], [0], [2]);
  assert.deepEqual([ha.o[0], ha.c[0], ha.h[0], ha.l[0]], [1.5, 1.5, 3, 0]);
});

test("Heikin Ashi is causal", () => {
  const b = walk(120, 5), f = C.heikinAshi(b.o, b.h, b.l, b.c), p = C.heikinAshi(b.o.slice(0, 50), b.h.slice(0, 50), b.l.slice(0, 50), b.c.slice(0, 50));
  for (let i = 0; i < 50; i++) assert.equal(p.c[i], f.c[i]);
});

test("Folder: the forming bar is the revealed M1 of its bin, the closed bar the whole bin", () => {
  const m1 = walk(600, 9);
  m1.t = m1.t.map((_, i) => 1700000000 + i * 60);
  const bins = m1.t.map((t) => t - (t % 900));                     // M15 bins
  const f = new C.Folder(m1, bins);
  let lastClosed = null;
  for (let i = 0; i < m1.t.length; i++) {
    const r = f.push(i);
    const first = m1.t.findIndex((t, j) => bins[j] === bins[i]);
    const seg = { o: m1.o[first], h: Math.max(...m1.h.slice(first, i + 1)), l: Math.min(...m1.l.slice(first, i + 1)), c: m1.c[i] };
    assert.deepEqual([r.forming.time, r.forming.open, r.forming.high, r.forming.low, r.forming.close],
      [bins[i], seg.o, seg.h, seg.l, seg.c], `forming at M1 ${i}`);
    if (r.closed) {
      assert.equal(r.closed.time, bins[i - 1]);
      const s = bins.indexOf(bins[i - 1]);
      assert.equal(r.closed.high, Math.max(...m1.h.slice(s, i)));
      assert.equal(r.closed.close, m1.c[i - 1]);
      lastClosed = r.closed;
    }
  }
  assert.ok(lastClosed);
});

test("times round-trip through the display zone", () => {
  const t = 1796140800;                                            // 2026-12-01 16:00 UTC
  assert.equal(C.fmtTime(t, 0), "2026-12-01 16:00");
  assert.equal(C.fmtTime(t, C.TZ.MYT), "2026-12-02 00:00");
  assert.equal(C.parseTime("2026-12-02 00:00", C.TZ.MYT), t);
  assert.equal(C.parseTime("2026-12-01", 0), t - 16 * 3600);
  assert.ok(Number.isNaN(C.parseTime("yesterday", 0)));
  assert.equal(C.lastAtOrBefore([10, 20, 30], 25), 1);
  assert.equal(C.lastAtOrBefore([10, 20, 30], 5), -1);
});
