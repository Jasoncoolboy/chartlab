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
  assert.equal(C.lowerBound([10, 20, 30], 20), 1);
  assert.equal(C.lowerBound([10, 20, 30], 31), 3);
});

// ---------------------------------------------------------------- v0.6: clocks, sessions, levels, practice trades
const U = (s) => Date.parse(s + "Z") / 1000;                       // "YYYY-MM-DDTHH:MM" UTC -> epoch seconds

test("server clock: UTC+3 during US DST, UTC+2 outside; switches at 07:00Z / 06:00Z", () => {
  assert.equal(C.serverOffset(U("2026-07-01T12:00")), 3 * 3600);
  assert.equal(C.serverOffset(U("2026-01-15T12:00")), 2 * 3600);
  assert.equal(C.serverOffset(U("2026-03-08T06:59")), 2 * 3600);   // 2nd Sunday of March 2026 = the 8th
  assert.equal(C.serverOffset(U("2026-03-08T07:00")), 3 * 3600);
  assert.equal(C.serverOffset(U("2025-11-02T05:59")), 3 * 3600);   // 1st Sunday of November 2025 = the 2nd
  assert.equal(C.serverOffset(U("2025-11-02T06:00")), 2 * 3600);
});

test("market zones: London follows the EU rule, Tokyo never shifts", () => {
  assert.equal(C.zoneOffset("Europe/London", U("2026-03-29T00:59")), 0);
  assert.equal(C.zoneOffset("Europe/London", U("2026-03-29T01:00")), 3600);
  assert.equal(C.zoneOffset("Asia/Tokyo", U("2026-07-01T00:00")), 9 * 3600);
  assert.equal(C.wallToUtc("Europe/London", 2026, 7, 1, 8, 0), U("2026-07-01T07:00"));
  assert.equal(C.wallToUtc("America/New_York", 2026, 1, 15, 8, 0), U("2026-01-15T13:00"));
});

test("period ends: next server midnight, Sunday-to-Sunday weeks, server months", () => {
  // D1 opening Monday 2026-07-06 00:00 server (21:00Z Sunday) ends 21:00Z Monday
  assert.equal(C.periodEnd("D1", U("2026-07-05T21:00")), U("2026-07-06T21:00"));
  // the Friday before the March 2026 switch: opens 22:00Z Thursday, ends 22:00Z Friday (the switch is on Sunday)
  assert.equal(C.periodEnd("D1", U("2026-03-05T22:00")), U("2026-03-06T22:00"));
  // W1 opening Sunday 2026-03-08 00:00 server = 22:00Z Sat (UTC+2) ends Sunday 03-15 00:00 server = 21:00Z Sat (UTC+3)
  assert.equal(C.periodEnd("W1", U("2026-03-07T22:00")), U("2026-03-14T21:00"));
  assert.equal(C.periodEnd("MN", U("2026-06-30T21:00")), U("2026-07-31T21:00"));
});

function sessionBars(fromIso, days, step) {
  const b = { t: [], o: [], h: [], l: [], c: [], v: [] };
  let p = 1.1, s = 3;
  const rnd = () => { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
  for (let t = U(fromIso); t < U(fromIso) + days * 86400; t += step) {
    const o = p, c = +(p + (rnd() - 0.5) * 0.001).toFixed(5);
    b.t.push(t); b.o.push(o); b.c.push(c); b.h.push(Math.max(o, c) + rnd() * 0.0003); b.l.push(Math.min(o, c) - rnd() * 0.0003);
    b.v.push(1);
    p = c;
  }
  return b;
}

test("session boxes: local market hours across a DST switch, the range of the bars inside", () => {
  const b = sessionBars("2026-03-25T00:00", 8, 900);               // London switches on 2026-03-29
  const all = C.sessionBoxes(b, C.SESSIONS, 900), boxes = all.filter((x) => x.id === "london");
  const before = boxes.find((x) => x.start === U("2026-03-27T08:00"));
  const after = boxes.find((x) => x.start === U("2026-03-30T07:00"));
  assert.ok(before && after, "08:00 London = 08:00Z before the switch, 07:00Z after");
  assert.equal(before.end - before.start, 9 * 3600);
  const i = b.t.indexOf(before.start), j = b.t.indexOf(before.end);
  assert.equal(before.high, Math.max(...b.h.slice(i, j)));
  assert.equal(before.low, Math.min(...b.l.slice(i, j)));
  assert.ok(all.every((x) => x.id !== "sydney"), "Sydney is off by default");
  assert.ok(all.some((x) => x.id === "tokyo" && x.start === U("2026-03-30T00:00")), "09:00 Tokyo = 00:00Z");
});

test("session boxes are causal: a box built from the first k bars reads those bars only", () => {
  const b = sessionBars("2026-05-04T00:00", 5, 900), full = C.sessionBoxes(b, C.SESSIONS, 900);
  let checked = 0;
  for (const k of [10, 37, 99, 200, 333]) {
    const part = cut(b, k);
    for (const p of C.sessionBoxes(part, C.SESSIONS, 900)) {
      const i = C.lowerBound(part.t, p.start), j = C.lowerBound(part.t, p.end);
      assert.equal(p.high, Math.max(...part.h.slice(i, j)), "only the bars handed in");
      assert.equal(p.low, Math.min(...part.l.slice(i, j)));
      const f = full.find((x) => x.id === p.id && x.start === p.start);
      if (p.done) assert.deepEqual([p.high, p.low], [f.high, f.low], "a finished box never changes");
      checked++;
    }
  }
  assert.ok(checked > 10);
});

test("previous-period levels: complete periods only; the forming one is never read (planted leak as control)", () => {
  // D1 bars on the server calendar: each opens at 21:00Z (US summer); Mon 07-06 .. Fri 07-10, Mon 07-13, Tue 07-14
  const P = { t: [], h: [], l: [] };
  for (const d of ["2026-07-05", "2026-07-06", "2026-07-07", "2026-07-08", "2026-07-09", "2026-07-12"]) {
    P.t.push(U(d + "T21:00")); P.h.push(1.2 + P.t.length / 100); P.l.push(1.1 - P.t.length / 100);
  }
  const now = U("2026-07-13T10:00");                                // Monday 13:00 server: Monday's bar is forming
  const segs = C.periodLevels(P, "D1", now);
  assert.equal(segs.length, 5, "Mon..Fri complete, Monday 07-13 forming");
  const fri = segs[4], thu = segs[3];
  assert.deepEqual([fri.from, fri.to, fri.high, fri.low], [U("2026-07-12T21:00"), null, P.h[4], P.l[4]], "Friday's levels on Monday");
  assert.deepEqual([thu.from, thu.to], [U("2026-07-09T21:00"), U("2026-07-12T21:00")], "Thursday's run through Friday");
  assert.ok(segs.every((s) => s.src < U("2026-07-12T21:00")), "the forming Monday bar is not read");
  // cut test: a later bar in the input changes nothing at `now`
  const longer = { t: P.t.concat([U("2026-07-13T21:00")]), h: P.h.concat([9]), l: P.l.concat([0]) };
  assert.deepEqual(C.periodLevels(longer, "D1", now), segs);
  // control: a planted leak (reading as if a day later) changes the answer, so the cut test has power
  assert.notDeepEqual(C.periodLevels(P, "D1", now + 86400), segs);
});

const COST = { pip: 0.0001, spread: 0.5, slip: 0.1, comm: [0.5, 0] };   // pips: spread 0.5, slippage 0.1 a fill, commission 0.5
const close = (a, b) => Math.abs(a - b) < 1e-9;

test("practice: a long market order fills at the ask of the next open, stops on the bid, costs come off", () => {
  const p = new C.Practice(COST);
  p.place({ symbol: "EURUSD", side: 1, type: "market", sl: 1.0990, tp: 1.1030, at: 120 });
  const bars = [{ t: 60, o: 1.1000, h: 1.1010, l: 1.0995, c: 1.1005 }, { t: 120, o: 1.1005, h: 1.1010, l: 1.1000, c: 1.1008 },
    { t: 180, o: 1.1008, h: 1.1012, l: 1.0985, c: 1.0990 }];
  const ev = [].concat(...bars.map((b) => p.bar("EURUSD", b)));
  assert.deepEqual(ev.map((e) => e.type), ["fill", "exit"]);
  const o = p.orders[0];
  assert.equal(o.fill.t, 120, "placed at cursor 120: fills in the bar opening at 120, not the one before");
  assert.ok(close(o.fill.price, 1.10055), "ask = bid open + spread");
  assert.deepEqual([o.exit.reason, o.exit.price], ["stop", 1.0990]);
  const risk = (1.10055 - 1.0990) / 0.0001, gross = (1.0990 - 1.10055) / 0.0001;
  assert.ok(close(o.netR, (gross - 0.5 - 2 * 0.1) / risk), "commission + 2 market fills");
});

test("practice: a short's target triggers on the ASK; a limit fill is checked against its stop only, in its bar", () => {
  const p = new C.Practice(COST);
  p.place({ symbol: "X", side: -1, type: "limit", price: 1.1020, sl: 1.1040, tp: 1.0990, at: 0 });
  let ev = p.bar("X", { t: 0, o: 1.1010, h: 1.1021, l: 1.0980, c: 1.0995 });   // fills, then dips below the target
  assert.deepEqual(ev.map((e) => e.type), ["fill"], "no target in the fill bar");
  assert.equal(p.orders[0].fill.price, 1.1020);
  ev = p.bar("X", { t: 60, o: 1.0995, h: 1.0996, l: 1.09897, c: 1.0992 });     // bid 1.09897 <= target, ask 1.09902 > it
  assert.equal(ev.length, 0, "the bid touching the target is not enough for a short");
  ev = p.bar("X", { t: 120, o: 1.0993, h: 1.0994, l: 1.09890, c: 1.0991 });    // ask 1.09895 <= 1.0990
  assert.deepEqual(ev.map((e) => [e.type, e.reason, e.price]), [["exit", "target", 1.0990]]);
  assert.ok(close(p.orders[0].netR, (30 - 0.5) / 20), "a limit in and a limit out: no slippage");
});

test("practice: gaps fill at the open; stop and target in one bar = the stop; rejects; stats", () => {
  const p = new C.Practice(COST);
  p.place({ symbol: "X", side: 1, type: "stop", price: 1.1010, sl: 1.1000, tp: 1.1030, at: 0 });
  p.place({ symbol: "X", side: 1, type: "market", sl: 1.1000, tp: 1.1001, at: 0 });           // target below the fill
  p.place({ symbol: "X", side: 1, type: "market", sl: 1.0950, tp: 1.1100, at: 0 });
  p.bar("X", { t: 0, o: 1.1015, h: 1.1020, l: 1.1012, c: 1.1018 });                            // buy stop gapped over
  assert.ok(close(p.orders[0].fill.price, 1.10155), "a buy stop gapped over fills at the open ask");
  assert.equal(p.orders[1].status, "rejected");
  p.bar("X", { t: 60, o: 1.0995, h: 1.1040, l: 1.0990, c: 1.1000 });                           // gap below the stop
  assert.deepEqual([p.orders[0].exit.reason, p.orders[0].exit.price], ["stop", 1.0995], "gap through the stop: the open");
  p.bar("X", { t: 120, o: 1.1000, h: 1.1150, l: 1.0900, c: 1.1000 });                          // both levels: the stop
  assert.equal(p.orders[2].exit.reason, "stop");
  const s = p.stats();
  assert.deepEqual([s.n, s.wins, s.winRate], [2, 0, 0]);
  assert.ok(close(s.maxDD, -s.netR));
  assert.throws(() => p.place({ symbol: "X", side: 1, type: "limit", price: 1.1, sl: 1.2, at: 0 }), /wrong side/);
  assert.throws(() => p.place({ symbol: "X", side: 1, type: "market", at: 0 }), /stop/);
});

test("practice: stop / target in pips resolve at the fill (market) or the order price (pending)", () => {
  const p = new C.Practice(COST);
  const m = p.place({ symbol: "X", side: -1, type: "market", slPips: 15, tpPips: 30, at: 0 });
  const l = p.place({ symbol: "X", side: 1, type: "limit", price: 1.0950, slPips: 10, tpPips: 20, at: 0 });
  assert.equal(m.sl, null);
  assert.ok(close(l.sl, 1.0940) && close(l.tp, 1.0970));
  p.bar("X", { t: 0, o: 1.1000, h: 1.1005, l: 1.0990, c: 1.1001 });
  assert.ok(close(m.sl, 1.1015) && close(m.tp, 1.0970), "a short's stop above its bid fill");
});

test("practice is causal: the events up to bar k are the same with or without the bars after it", () => {
  const b = walk(500, 21), bars = b.t.map((t, i) => ({ t: t, o: b.o[i], h: b.h[i], l: b.l[i], c: b.c[i] }));
  const run = (n) => {
    const p = new C.Practice(COST), ev = [];
    bars.slice(0, n).forEach((x, i) => {
      if (i % 25 === 0) p.place({ symbol: "S", side: i % 50 ? 1 : -1, type: "market", at: x.t,
        sl: x.o + (i % 50 ? -0.0015 : 0.0015), tp: x.o + (i % 50 ? 0.0025 : -0.0025) });
      ev.push(...p.bar("S", x));
    });
    return ev;
  };
  const full = run(500);
  assert.ok(full.filter((e) => e.type === "exit").length > 5);
  for (const k of [40, 133, 271, 499]) {
    const tk = bars[k - 1].t, part = run(k);
    assert.deepEqual(part.map((e) => [e.type, e.id, e.t, e.price]), full.filter((e) => e.t <= tk).map((e) => [e.type, e.id, e.t, e.price]));
  }
});

test("the magnet: the bar containing t, its nearest O/H/L/C within the reach, fast (round 5, B2)", () => {
  const b = walk(100000, 5), step = 900;
  const yOf = (p) => (1.2 - p) * 100000;                  // 1 pip = 1 px
  const i = 4321, t = b.t[i] + 300;
  // 10 px above the high -> the high
  let r = C.snapBar(b, t, yOf(b.h[i]) - 10, yOf, step, 20);
  assert.equal(r.i, i); assert.equal(r.price, b.h[i]); assert.ok(Math.abs(r.dist - 10) < 1e-6);
  // 30 px above it: outside a 20 px reach (weak) -> nothing; no reach (strong) -> still the high
  assert.equal(C.snapBar(b, t, yOf(b.h[i]) - 30, yOf, step, 20), null);
  assert.equal(C.snapBar(b, t, yOf(b.h[i]) - 30, yOf, step, null).price, b.h[i]);
  // the low, the close and the open are found too
  for (const k of ["l", "c", "o"]) {
    const v = b[k][i], others = ["h", "l", "c", "o"].filter((x) => x !== k).map((x) => b[x][i]);
    if (others.some((o) => Math.abs(yOf(o) - yOf(v)) < 3)) continue;   // two prices on one pixel: either is right
    assert.equal(C.snapBar(b, t, yOf(v) + 1, yOf, step, 20).price, v);
  }
  // before the first bar, and after the last bar has ended (whitespace): no snap
  assert.equal(C.snapBar(b, b.t[0] - 1, 0, yOf, step, null), null);
  assert.equal(C.snapBar(b, b.t[b.t.length - 1] + step, 0, yOf, step, null), null);
  // an off-screen price is skipped, not taken
  assert.equal(C.snapBar(b, t, yOf(b.h[i]), (p) => (p === b.h[i] ? null : yOf(p)), step, null).price !== b.h[i], true);
  // speed: 100,000 bars, 20,000 lookups well under a millisecond each
  const t0 = process.hrtime.bigint();
  for (let k = 0; k < 20000; k++) C.snapBar(b, b.t[(k * 4999) % b.t.length] + 10, 500, yOf, step, 20);
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  assert.ok(ms / 20000 < 0.05, `${(ms / 20000).toFixed(4)} ms a lookup`);
});

// ---- round 5, Phase 2: the O(n) rolling maths equal the plain loops they replaced (100,000 bars, three price levels)
function naiveWma(a, n) { const d = n * (n + 1) / 2; return a.map((_, i) => { if (i < n - 1) return null; let s = 0; for (let j = 0; j < n; j++) s += a[i - j] * (n - j); return s / d; }); }
function naiveSd(a, n, m) { return a.map((_, i) => { if (m[i] === null) return null; let s = 0; for (let j = i - n + 1; j <= i; j++) s += (a[j] - m[i]) ** 2; return Math.sqrt(s / n); }); }
function naiveExt(a, n, hi) { return a.map((_, i) => { if (i < n - 1) return null; let m = hi ? -Infinity : Infinity; for (let j = i - n + 1; j <= i; j++) m = hi ? Math.max(m, a[j]) : Math.min(m, a[j]); return m; }); }
function scaled(b, k) { return b.c.map((x) => +(x * k).toFixed(5)); }

test("O(n) wma / stdev / highest / lowest = the plain loops, 100,000 bars at 1.1, 150 and 95,000", () => {
  const b = walk(100000, 9);
  for (const k of [1, 136, 86000]) {
    const a = scaled(b, k), scale = Math.max(...a);
    for (const n of [2, 20, 50, 200]) {
      const w = C.wma(a, n), wr = naiveWma(a, n);
      const m = C.sma(a, n), sd = C.stdev(a, n, m), sr = naiveSd(a, n, m);
      const hh = C.highest(a, n), hr = naiveExt(a, n, true), ll = C.lowest(a, n), lr = naiveExt(a, n, false);
      let worstW = 0, worstS = 0;
      for (let i = 0; i < a.length; i++) {
        assert.equal(w[i] === null, wr[i] === null); assert.equal(sd[i] === null, sr[i] === null);
        if (wr[i] !== null) worstW = Math.max(worstW, Math.abs(w[i] - wr[i]));
        if (sr[i] !== null) worstS = Math.max(worstS, Math.abs(sd[i] - sr[i]));
        assert.equal(hh[i], hr[i]); assert.equal(ll[i], lr[i]);      // exact
      }
      assert.ok(worstW <= 1e-12 * scale, `wma n=${n} x${k}: ${worstW}`);
      assert.ok(worstS <= 1e-9 * scale, `stdev n=${n} x${k}: ${worstS}`);
    }
  }
});

test("decodeBin reads the server's binary bars (header, 8-byte aligned float64 arrays, nested bins)", () => {
  const head = Buffer.from(JSON.stringify({ symbol: "EURUSD", count: 3, arrays: [["t", 3], ["c", 3], ["bins.H1", 3]] }));
  const pad = (8 - ((4 + head.length) % 8)) % 8, hl = head.length + pad;
  const buf = new ArrayBuffer(4 + hl + 9 * 8), dv = new DataView(buf);
  dv.setUint32(0, hl, true);
  new Uint8Array(buf, 4, hl).set(Buffer.concat([head, Buffer.alloc(pad, 32)]));
  const vals = [1700000000, 1700000060, 1700000120, 1.08001, 1.0799999999999998, 1.08, 1699999200, 1699999200, 1700002800];
  vals.forEach((v, i) => dv.setFloat64(4 + hl + 8 * i, v, true));
  const j = C.decodeBin(buf);
  assert.deepEqual(j, { symbol: "EURUSD", count: 3, t: vals.slice(0, 3), c: vals.slice(3, 6), bins: { H1: vals.slice(6) } });
  assert.throws(() => C.decodeBin(buf.slice(0, buf.byteLength - 8)), /past the end/);
});

test("one-pass RSI = the two-array rma version, bit for bit", () => {
  const b = walk(20000, 3);
  for (const n of [1, 2, 14, 50]) {
    const a = b.c, up = [null], dn = [null];
    for (let i = 1; i < a.length; i++) { const d = a[i] - a[i - 1]; up.push(Math.max(d, 0)); dn.push(Math.max(-d, 0)); }
    const ru = C.rma(up, n), rd = C.rma(dn, n);
    const ref = a.map((_, k) => ru[k] === null || rd[k] === null ? null : rd[k] === 0 ? 100 : ru[k] === 0 ? 0 : 100 - 100 / (1 + ru[k] / rd[k]));
    assert.deepEqual(C.rsi(a, n), ref, `n=${n}`);
  }
});

// ---------------------------------------------------------------- round 5 Phase 3: the desk
test("tfParse / tfCanonical / tfLabel: typed text to timeframes (Python parity is in test_timeframes.py)", () => {
  assert.deepEqual(C.tfParse("90"), ["M90", "D90", "W90", "MN90"]);
  assert.deepEqual(C.tfParse("4h"), ["H4"]);
  assert.deepEqual(C.tfParse("3 months"), ["MN3"]);
  assert.deepEqual(C.tfParse("1y"), ["Y1"]);
  assert.deepEqual(C.tfParse("60"), ["H1", "D60", "W60", "Y5"]);
  assert.deepEqual(C.tfParse("abc"), []);
  assert.equal(C.tfCanonical("M240"), "H4");
  assert.equal(C.tfCanonical("MN12"), "Y1");
  assert.equal(C.tfCanonical("MN1"), "MN");
  assert.equal(C.tfCanonical("H30"), null);
  assert.equal(C.tfLabel("MN3"), "3 months");
  assert.equal(C.tfSeconds("MN3"), 3 * 30 * 86400);   // the page had read MN3 as 60 s
  assert.equal(C.tfSeconds("H4"), 14400);
});

test("barEnd: the bar's close on the server clock (DST both sides), shorter last bar of the day", () => {
  const utc = (s) => Date.parse(s) / 1000;
  // EURUSD H5 at server 20:00 (winter: UTC+2) ends at server midnight, not 01:00
  assert.equal(C.barEnd(utc("2026-01-14T18:00:00Z"), "H5"), utc("2026-01-14T22:00:00Z"));
  assert.equal(C.barEnd(utc("2026-01-14T08:00:00Z"), "H5"), utc("2026-01-14T13:00:00Z"));
  // D1 in summer (server UTC+3)
  assert.equal(C.barEnd(utc("2026-07-14T21:00:00Z"), "D1"), utc("2026-07-15T21:00:00Z"));
  // a quarter opening in winter and closing in summer: server 2026-01-01 00:00 -> 2026-04-01 00:00
  assert.equal(C.barEnd(utc("2025-12-31T22:00:00Z"), "MN3"), utc("2026-03-31T21:00:00Z"));
  assert.equal(C.barEnd(utc("2025-12-31T22:00:00Z"), "Y1"), utc("2026-12-31T22:00:00Z"));
  assert.equal(C.barEnd(utc("2026-01-04T22:00:00Z"), "W2"), utc("2026-01-18T22:00:00Z"));
  assert.equal(C.barEnd(utc("2026-01-05T22:00:00Z"), "D2"), null);        // trading days: not counted on the page
});

test("fmtCountdown, rangeFor and symbolSearch", () => {
  assert.equal(C.fmtCountdown(3725), "1:02:05");
  assert.equal(C.fmtCountdown(299), "4:59");
  assert.equal(C.fmtCountdown(9), "0:09");
  assert.equal(C.fmtCountdown(2 * 86400 + 3 * 3600 + 61), "2d 03:01");
  assert.equal(C.fmtCountdown(-5), "0:00");
  const last = Date.parse("2026-12-04T09:00:00Z") / 1000;
  assert.deepEqual(C.rangeFor("1D", last), { from: last - 86400, to: last, tf: "M1" });
  assert.deepEqual(C.rangeFor("YTD", last), { from: Date.parse("2026-01-01T00:00:00Z") / 1000, to: last, tf: "D1" });
  assert.equal(C.rangeFor("All", last).from, null);
  assert.equal(C.rangeFor("nope", last), null);
  const L = ["EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "EURGBP", "AUDUSD", "BTCUSD"].map((s) => ({ symbol: s }));
  const names = (q, r) => C.symbolSearch(L, q, r).map((s) => s.symbol);
  assert.deepEqual(names("EUR"), ["EURUSD", "EURGBP"]);                     // prefix, list order
  assert.deepEqual(names("usd").slice(0, 2), ["USDJPY", "EURUSD"]);           // prefix first, then where it appears (ties: list order)
  assert.deepEqual(names("GBP"), ["GBPUSD", "EURGBP"]);
  assert.deepEqual(names("EURUSD"), ["EURUSD"]);
  assert.deepEqual(names("", ["XAUUSD", "GBPUSD"]).slice(0, 3), ["XAUUSD", "GBPUSD", "EURUSD"]);   // recent first
  assert.deepEqual(names("zz"), []);
});

test("Folder with a head: a bar longer than the M1 buffer folds to the same bar as all of its M1", () => {
  const b = walk(6000, 5), bins = b.t.map(() => b.t[0]);                             // every M1 in one long bin (a quarter, a year)
  const cut = 4000;                                     // the buffer starts here; the head is everything before it
  const all = new C.Folder(b, bins);
  let want; for (let i = 0; i < b.t.length; i++) want = all.push(i).forming;
  const head = { t: bins[0], o: b.o[0], h: Math.max(...b.h.slice(0, cut)), l: Math.min(...b.l.slice(0, cut)),
    v: b.v.slice(0, cut).reduce((s, x) => s + x, 0) };
  const tail = { t: b.t.slice(cut), o: b.o.slice(cut), h: b.h.slice(cut), l: b.l.slice(cut), c: b.c.slice(cut), v: b.v.slice(cut) };
  const f = new C.Folder(tail, bins.slice(cut), head);
  let got; for (let i = 0; i < tail.t.length; i++) got = f.push(i).forming;
  assert.deepEqual(got, want);
  const g = new C.Folder(tail, bins.slice(cut));       // the control: without the head the bar is a truncated one
  let short; for (let i = 0; i < tail.t.length; i++) short = g.push(i).forming;
  assert.notEqual(short.open, want.open);
  const other = new C.Folder(tail, bins.slice(cut), Object.assign({}, head, { t: head.t - 1 }));   // a head of another bin
  let o2; for (let i = 0; i < tail.t.length; i++) o2 = other.push(i).forming;
  assert.deepEqual(o2, short);
});
