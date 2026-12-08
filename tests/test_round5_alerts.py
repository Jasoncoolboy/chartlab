"""Round 5 Phase 6 (v0.13.0): alerts - new conditions, scopes, delivery, the Log.

What it proves:

* ``indicators.py`` = core.js: every line of every indicator, bit for bit, through node on real bars;
* the ENGINE fires on exactly the bars an independent brute-force walk finds, on real priceData bars pinned at one data
  end: indicator crosses (H1, H4), moves (pips, %), period levels (previous D1 / W1 / MN high / low / close, the
  period's open; once per period), W1 bar closes, multi-condition alerts, schedules (London hours), a watchlist alert
  per symbol. The reference computes the FTMO server day with zoneinfo's US calendar, not with sources.py;
* NO LOOK-AHEAD, shown by data cuts: an alert run on the data as it stood at T (only bars complete by T) fires on
  exactly the bars the full run fired on up to T, at cuts on fire bars (T = the bar's end and one minute before) and on
  period boundaries. Each cut test has a PLANTED leak (an indicator one bar ahead, today's D1 high, a move window that
  reads 5 minutes ahead) that the same test catches - its power;
* ARMING: a bar-close alert is first judged on the bar holding its arming moment (the old minute rule skipped it); a
  period alert armed mid-minute does not fire on a touch made before it existed; a watchlist symbol added later is armed
  when first seen; the LIVE clock close (Friday's D1 judged on Friday night) with its three planted controls;
* reminders (once, daily across a DST switch, weekdays, missed times marked LATE), quiet hours, the schedule;
* delivery: the outbox survives a restart, backs off (5 s, 30 s, ...), gives up after five retries, makes a digest of
  a burst on Telegram (not on a webhook); the webhook "message" format; "ChartLab stopped" and the restart gap;
* the store: one validator for create and edit, an edit re-arms, clone, bulk, fib / position drawing parts, the Log
  (rotation, paging, filters, re-send), and the new server routes.
No test sends a real message: every channel points at a local fake endpoint.
"""
from __future__ import annotations

import gc
import importlib.util
import json
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import warnings
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

try:
    import numpy as np
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None

ROOT = Path(__file__).resolve().parents[1]
REAL_PRICEDATA = Path(r"C:\personalCode\tradingProjects\priceData")
HAVE_DATA = pd is not None and (REAL_PRICEDATA / "data" / "clean" / "EURUSD" / "EURUSD_M1.parquet").exists()
NODE = shutil.which("node")


def _load_package():
    existing = sys.modules.get("chartlab")
    if existing is not None and Path(existing.__file__).resolve().parent == ROOT:
        return existing
    spec = importlib.util.spec_from_file_location(
        "chartlab", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["chartlab"] = module
    spec.loader.exec_module(module)
    return module


if pd is not None:
    _load_package()
    from chartlab import alerts, feeds, indicators, server  # noqa: E402


def _utc(s: str) -> int:
    return int(pd.Timestamp(s).value // 1_000_000_000)


END = None              # the pinned data end of the real-data tests (set in setUpModule)
FEED = None
FULL = {}               # (symbol, tf) -> the full frame, read once


def setUpModule():
    global END, FEED
    if not HAVE_DATA:
        return
    FEED = feeds.PriceDataFeed(REAL_PRICEDATA)
    END = _utc("2026-12-01 00:00")          # every real-data test reads the data as it stood then
    m1 = FEED.frame("EURUSD", "M1")
    assert int(m1.t[-1]) >= END, "priceData must reach 2026-12-01 for these tests"


def full(sym, tf):
    fr = FULL.get((sym, tf))
    if fr is None:
        fr = FULL[(sym, tf)] = FEED.frame(sym, tf)
    return fr


class CutFeed:
    """priceData frames cut at UTC ``end``: only the bars COMPLETE by then (an M1 bar by t + 60, a higher one by the
    real feed's ``bar_end``) - the data as it stood at ``end``. Also pins the data end of a test (a refresh while the
    tests run changes nothing)."""
    complete_frames = True
    live = None
    name = "cut"

    def __init__(self, end, lists=None):
        self.end, self._c = int(end), {}

    def frame(self, sym, tf):
        hit = self._c.get((sym, tf))
        if hit is None:
            fr = full(sym, tf)
            hi = int(np.searchsorted(fr.t, self.end, side="left"))
            while hi > 0 and self.bar_end(sym, tf, int(fr.t[hi - 1])) > self.end:
                hi -= 1
            hit = self._c[(sym, tf)] = SimpleNamespace(t=fr.t[:hi], o=fr.o[:hi], h=fr.h[:hi], l=fr.l[:hi],
                                                       c=fr.c[:hi], v=fr.v[:hi])
        return hit

    def bar_end(self, sym, tf, t):
        return FEED.bar_end(sym, tf, t)

    def bin_open(self, sym, tf, t):
        return FEED.bin_open(sym, tf, t)

    def symbols(self):
        return FEED.symbols()

    def symbol_info(self, sym):
        return FEED.symbol_info(sym)


# ------------------------------------------------------------------------------------------------ the reference
NY = ZoneInfo("America/New_York")
_OFF: dict = {}


def server_offset(t: int) -> int:
    """FTMO server time minus UTC in hours at UTC second t: 3 while US daylight time is on, else 2. Written apart from
    sources.py: zoneinfo's America/New_York calendar (its switches are 07:00Z in March and 06:00Z in November, on the
    hour, so a cache by hour is exact)."""
    h = int(t) // 3600
    v = _OFF.get(h)
    if v is None:
        v = _OFF[h] = 3 if datetime.fromtimestamp(h * 3600, timezone.utc).astimezone(NY).dst() else 2
    return v


def pkey(t: int, tf: str) -> int:
    """The server-clock period (D1: the day number, W1: the Sunday that starts the week, MN: year * 12 + month) of the
    bar opening at UTC t."""
    d = (int(t) + 3600 * server_offset(t)) // 86400
    if tf == "D1":
        return d
    if tf == "W1":
        return d - ((d + 3) % 7 + 1) % 7                 # 1970-01-01 was a Thursday: (d + 3) % 7 = 0 on Mondays
    x = date(1970, 1, 1) + timedelta(days=int(d))
    return x.year * 12 + x.month - 1


def ref_levels(sym: str, ptf: str, level: str, t) -> np.ndarray:
    """The period level in force at each UTC bar open t: the previous period's bar of the priceData frame (high, low,
    close, mid), or the period's first M1 open (nan on that first bar)."""
    keys = np.array([pkey(x, ptf) for x in t])
    if level == "open":
        m1 = full(sym, "M1")
        lo = int(np.searchsorted(m1.t, int(t[0]) - 40 * 86400))
        first = {}
        for i in range(lo, len(m1.t)):
            k = pkey(int(m1.t[i]), ptf)
            if k not in first:
                first[k] = (int(m1.t[i]), float(m1.o[i]))
        return np.array([first[k][1] if k in first and int(x) > first[k][0] else np.nan for x, k in zip(t, keys)])
    P = full(sym, ptf)
    pk = np.array([pkey(x, ptf) for x in P.t])
    k = np.searchsorted(pk, keys, side="left") - 1
    src = {"high": P.h, "low": P.l, "close": P.c, "mid": (P.h + P.l) / 2}[level]
    return np.where(k >= 0, src[np.maximum(k, 0)], np.nan)


def ref_price_hits(cond, lv, t, h, l, c, prev_c):
    """Bars meeting a price condition against levels lv (a cross measured against the level in force in the bar)."""
    out = []
    for i in range(len(t)):
        pc = prev_c if i == 0 else c[i - 1]
        L = lv[i]
        if L != L or pc is None:
            continue
        up, dn = pc < L <= h[i], pc > L >= l[i]
        ok = {"cross": up or dn, "cross_up": up, "cross_down": dn, "above": h[i] >= L, "below": l[i] <= L,
              "close_above": pc <= L < c[i], "close_below": pc >= L > c[i]}[cond]
        if ok:
            out.append(i)
    return out


def ref_cross(cond, A, B):
    out = []
    for i in range(1, len(A)):
        a, b, pa, pb = A[i], B[i], A[i - 1], B[i - 1]
        up = a > b and pa <= pb
        dn = a < b and pa >= pb
        if {"cross": up or dn, "cross_up": up, "cross_down": dn, "above": a > b, "below": a < b}[cond]:
            out.append(i)
    return out


def ref_moves(cond, fr, lo, hi, amount, unit, minutes, pip):
    """Bars [lo, hi) whose high is `amount` above the lowest low of the bars opening in the `minutes` before it (up),
    or whose low is that far below the highest high (down): a two-pointer walk."""
    out, a = [], 0
    for i in range(lo, hi):
        while fr.t[a] < fr.t[i] - 60 * minutes:
            a += 1
        if a >= i:
            continue
        mn, mx = float(fr.l[a:i].min()), float(fr.h[a:i].max())
        need_up = amount / 100 * mn if unit == "pct" else amount * pip * (1 - 1e-12)
        need_dn = amount / 100 * mx if unit == "pct" else amount * pip * (1 - 1e-12)
        up, dn = fr.h[i] - mn >= need_up, mx - fr.l[i] >= need_dn
        if {"move_up": up, "move_down": dn, "move": up or dn}[cond]:
            out.append(i)
    return out


def first_per_period(idx, t, ptf):
    seen, out = set(), []
    for i in idx:
        k = pkey(int(t[i]), ptf)
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def run_engine(body, end=None, lists=None, store_dir=None):
    """Make the alert (``since`` explicit: nothing armed) on a fresh store and run one pass on the data cut at ``end``
    (default: the pinned END); the bar times it fired on, the alert, every event."""
    end = END if end is None else end
    tmp = Path(store_dir or tempfile.mkdtemp(prefix="chartlab_r5a_"))
    try:
        feed = CutFeed(end)
        st = alerts.AlertStore(tmp)
        a = st.create(body, symbol_info=FEED.symbol_info, lists=lists)
        eng = alerts.AlertEngine(feed, st, lists=lists)
        ev = eng.check(now=end)
        return [e["bar_t"] for e in ev if e["alert"] == a["id"]], st.get(a["id"]), ev
    finally:
        if store_dir is None:
            shutil.rmtree(tmp, ignore_errors=True)


# ================================================================================================ indicators = core.js
NODE_CALC = r"""
const C = require(process.argv[1]); const fs = require('fs');
const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {};
for (const [id, p] of job.inds) {
  const r = C.INDICATORS[id].calc(job.bars, p); out[id + JSON.stringify(p)] = r.map(s => [s.key, s.values]);
}
process.stdout.write(JSON.stringify(out));
"""


@unittest.skipUnless(HAVE_DATA and NODE, "needs priceData and node")
class TestIndicatorsMatchCoreJs(unittest.TestCase):
    INDS = [("SMA", {"length": 50}), ("EMA", {"length": 50}), ("EMA", {"length": 9}), ("WMA", {"length": 20}),
            ("BB", {"length": 20, "mult": 2}), ("BB", {"length": 5, "mult": 2.5}), ("DONCHIAN", {"length": 20}),
            ("RSI", {"length": 14}), ("MACD", {"fast": 12, "slow": 26, "signal": 9}), ("ATR", {"length": 14}),
            ("STOCH", {"length": 14, "smoothK": 3, "d": 3}), ("VOL", {})]

    def test_every_line_bit_for_bit_on_real_bars(self):
        lines = 0
        for sym, tf, n in (("EURUSD", "H1", 3000), ("XAUUSD", "M15", 3000), ("GBPJPY", "M1", 1500)):
            b = FEED.bars(sym, tf, limit=n)
            with tempfile.TemporaryDirectory() as tmp:
                job = Path(tmp) / "job.json"
                job.write_text(json.dumps({"bars": {k: b[k] for k in ("t", "o", "h", "l", "c", "v")},
                                           "inds": self.INDS}), encoding="utf-8")
                r = subprocess.run([NODE, "-e", NODE_CALC, str(ROOT / "assets" / "workstation" / "core.js"),
                                    str(job)], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-2000:])
            got = json.loads(r.stdout)
            for ind, p in self.INDS:
                for key, vals in got[ind + json.dumps(p, separators=(",", ":"))]:
                    spec = indicators.check_spec({"id": ind, "params": p, "key": key})
                    py = indicators.calc(spec, b["o"], b["h"], b["l"], b["c"], b["v"])
                    js = np.array([np.nan if v is None else v for v in vals], dtype=float)
                    self.assertTrue(np.array_equal(js, py, equal_nan=True), f"{sym} {tf} {ind} {p} {key}")
                    lines += 1
        self.assertEqual(lines, 3 * 21)                                 # 12 indicators, 21 lines, 3 frames

    def test_bad_specs_are_refused(self):
        for bad in ({"id": "NOPE"}, {"id": "EMA", "params": {"length": 0}}, {"id": "EMA", "params": {"length": 2.5}},
                    {"id": "BB", "params": {"mult": 50}}, {"id": "MACD", "key": "Upper"}):
            with self.assertRaises(indicators.IndicatorError, msg=bad):
                indicators.check_spec(bad)
        self.assertEqual(indicators.check_spec({"id": "BB"})["params"], {"length": 20, "mult": 2.0})
        self.assertEqual(indicators.label(indicators.check_spec({"id": "MACD", "key": "Signal"})), "MACD 12 26 9 Signal")


# ================================================================================================ clocks
@unittest.skipIf(pd is None, "needs pandas")
class TestClockAndSchedule(unittest.TestCase):
    def test_daily_times_cross_dst_switches_by_calendar_date(self):
        g = alerts.check_geom({"kind": "time", "daily": "8:00", "tz": "Europe/London"})
        self.assertEqual(g["daily"], "08:00")
        self.assertEqual(alerts.next_time(g, _utc("2026-03-28 07:00")), _utc("2026-03-28 08:00"))
        self.assertEqual(alerts.next_time(g, _utc("2026-03-28 08:00")), _utc("2026-03-29 07:00"))   # BST from 01:00Z
        self.assertEqual(alerts.next_time(g, _utc("2026-10-24 07:00")), _utc("2026-10-25 08:00"))   # GMT again
        s = alerts.check_geom({"kind": "time", "daily": "00:00", "tz": "server"})
        self.assertEqual(alerts.next_time(s, _utc("2026-03-07 12:00")), _utc("2026-03-07 22:00"))   # UTC+2
        self.assertEqual(alerts.next_time(s, _utc("2026-03-07 22:00")), _utc("2026-03-08 21:00"))   # US DST: UTC+3
        ny = alerts.check_geom({"kind": "time", "daily": "09:30", "tz": "America/New_York", "days": [0, 1, 2, 3, 4]})
        self.assertEqual(alerts.next_time(ny, _utc("2026-12-11 15:00")), _utc("2026-12-14 14:30"))  # Fri -> Mon
        m = alerts.check_geom({"kind": "time", "daily": "08:00", "tz": "MYT"})
        self.assertEqual(alerts.next_time(m, _utc("2026-12-08 00:00")), _utc("2026-12-09 00:00"))
        at = alerts.check_geom({"kind": "time", "at": _utc("2026-12-09 00:00")})
        self.assertIsNone(alerts.next_time(at, _utc("2026-12-09 00:00")))
        for bad in ({"kind": "time", "daily": "24:00"}, {"kind": "time", "daily": "8"},
                    {"kind": "time", "daily": "08:00", "tz": "Mars"}, {"kind": "time", "daily": "08:00", "days": []},
                    {"kind": "time", "daily": "08:00", "days": [7]}):
            with self.assertRaises(alerts.AlertError, msg=bad):
                alerts.check_geom(bad)

    def test_schedule_wraps_midnight_and_reads_local_time(self):
        h = alerts._hours({"from": "22:00", "to": "02:00", "tz": "Europe/London", "days": [0, 1, 2, 3, 4]})
        self.assertTrue(alerts.in_hours(h, _utc("2026-01-12 23:30")))        # Monday 23:30 GMT
        self.assertTrue(alerts.in_hours(h, _utc("2026-01-13 01:59")))
        self.assertFalse(alerts.in_hours(h, _utc("2026-01-13 02:00")))
        self.assertFalse(alerts.in_hours(h, _utc("2026-01-17 23:30")))       # Saturday
        self.assertTrue(alerts.in_hours(h, _utc("2026-07-13 21:30")))        # 22:30 BST
        t = np.array([_utc("2026-01-12 23:30"), _utc("2026-01-13 02:00"), _utc("2026-07-13 21:30")])
        self.assertEqual(alerts.in_hours(h, t).tolist(), [True, False, True])
        with self.assertRaises(alerts.AlertError):
            alerts._hours({"from": "08:00", "to": "08:00"})


# ================================================================================================ geometry, messages
@unittest.skipIf(pd is None, "needs pandas")
class TestGeometryAndMessages(unittest.TestCase):
    def test_new_geometries_are_checked(self):
        ok = [{"kind": "period", "tf": "w1", "level": "low"},
              {"kind": "indicator", "a": {"src": "close"}, "b": {"src": "ind", "id": "EMA", "params": {"length": 200}}},
              {"kind": "move", "amount": 25, "unit": "pips", "minutes": 15},
              {"kind": "zone", "low": 1.1, "high": 1.2, "t1": 100, "t2": 200},
              {"kind": "multi", "parts": [{"cond": "close_above", "geom": {"kind": "level", "price": 1.1}},
                                          {"geom": {"kind": "indicator", "a": {"src": "ind", "id": "RSI"},
                                                    "b": {"src": "value", "value": 50}}}]}]
        for g in ok:
            out = alerts.check_geom(g)
            self.assertEqual(out["kind"], g["kind"])
        self.assertEqual(alerts.check_geom(ok[0])["tf"], "W1")
        self.assertEqual(alerts.check_geom(ok[4])["parts"][1]["cond"], "cross")
        bad = [{"kind": "period", "tf": "H4"}, {"kind": "period", "level": "vwap"},
               {"kind": "indicator", "a": {"src": "close"}, "b": {"src": "value", "value": 1}},
               {"kind": "indicator", "a": {"src": "ind", "id": "EMA", "params": {"length": -3}}, "b": {"src": "close"}},
               {"kind": "move", "amount": 0, "minutes": 5}, {"kind": "move", "amount": 5, "unit": "pct", "minutes": 0},
               {"kind": "move", "amount": 120, "unit": "pct", "minutes": 5},
               {"kind": "zone", "low": 1.1, "high": 1.2, "t1": 200, "t2": 100},
               {"kind": "multi", "parts": [{"geom": {"kind": "level", "price": 1}}]},
               {"kind": "multi", "parts": [{"geom": {"kind": "time", "daily": "08:00"}},
                                           {"geom": {"kind": "level", "price": 1}}]},
               {"kind": "multi", "parts": [{"cond": "enter", "geom": {"kind": "level", "price": 1}},
                                           {"geom": {"kind": "level", "price": 2}}]}]
        for g in bad:
            with self.assertRaises(alerts.AlertError, msg=g):
                alerts.check_geom(g)

    def test_drawing_parts_fib_and_position(self):
        fib = {"kind": "fib-retracement", "points": [{"time": 1, "price": 1.1000}, {"time": 2, "price": 1.2000}]}
        # the plugin's reading: level 0 at the SECOND point, 1 at the first; reverse swaps them
        self.assertAlmostEqual(alerts.geom_from_drawing(fib, {"ratio": 0})["price"], 1.2)
        self.assertAlmostEqual(alerts.geom_from_drawing(fib, {"ratio": 0.618})["price"], 1.2 - 0.0618)
        rev = {**fib, "style": {"reverse": True}}
        self.assertAlmostEqual(alerts.geom_from_drawing(rev, {"ratio": 0.618})["price"], 1.1 + 0.0618)
        with self.assertRaises(alerts.AlertError):
            alerts.geom_from_drawing(fib)                                   # a fib alert needs its ratio
        lp = {"kind": "long-position", "points": [{"time": 1, "price": 1.1}, {"time": 9, "price": 1.12}],
              "style": {"stopLevel": 0.005, "profitLevel": 0.015}}
        self.assertAlmostEqual(alerts.geom_from_drawing(lp, {"which": "stop"})["price"], 1.095)
        self.assertAlmostEqual(alerts.geom_from_drawing(lp, {"which": "target"})["price"], 1.115)
        sp = {**lp, "kind": "short-position"}
        self.assertAlmostEqual(alerts.geom_from_drawing(sp, {"which": "stop"})["price"], 1.105)
        self.assertAlmostEqual(alerts.geom_from_drawing(sp, {"which": "target"})["price"], 1.085)
        self.assertAlmostEqual(alerts.geom_from_drawing(sp, {"which": "entry"})["price"], 1.1)
        rect = {"kind": "rectangle", "points": [{"time": 500, "price": 1.2}, {"time": 100, "price": 1.1}]}
        self.assertEqual(alerts.geom_from_drawing(rect, {"span": True}),
                         {"kind": "zone", "low": 1.1, "high": 1.2, "t1": 100, "t2": 500})

    def test_placeholders_and_names(self):
        ctx = {"symbol": "EURUSD", "price": "1.10000", "level": "1.09990"}
        self.assertEqual(alerts.render("{{symbol}} at {{ price }} vs {{LEVEL}} {{nope}}", ctx),
                         "EURUSD at 1.10000 vs 1.09990 {{nope}}")
        a = {"symbol": "EURUSD", "cond": "cross_up", "tf": "H1",
             "geom": alerts.check_geom({"kind": "indicator", "a": {"src": "ind", "id": "EMA", "params": {"length": 9}},
                                        "b": {"src": "ind", "id": "EMA", "params": {"length": 21}}})}
        self.assertEqual(alerts.describe(a), "EURUSD H1 EMA 9 crossing up EMA 21")
        b = {"symbol": "", "scope": {"list": "Majors"}, "cond": "cross_up", "tf": "M1",
             "geom": {"kind": "period", "tf": "D1", "level": "high"}}
        self.assertEqual(alerts.describe(b), "Watchlist Majors crossing up previous D1 high")
        c = {"symbol": "XAUUSD", "cond": "move", "tf": "M1", "geom": {"kind": "move", "amount": 0.5, "unit": "pct",
                                                                      "minutes": 30}}
        self.assertEqual(alerts.describe(c), "XAUUSD moving 0.5% within 30 min")
        d = {"symbol": "", "cond": "time", "geom": alerts.check_geom({"kind": "time", "daily": "08:00",
                                                                     "days": [0, 1, 2, 3, 4]})}
        self.assertEqual(alerts.describe(d), "Reminder 08:00 MYT Mon-Fri")

    def test_range_extremes_match_slices(self):
        rng = np.random.default_rng(7)
        x = rng.normal(size=5000)
        a = rng.integers(0, 4900, size=300)
        b = np.minimum(a + rng.integers(0, 200, size=300), len(x))       # the engine's b come from searchsorted
        mn = alerts.range_ext(x, a, b, np.minimum)
        mx = alerts.range_ext(x, a, b, np.maximum)
        for k in range(300):
            if b[k] > a[k]:
                self.assertEqual(mn[k], x[a[k]:b[k]].min())
                self.assertEqual(mx[k], x[a[k]:b[k]].max())
            else:
                self.assertTrue(np.isnan(mn[k]) and np.isnan(mx[k]))


# ================================================================================================ engine vs brute force
@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestEngineAgainstBruteForce(unittest.TestCase):
    def ind_ref(self, sym, tf, cond, a, b, since):
        fr = CutFeed(END).frame(sym, tf)

        def vals(s):
            if s["src"] == "close":
                return fr.c
            if s["src"] == "value":
                return np.full(len(fr.t), s["value"])
            return indicators.calc(indicators.check_spec(s), fr.o, fr.h, fr.l, fr.c, fr.v)   # the FULL series
        A, B = vals(a), vals(b)
        return [int(fr.t[i]) for i in ref_cross(cond, A, B) if fr.t[i] >= since]

    def test_indicator_alerts_fire_where_the_full_series_says(self):
        since = _utc("2026-03-01")
        ema = lambda n: {"src": "ind", "id": "EMA", "params": {"length": n}}       # noqa: E731
        cases = [("EURUSD", "H1", "cross_up", ema(9), ema(21)),
                 ("EURUSD", "H1", "cross_down", ema(9), ema(21)),
                 ("XAUUSD", "H4", "cross", {"src": "close"}, ema(50)),
                 ("EURUSD", "H4", "cross_up", {"src": "ind", "id": "RSI", "params": {"length": 14}},
                  {"src": "value", "value": 60}),
                 ("GBPUSD", "H1", "cross_down", {"src": "ind", "id": "MACD", "key": "MACD"},
                  {"src": "ind", "id": "MACD", "key": "Signal"}),
                 ("USDJPY", "D1", "above", {"src": "close"}, {"src": "ind", "id": "BB", "key": "Upper"})]
        total = 0
        for sym, tf, cond, a, b in cases:
            got, al, _ = run_engine({"symbol": sym, "tf": tf, "cond": cond, "since": since, "repeat": "every",
                                     "cooldown_min": 1, "geom": {"kind": "indicator", "a": a, "b": b}})
            want = self.ind_ref(sym, tf, cond, a, b, since)
            self.assertEqual(got, want, f"{sym} {tf} {cond} {a} {b}")
            self.assertIsNone(al.get("error"))
            total += len(want)
        self.assertGreater(total, 100, "the cases must fire often enough to mean something")

    def test_moves_in_pips_and_percent(self):
        since = _utc("2026-10-01")
        total = 0
        for sym, cond, amount, unit, minutes in (("EURUSD", "move_up", 15, "pips", 30),
                                                 ("EURUSD", "move_down", 20, "pips", 60),
                                                 ("XAUUSD", "move", 0.4, "pct", 30),
                                                 ("USDJPY", "move", 25, "pips", 15)):
            got, _, _ = run_engine({"symbol": sym, "cond": cond, "since": since, "repeat": "every", "cooldown_min": 1,
                                    "trigger": "close", "geom": {"kind": "move", "amount": amount, "unit": unit,
                                                                 "minutes": minutes}})
            fr = CutFeed(END).frame(sym, "M1")
            lo = int(np.searchsorted(fr.t, since))
            pip = FEED.symbol_info(sym)["pip"]
            want = [int(fr.t[i]) for i in ref_moves(cond, fr, lo, len(fr.t), amount, unit, minutes, pip)]
            self.assertEqual(got, want, f"{sym} {cond} {amount} {unit} {minutes}")
            total += len(want)
        self.assertGreater(total, 100)

    def test_period_levels_once_per_period(self):
        since = _utc("2026-09-01")
        total = 0
        for ptf, level, cond, repeat in (("D1", "high", "cross_up", "period"), ("D1", "low", "cross_down", "period"),
                                         ("D1", "open", "cross", "every"), ("W1", "high", "above", "period"),
                                         ("W1", "open", "cross", "period"), ("MN", "close", "cross", "every"),
                                         ("D1", "mid", "below", "period")):
            got, al, _ = run_engine({"symbol": "EURUSD", "cond": cond, "since": since, "repeat": repeat,
                                     "cooldown_min": 1, "trigger": "close",
                                     "geom": {"kind": "period", "tf": ptf, "level": level}})
            fr = CutFeed(END).frame("EURUSD", "M1")
            lo = int(np.searchsorted(fr.t, since))
            t, h, l, c = fr.t[lo:], fr.h[lo:], fr.l[lo:], fr.c[lo:]
            lv = ref_levels("EURUSD", ptf, level, t)
            idx = ref_price_hits(cond, lv, t, h, l, c, float(fr.c[lo - 1]))
            if repeat == "period":
                idx = first_per_period(idx, t, ptf)
            want = [int(t[i]) for i in idx]
            self.assertEqual(got, want, f"{ptf} {level} {cond} {repeat}")
            total += len(want)
        self.assertGreater(total, 300)

    def test_w1_and_mn_bar_closes(self):
        since = _utc("2024-01-01")
        for tf, cond, price in (("W1", "close_above", 1.08), ("W1", "close_below", 1.08), ("MN", "close_above", 1.1)):
            got, _, _ = run_engine({"symbol": "EURUSD", "tf": tf, "cond": cond, "since": since, "repeat": "every",
                                    "cooldown_min": 1, "geom": {"kind": "level", "price": price}})
            fr = CutFeed(END).frame("EURUSD", tf)
            lo = int(np.searchsorted(fr.t, since))
            idx = ref_price_hits(cond, np.full(len(fr.t) - lo, price), fr.t[lo:], fr.h[lo:], fr.l[lo:], fr.c[lo:],
                                 float(fr.c[lo - 1]))
            self.assertEqual(got, [int(fr.t[lo + i]) for i in idx], f"{tf} {cond}")
            self.assertTrue(got, f"{tf} {cond} never fired: no evidence")

    def test_multi_condition_on_h1(self):
        since = _utc("2026-01-01")
        body = {"symbol": "EURUSD", "tf": "H1", "since": since, "repeat": "every", "cooldown_min": 1,
                "geom": {"kind": "multi", "parts": [
                    {"cond": "close_above", "geom": {"kind": "period", "tf": "D1", "level": "high"}},
                    {"cond": "above", "geom": {"kind": "indicator", "a": {"src": "ind", "id": "RSI"},
                                               "b": {"src": "value", "value": 55}}}]}}
        got, al, _ = run_engine(body)
        self.assertEqual(al["cond"], "all")
        fr = CutFeed(END).frame("EURUSD", "H1")
        lo = int(np.searchsorted(fr.t, since))
        lv = ref_levels("EURUSD", "D1", "high", fr.t[lo:])
        p1 = set(ref_price_hits("close_above", lv, fr.t[lo:], fr.h[lo:], fr.l[lo:], fr.c[lo:], float(fr.c[lo - 1])))
        rsi = indicators.calc(indicators.check_spec({"id": "RSI"}), fr.o, fr.h, fr.l, fr.c, fr.v)
        p2 = {i - lo for i in range(lo, len(fr.t)) if rsi[i] > 55}
        want = [int(fr.t[lo + i]) for i in sorted(p1 & p2)]
        self.assertEqual(got, want)
        self.assertGreater(len(want), 10)
        self.assertLess(len(want), len(p1), "the second part must remove some bars, or the test proves nothing")

    def test_schedule_keeps_only_london_mornings(self):
        since = _utc("2026-09-01")
        body = {"symbol": "EURUSD", "cond": "cross", "since": since, "repeat": "every", "cooldown_min": 1,
                "trigger": "close", "geom": {"kind": "period", "tf": "D1", "level": "open"},
                "hours": {"from": "08:00", "to": "12:00", "tz": "Europe/London", "days": [0, 1, 2, 3, 4]}}
        got, _, _ = run_engine(body)
        all_, _, _ = run_engine({**body, "hours": None})
        lon = ZoneInfo("Europe/London")

        def inside(t):
            x = datetime.fromtimestamp(t, timezone.utc).astimezone(lon)
            return x.weekday() < 5 and 8 <= x.hour < 12
        self.assertEqual(got, [t for t in all_ if inside(t)])
        self.assertTrue(0 < len(got) < len(all_))

    def test_a_watchlist_alert_fires_per_symbol(self):
        since = _utc("2026-10-01")
        lists = {"FX": ["EURUSD", "GBPUSD", "NOPE", "USDJPY", "EURUSD"]}.get
        got, al, ev = run_engine({"scope": {"list": "FX"}, "cond": "cross_up", "since": since,
                                  "geom": {"kind": "period", "tf": "D1", "level": "high"}}, lists=lists)
        self.assertEqual(al["repeat"], "period")
        self.assertEqual(sorted(al["per"]), ["EURUSD", "GBPUSD", "USDJPY"])      # NOPE is not in priceData
        for sym in ("EURUSD", "GBPUSD", "USDJPY"):
            fr = CutFeed(END).frame(sym, "M1")
            lo = int(np.searchsorted(fr.t, since))
            t = fr.t[lo:]
            lv = ref_levels(sym, "D1", "high", t)
            idx = first_per_period(ref_price_hits("cross_up", lv, t, fr.h[lo:], fr.l[lo:], fr.c[lo:],
                                                  float(fr.c[lo - 1])), t, "D1")
            mine = [e["bar_t"] for e in ev if e["symbol"] == sym]
            self.assertEqual(mine, [int(t[i]) for i in idx], sym)
            self.assertTrue(mine, sym)
            self.assertTrue(all(e["name"].startswith(sym + ": Watchlist FX") for e in ev if e["symbol"] == sym))
        digits = {e["symbol"]: e["text"].split("close ")[1].split(" ")[0] for e in ev}
        self.assertEqual(len(digits["USDJPY"].split(".")[1]), FEED.symbol_info("USDJPY")["digits"])

    def test_rectangle_span_and_inside_outside(self):
        t1, t2 = _utc("2026-10-05"), _utc("2026-10-20")
        m1 = CutFeed(END).frame("EURUSD", "M1")
        i1 = int(np.searchsorted(m1.t, t1))
        lo, hi = float(m1.c[i1]) - 0.002, float(m1.c[i1]) + 0.002
        for cond in ("inside", "outside", "enter", "exit"):
            got, al, _ = run_engine({"symbol": "EURUSD", "cond": cond, "since": _utc("2026-10-01"), "repeat": "every",
                                     "cooldown_min": 1, "trigger": "close",
                                     "geom": {"kind": "zone", "low": lo, "high": hi, "t1": t1, "t2": t2}})
            a, b = int(np.searchsorted(m1.t, _utc("2026-10-01"))), int(np.searchsorted(m1.t, END))
            want = []
            for i in range(a, b):
                pc, H, L = m1.c[i - 1], m1.h[i], m1.l[i]
                ok = {"inside": H >= lo and L <= hi, "outside": H < lo or L > hi,
                      "enter": (pc < lo or pc > hi) and H >= lo and L <= hi,
                      "exit": lo <= pc <= hi and (H > hi or L < lo)}[cond]
                if ok and t1 <= m1.t[i] < t2:
                    want.append(int(m1.t[i]))
            self.assertEqual(got, want, cond)
            self.assertEqual(al["status"], "expired", "the rectangle's span is over")


# ================================================================================================ no look-ahead
@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestNoLookAhead(unittest.TestCase):
    """The data cut at T (bars complete by T) must give the same fires up to T as the full run."""

    def cut_mismatches(self, body, bar_tf, extra_cuts=(), n_fires=12):
        sym = body.get("symbol") or "EURUSD"
        full_fires, _, _ = run_engine(body)
        self.assertGreater(len(full_fires), 3, "no fires: no evidence")
        # each fire's bar end, once (an M1 bar ends a minute after it opens; a bar_end call costs ~1 ms)
        ends = [f + 60 if bar_tf == "M1" else FEED.bar_end(sym, bar_tf, f) for f in full_fires]
        rng = random.Random(5)
        cuts = set(extra_cuts)
        for k in rng.sample(range(len(full_fires)), min(n_fires, len(full_fires))):
            cuts.update((ends[k], ends[k] - 60))
        bad = []
        for T in sorted(cuts):
            got, _, _ = run_engine(body, end=T)
            want = [f for f, e in zip(full_fires, ends) if e <= T]
            if got != want:
                bad.append((T, got[-3:], want[-3:]))
        return bad, len(cuts)

    def boundaries(self, since, n=12):
        """FTMO server midnights (the D1 level changes there) and the minute before each."""
        out, t = [], since
        for _ in range(n):
            t = FEED.bar_end("EURUSD", "D1", FEED.bin_open("EURUSD", "D1", t + 86400))
            out += [t, t - 60, t + 60]
        return out

    def test_indicator_alert_is_causal_and_a_planted_shift_is_caught(self):
        body = {"symbol": "EURUSD", "tf": "H1", "cond": "cross_up", "since": _utc("2026-09-01"), "repeat": "every",
                "cooldown_min": 1, "geom": {"kind": "indicator", "a": {"src": "ind", "id": "EMA", "params": {"length": 9}},
                                            "b": {"src": "ind", "id": "EMA", "params": {"length": 21}}}}
        bad, n = self.cut_mismatches(body, "H1")
        self.assertEqual(bad, [], f"look-ahead at {len(bad)} of {n} cuts")
        orig = alerts.indicators.calc
        alerts.indicators.calc = lambda *a, **k: np.append(orig(*a, **k)[1:], np.nan)     # PLANTED: one bar ahead
        try:
            bad, n = self.cut_mismatches(body, "H1")
        finally:
            alerts.indicators.calc = orig
        self.assertGreater(len(bad), 0, "the planted leak was not caught: the cut test has no power")

    def test_period_level_is_causal_and_todays_high_is_caught(self):
        since = _utc("2026-09-01")
        body = {"symbol": "EURUSD", "cond": "cross_up", "since": since, "repeat": "period", "trigger": "close",
                "geom": {"kind": "period", "tf": "D1", "level": "high"}}
        bad, n = self.cut_mismatches(body, "M1", self.boundaries(since))
        self.assertEqual(bad, [], f"look-ahead at {len(bad)} of {n} cuts")
        orig = alerts.AlertEngine._period_level

        def leak(self_, sym, g, t):                         # PLANTED: the period's own bar (today's high)
            t = np.atleast_1d(np.asarray(t, dtype=np.int64))
            P = self_._frame(sym, g["tf"])
            k = np.searchsorted(P.t, self_._bin_opens(sym, g["tf"], t), side="right") - 1
            return np.where(k >= 0, P.h[np.maximum(k, 0)], np.nan)
        alerts.AlertEngine._period_level = leak
        try:
            bad, n = self.cut_mismatches(body, "M1", self.boundaries(since))
        finally:
            alerts.AlertEngine._period_level = orig
        self.assertGreater(len(bad), 0, "the planted leak was not caught: the cut test has no power")

    def test_move_is_causal_and_a_window_reading_ahead_is_caught(self):
        body = {"symbol": "EURUSD", "cond": "move", "since": _utc("2026-10-01"), "repeat": "every", "cooldown_min": 1,
                "trigger": "close", "geom": {"kind": "move", "amount": 12, "unit": "pips", "minutes": 20}}
        bad, n = self.cut_mismatches(body, "M1")
        self.assertEqual(bad, [], f"look-ahead at {len(bad)} of {n} cuts")
        orig = alerts.move_hits

        def leak(cond, g, fr, t, h, l, pip):               # PLANTED: the window runs 5 minutes past the bar
            t = np.asarray(t, dtype=np.int64)
            a = np.searchsorted(fr.t, t - 60 * g["minutes"], side="left")
            b = np.searchsorted(fr.t, t + 300, side="left")
            lo_w = alerts.range_ext(fr.l, a, b, np.minimum)
            hi_w = alerts.range_ext(fr.h, a, b, np.maximum)
            thr = g["amount"] * pip
            return np.flatnonzero((np.asarray(h) - lo_w >= thr) | (hi_w - np.asarray(l) >= thr))
        alerts.move_hits = leak
        try:
            bad, n = self.cut_mismatches(body, "M1")
        finally:
            alerts.move_hits = orig
        self.assertGreater(len(bad), 0, "the planted leak was not caught: the cut test has no power")

    def test_multi_condition_is_causal(self):
        body = {"symbol": "EURUSD", "tf": "H1", "since": _utc("2026-03-01"), "repeat": "every", "cooldown_min": 1,
                "geom": {"kind": "multi", "parts": [
                    {"cond": "close_above", "geom": {"kind": "period", "tf": "D1", "level": "high"}},
                    {"cond": "above", "geom": {"kind": "indicator", "a": {"src": "ind", "id": "RSI"},
                                               "b": {"src": "value", "value": 55}}}]}}
        bad, n = self.cut_mismatches(body, "H1", self.boundaries(_utc("2026-03-01")))
        self.assertEqual(bad, [], f"look-ahead at {len(bad)} of {n} cuts")


# ================================================================================================ arming, the clock close
class SynthFeed:
    """Hand-made bars on the REAL FTMO calendar (bins and ends from the real feed, symbol EURUSD): M1 bars and the
    higher frames built from them, complete bars only; a forming minute and a live status when ``live``."""
    complete_frames = True
    name = "synth"

    def __init__(self, m1: dict, live=False, forming=None):
        self.m1 = SimpleNamespace(**{k: np.asarray(v, dtype=np.int64 if k == "t" else float) for k, v in m1.items()})
        self.live = object() if live else None
        self.form, self.state = forming, "live"

    def frame(self, sym, tf):
        if tf == "M1":
            return self.m1
        m = self.m1
        bins = FEED.bin_open("EURUSD", tf, m.t)
        keys, first = np.unique(bins, return_index=True)
        out = {"t": [], "o": [], "h": [], "l": [], "c": [], "v": []}
        data_end = int(m.t[-1]) + 60
        for j, (k, a) in enumerate(zip(keys, first)):
            b = first[j + 1] if j + 1 < len(first) else len(m.t)
            if FEED.bar_end("EURUSD", tf, int(k)) > data_end:
                continue                                  # complete bars only, as priceData's frames
            out["t"].append(int(k))
            out["o"].append(m.o[a])
            out["h"].append(m.h[a:b].max())
            out["l"].append(m.l[a:b].min())
            out["c"].append(m.c[b - 1])
            out["v"].append(m.v[a:b].sum())
        return SimpleNamespace(**{k: np.asarray(v, dtype=np.int64 if k == "t" else float) for k, v in out.items()})

    def forming(self, sym, tf):
        return self.form

    def live_status(self):
        return {"state": self.state, "why": "test", "server_now": None} if self.live is not None else None

    def bin_open(self, sym, tf, t):
        return FEED.bin_open("EURUSD", tf, t)

    def bar_end(self, sym, tf, t):
        return FEED.bar_end("EURUSD", tf, t)

    def symbol_info(self, sym):
        return {"symbol": "EURUSD", "timeframes": ["M1", "M5", "M15", "H1", "H4", "D1", "W1", "MN"], "digits": 5,
                "pip": 0.0001, "units": ["M", "H", "D", "W", "MN", "Y"]}


def bars(t0, n, price=1.1, step=60):
    t = t0 + step * np.arange(n)
    o = np.full(n, price)
    return {"t": t, "o": o, "h": o + 0.0001, "l": o - 0.0001, "c": o.copy(), "v": np.ones(n)}


@unittest.skipUnless(HAVE_DATA, "needs priceData (for the real FTMO calendar)")
class TestArmingAndClockClose(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r5arm_"))
        self.old_now = alerts._now

    def tearDown(self):
        alerts._now = self.old_now
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_bar_close_alert_is_first_judged_on_the_bar_holding_its_arming(self):
        t0 = _utc("2026-06-10 08:00")                                   # a Wednesday, H1 bars on the hour
        m = bars(t0, 240)
        m["c"][120:180] = 1.1050                                          # the 10:00 H1 bar closes above 1.1040
        m["h"][120:180] = 1.1052
        feed = SynthFeed(m)
        st = alerts.AlertStore(self.tmp)
        info = feed.symbol_info
        alerts._now = lambda: float(t0 + 2 * 3600 + 25 * 60 + 7)          # created at 10:25:07
        a = st.create({"symbol": "EURUSD", "cond": "close_above", "tf": "H1",
                       "geom": {"kind": "level", "price": 1.104}}, symbol_info=info)
        ev = alerts.AlertEngine(feed, st).check(now=t0 + 4 * 3600)
        self.assertEqual([e["bar_t"] for e in ev], [t0 + 2 * 3600], "judged on the 10:00 bar, at its close")
        # the planted old rule (since = the arming minute): the 10:00 bar is skipped, nothing fires
        b = st.create({"symbol": "EURUSD", "cond": "close_above", "tf": "H1", "since": t0 + 2 * 3600 + 25 * 60,
                       "geom": {"kind": "level", "price": 1.104}}, symbol_info=info)
        ev = alerts.AlertEngine(feed, st).check(now=t0 + 4 * 3600)
        self.assertEqual([e for e in ev if e["alert"] == b["id"]], [])

    def test_a_period_alert_armed_mid_minute_ignores_the_earlier_touch(self):
        t0 = _utc("2026-06-10 00:00")
        m = bars(t0 - 86400, 1440 + 600)                                  # yesterday + today 00:00-09:59 at 1.1
        m["h"][700] = 1.1080                                              # yesterday's high: 1.1080
        feed = SynthFeed(m, live=True)
        arm_t = int(m["t"][-1]) + 60                                      # the forming minute
        feed.form = {"t": arm_t, "o": 1.1, "h": 1.1085, "l": 1.0999, "c": 1.1001, "prev_t": arm_t - 60,
                     "prev_c": 1.1}                                       # it already went above 1.1080
        st = alerts.AlertStore(self.tmp)
        alerts._now = lambda: float(arm_t + 30)
        a = st.create({"symbol": "EURUSD", "cond": "above", "geom": {"kind": "period", "tf": "D1", "level": "high"}},
                      symbol_info=feed.symbol_info)
        eng = alerts.AlertEngine(feed, st)
        self.assertEqual(eng.check(now=arm_t + 30), [], "the touch before the alert existed")
        feed.form = {**feed.form, "c": 1.1079, "h": 1.1085}
        self.assertEqual(eng.check(now=arm_t + 40), [])
        feed.form = {**feed.form, "c": 1.1086, "h": 1.1086}               # a new high after arming
        ev = eng.check(now=arm_t + 50)
        self.assertEqual(len(ev), 1)
        self.assertTrue(ev[0]["intrabar"])
        self.assertAlmostEqual(ev[0]["level"], 1.1080)
        # the planted control: the same alert with `since` at the minute (nothing armed) fires on the old touch
        feed.form = {**feed.form, "c": 1.1001, "h": 1.1085}
        st2 = alerts.AlertStore(self.tmp / "b")
        st2.create({"symbol": "EURUSD", "cond": "above", "since": arm_t, "geom": {"kind": "period", "tf": "D1",
                                                                                 "level": "high"}},
                   symbol_info=feed.symbol_info)
        self.assertEqual(len(alerts.AlertEngine(feed, st2).check(now=arm_t + 30)), 1)

    def test_a_symbol_added_to_the_list_later_is_armed_when_first_seen(self):
        if not HAVE_DATA:
            self.skipTest("priceData")
        T0 = _utc("2026-10-01 00:00")
        lists = {"L": ["EURUSD"]}
        feed = CutFeed(END)
        st = alerts.AlertStore(self.tmp)
        alerts._now = lambda: float(T0)
        a = st.create({"scope": {"list": "L"}, "cond": "cross_up", "repeat": "period",
                       "geom": {"kind": "period", "tf": "D1", "level": "high"}},
                      symbol_info=FEED.symbol_info, lists=lists.get)
        eng = alerts.AlertEngine(feed, st, lists=lists.get)
        eng.check(now=T0 + 5)
        self.assertEqual(st.get(a["id"])["per"]["EURUSD"]["armed"], T0)
        lists["L"] = ["EURUSD", "GBPUSD"]
        later = _utc("2026-11-20 00:00")
        alerts._now = lambda: float(later)
        ev = eng.check(now=later)
        gb = [e["bar_t"] for e in ev if e["symbol"] == "GBPUSD"]
        self.assertEqual(st.get(a["id"])["per"]["GBPUSD"]["armed"], later)
        self.assertTrue(all(t >= later for t in gb), "nothing from before GBPUSD joined the list")

    def friday(self, last_bar_server="23:54"):
        """M1 on 2026-06-08 (Mon) to Fri 2026-06-12, 1.10 all week, 1.12 on Friday from 20:00 server."""
        mon = FEED.bin_open("EURUSD", "D1", _utc("2026-06-08 12:00"))      # Monday 00:00 server (UTC 21:00 Sunday)
        fri_end = FEED.bar_end("EURUSD", "D1", mon + 4 * 86400)            # Saturday 00:00 server
        hh, mm = (int(x) for x in last_bar_server.split(":"))
        last = fri_end - 86400 + 60 * (hh * 60 + mm)
        m = bars(mon + 60, (last - mon - 60) // 60 + 1)
        tail = m["t"] >= fri_end - 4 * 3600
        for k in ("o", "c"):
            m[k][tail] = 1.12
        m["h"][tail], m["l"][tail] = 1.1201, 1.1199
        return m, mon, fri_end

    def run_clock(self, m, fri_end, checks, settled_from):
        feed = SynthFeed(m, live=True)
        st = alerts.AlertStore(self.tmp / str(len(list(self.tmp.iterdir()))))
        st.create({"symbol": "EURUSD", "cond": "close_above", "tf": "D1", "since": int(m["t"][0]),
                   "geom": {"kind": "level", "price": 1.11}}, symbol_info=feed.symbol_info)
        eng = alerts.AlertEngine(feed, st)
        if settled_from is not None:
            eng.check(now=settled_from)                                   # the live layer seen up from then
        out = []
        for now in checks:
            out += eng.check(now=now)
        return out

    def test_fridays_d1_closes_by_the_clock_with_planted_controls(self):
        m, mon, fri_end = self.friday()
        fri = fri_end - 86400
        ev = self.run_clock(m, fri_end, [fri_end + 10, fri_end + 31, fri_end + 90], settled_from=fri_end - 600)
        self.assertEqual([e["bar_t"] for e in ev], [fri], "Friday's D1 bar, judged 30 s after its end")
        self.assertIn("closed by the clock", ev[0]["text"])
        self.assertFalse(ev[0]["late"])
        # planted 1: the data stops 20 minutes before the end (a gap, not a market close): no judgement
        m2, _, _ = self.friday(last_bar_server="23:40")
        self.assertEqual(self.run_clock(m2, fri_end, [fri_end + 31, fri_end + 3600], fri_end - 600), [])
        # planted 2: the live layer only just came up (not settled): no judgement yet
        self.assertEqual(self.run_clock(m, fri_end, [fri_end + 31], settled_from=None), [])
        # planted 3: without the clock rule Friday waits for Monday's first bar (the feed's own frames)
        feed = SynthFeed(m, live=False)
        st = alerts.AlertStore(self.tmp / "nolive")
        st.create({"symbol": "EURUSD", "cond": "close_above", "tf": "D1", "since": int(m["t"][0]),
                   "geom": {"kind": "level", "price": 1.11}}, symbol_info=feed.symbol_info)
        self.assertEqual(alerts.AlertEngine(feed, st).check(now=fri_end + 3600), [])


# ================================================================================================ reminders
class NoBars:
    complete_frames = True
    live = None
    name = "none"

    def frame(self, sym, tf):
        z = np.zeros(0)
        return SimpleNamespace(t=z.astype(np.int64), o=z, h=z, l=z, c=z, v=z)

    def symbol_info(self, sym):
        return {"symbol": str(sym or "EURUSD").upper(), "timeframes": ["M1", "H1", "H4", "D1"], "digits": 5,
                "pip": 0.0001}


@unittest.skipIf(pd is None, "needs pandas")
class TestReminders(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r5time_"))
        self.old_now = alerts._now

    def tearDown(self):
        alerts._now = self.old_now
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_once_daily_and_missed_times(self):
        st = alerts.AlertStore(self.tmp)
        now = _utc("2026-12-08 01:00")
        alerts._now = lambda: float(now)
        with self.assertRaises(alerts.AlertError):
            st.create({"geom": {"kind": "time", "at": now - 1}}, symbol_info=NoBars().symbol_info)
        once = st.create({"geom": {"kind": "time", "at": now + 3600}, "message": "London open {{time}}"},
                         symbol_info=NoBars().symbol_info)
        self.assertEqual((once["symbol"], once["repeat"], once["trigger"]), ("", "once", "time"))
        daily = st.create({"symbol": "EURUSD", "geom": {"kind": "time", "daily": "08:00", "tz": "UTC"}},
                          symbol_info=NoBars().symbol_info)
        eng = alerts.AlertEngine(NoBars(), st)
        self.assertEqual(eng.check(now=now + 3599), [])
        ev = eng.check(now=now + 3601)
        self.assertEqual(len(ev), 1)
        self.assertIn("London open 2026-12-08 10:00 MYT", ev[0]["text"])
        self.assertFalse(ev[0]["late"])
        self.assertEqual(st.get(once["id"])["status"], "triggered")
        self.assertEqual(st.get(daily["id"])["next_at"], _utc("2026-12-08 08:00"))
        # ChartLab off for three days: one message, LATE, naming the missed times
        ev = eng.check(now=_utc("2026-12-11 09:00"))
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["bar_t"], _utc("2026-12-11 08:00"))
        self.assertTrue(ev[0]["late"])
        self.assertIn("3 earlier time(s) were missed", ev[0]["text"])
        self.assertEqual(st.get(daily["id"])["next_at"], _utc("2026-12-12 08:00"))
        self.assertEqual(eng.check(now=_utc("2026-12-11 09:05")), [])
        # paused past a one-time reminder: resumed, it expires instead of firing
        r = st.create({"geom": {"kind": "time", "at": _utc("2026-12-12 00:00")}}, symbol_info=NoBars().symbol_info)
        st.update(r["id"], {"status": "paused"})
        alerts._now = lambda: float(_utc("2026-12-13 00:00"))
        st.update(r["id"], {"status": "active"})
        ev = eng.check(now=_utc("2026-12-13 00:00"))
        self.assertEqual([e["alert"] for e in ev], [daily["id"]], "only the daily one (12-12 08:00, LATE)")
        self.assertEqual(st.get(r["id"])["status"], "expired")


# ================================================================================================ the store
@unittest.skipIf(pd is None, "needs pandas")
class TestStoreEditsAndLog(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r5store_"))
        self.old_now, self.old_rot = alerts._now, alerts.ROTATE_BYTES
        self.st = alerts.AlertStore(self.tmp)
        self.info = NoBars().symbol_info

    def tearDown(self):
        alerts._now, alerts.ROTATE_BYTES = self.old_now, self.old_rot
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_edit_rearms_only_on_what_moves_the_alert(self):
        alerts._now = lambda: 1_000_000.0
        a = self.st.create({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level", "price": 1.1}},
                           symbol_info=self.info)
        a["last_t"], a["arm"] = 999_000, {"t": 999_960, "skip": True}
        alerts._now = lambda: 1_000_500.0
        b = self.st.update(a["id"], {"message": "hi {{price}}", "channels": ["app", "telegram"]},
                           symbol_info=self.info)
        self.assertEqual((b["armed"], b["last_t"]), (1_000_000, 999_000), "a message edit does not re-arm")
        b = self.st.update(a["id"], {"geom": {"kind": "level", "price": 1.2}}, symbol_info=self.info)
        self.assertEqual((b["armed"], b["last_t"], b["arm"]), (1_000_500, None, None))
        self.assertEqual(b["name"], "EURUSD crossing 1.20000")
        alerts._now = lambda: 1_000_900.0
        b = self.st.update(a["id"], {"cond": "close_above", "tf": "h4"}, symbol_info=self.info)
        self.assertEqual((b["tf"], b["trigger"], b["armed"]), ("H4", "close", 1_000_900))
        for bad in ({"cond": "enter"}, {"tf": "X9"}, {"repeat": "period"}, {"sound": "gong"}, {"channels": "app"},
                    {"hours": {"from": "8", "to": "9"}}, {"expires": 5}):
            with self.assertRaises(alerts.AlertError, msg=bad):
                self.st.update(a["id"], bad, symbol_info=self.info)
        self.assertEqual(self.st.get(a["id"])["tf"], "H4", "a refused edit changes nothing")
        with self.assertRaises(alerts.AlertError):                      # a symbol change needs the symbol list
            self.st.update(a["id"], {"symbol": "GBPUSD"})
        self.assertEqual(self.st.update(a["id"], {"label": "x"})["label"], "x")

    def test_clone_and_bulk(self):
        alerts._now = lambda: 2_000_000.0
        ids = [self.st.create({"symbol": "EURUSD", "cond": "above", "geom": {"kind": "level", "price": 1 + k / 10}},
                              symbol_info=self.info)["id"] for k in range(4)]
        self.st.get(ids[0])["status"], self.st.get(ids[0])["fired"] = "triggered", 3
        self.st.get(ids[1])["status"] = "expired"
        c = self.st.clone(ids[0])
        self.assertNotEqual(c["id"], ids[0])
        self.assertEqual((c["status"], c["fired"], c["armed"]), ("active", 0, 2_000_000))
        self.assertEqual(self.st.bulk("pause", [ids[2], ids[3], c["id"]]), {"action": "pause", "count": 3})
        alerts._now = lambda: 2_000_100.0
        self.assertEqual(self.st.bulk("resume", [ids[2]])["count"], 1)
        self.assertEqual(self.st.get(ids[2])["armed"], 2_000_100)
        self.assertEqual(self.st.bulk("delete_triggered")["count"], 2)
        self.assertEqual({a["id"] for a in self.st.alerts}, {ids[2], ids[3], c["id"]})
        self.assertEqual(self.st.bulk("delete", [ids[3]])["count"], 1)
        with self.assertRaises(alerts.AlertError):
            self.st.bulk("explode")

    def test_drawing_parts_follow_the_drawing(self):
        alerts._now = lambda: 3_000_000.0
        d = {"id": "f1", "kind": "fib-retracement", "points": [{"time": 1, "price": 1.1}, {"time": 2, "price": 1.2}]}
        a = self.st.create({"symbol": "EURUSD", "cond": "cross", "drawing_id": "f1", "part": {"ratio": 0.5}},
                           symbol_info=self.info, drawings_of=lambda s: [d])
        self.assertAlmostEqual(a["geom"]["price"], 1.15)
        self.assertEqual(a["label"], "fib-retracement fib 0.5")
        alerts._now = lambda: 3_000_600.0
        d2 = {**d, "points": [{"time": 1, "price": 1.0}, {"time": 2, "price": 1.2}]}
        self.assertEqual(self.st.sync_drawings("EURUSD", [d2]), 1)
        self.assertAlmostEqual(self.st.get(a["id"])["geom"]["price"], 1.1)
        self.assertEqual(self.st.get(a["id"])["armed"], 3_000_600)

    def test_the_log_rotates_pages_filters_and_survives_a_restart(self):
        alerts.ROTATE_BYTES = 6000
        n = 0

        def put():
            nonlocal n
            ev = self.st.add_event({"alert": "a1" if n % 2 else "a2", "symbol": "EURUSD" if n % 3 else "XAUUSD",
                                    "name": f"alert {n}", "text": f"tok{n}z " + "x" * 200, "channels": ["app"],
                                    "sent": {"app": "shown in the page"}})
            self.st.log_event(ev)
            n += 1
        while not (self.tmp / "events.1.jsonl").exists():
            put()
        for _ in range(5):
            put()
        self.st.log_delivery(5, {"telegram": "error: HTTP 502"})            # seq 5 sits in the rotated file
        log = self.st.read_log(limit=10)
        self.assertEqual(log["total"], n, "one rotation: both files are read")
        self.assertEqual([e["seq"] for e in log["events"]], list(range(n, n - 10, -1)))
        self.assertTrue(log["more"])
        page2 = self.st.read_log(before=log["events"][-1]["seq"], limit=10)
        self.assertEqual(page2["events"][0]["seq"], n - 10)
        self.assertEqual([e["seq"] for e in self.st.read_log(failed=True)["events"]], [5])
        self.assertEqual({e["symbol"] for e in self.st.read_log(symbol="xauusd", limit=1000)["events"]}, {"XAUUSD"})
        self.assertEqual([e["seq"] for e in self.st.read_log(q="ALERT tok7z", limit=1000)["events"]], [8])
        self.assertEqual(self.st.read_log(alert="a1", limit=1000)["events"][0]["alert"], "a1")
        again = alerts.AlertStore(self.tmp)                                 # a restart reads both files back
        self.assertEqual((again.seq, again.events[-1]["seq"]), (n, n))
        self.assertEqual(again.logged(5)["sent"]["telegram"], "error: HTTP 502")
        # a second rotation drops the oldest file: the Log stays bounded (2 x ROTATE_BYTES)
        first = n
        while self.st.read_log(limit=1)["total"] == n:
            put()
            self.assertLess(n, 10 * first, "the second rotation never came")
        seqs = [e["seq"] for e in self.st.read_log(limit=1000)["events"]]
        self.assertNotIn(1, seqs)
        self.assertEqual(seqs[0], n)
        self.assertEqual(alerts.AlertStore(self.tmp).seq, n, "the seq carries on across rotations")


# ================================================================================================ delivery
class Endpoint:
    """A local HTTP endpoint (Telegram's API shape) that records every POST; ``fail`` answers the next N with 500."""

    def __init__(self):
        self.calls, self.fail = [], 0
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.calls.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n)})
                code, raw = (500, b'{"ok": false}') if outer.fail > 0 else (200, b'{"ok": true, "result": {}}')
                outer.fail -= 1
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def texts(self):
        return [json.loads(c["body"]).get("text", "") for c in self.calls if c["path"].endswith("/sendMessage")]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@unittest.skipIf(pd is None, "needs pandas")
class TestDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r5send_"))
        self.fake = Endpoint()
        self.st = alerts.AlertStore(self.tmp)
        self.st.set_config({"telegram": {"enabled": True, "token": "123:TEST-TOKEN-xyz", "chat_id": "1",
                                         "api_base": self.fake.url}})
        self.eng = alerts.AlertEngine(NoBars(), self.st)
        self.old_now = alerts._now

    def tearDown(self):
        alerts._now = self.old_now
        self.eng.stop(notify=False)
        self.fake.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def event(self, name="EURUSD above 1.1", channels=("app", "telegram"), message=""):
        ev = self.st.add_event({"alert": "a1", "symbol": "EURUSD", "name": name, "text": f"ChartLab alert: {name}",
                                "message": message, "channels": list(channels), "sent": {}})
        self.eng._dispatch(ev)
        return ev

    def test_a_refused_send_closes_its_response_at_once(self):
        """Telegram, its chat list and a webhook refused with an HTTP error close the response where they catch it.
        Before 2026-12-09 it waited for the garbage collector: a ResourceWarning per refused message."""
        tg = {"token": "123:TEST-TOKEN-xyz", "chat_id": "1", "api_base": self.fake.url}
        sends = {"telegram (500)": lambda: alerts.send_telegram(tg, "x", timeout=5),
                 "the chat list (GET refused: 501)": lambda: alerts.telegram_chats(tg),
                 "webhook (500)": lambda: alerts.send_webhook({"url": self.fake.url + "/hook"}, "x", {}, timeout=5)}
        for name, send in sends.items():
            self.fake.fail = 1
            with self.subTest(name), warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter("always")
                with self.assertRaises(alerts.SendError):
                    send()
                gc.collect()
                self.assertEqual([str(w.message) for w in seen if issubclass(w.category, ResourceWarning)], [])
        self.fake.fail = 0

    def test_outbox_backs_off_survives_a_restart_and_gives_up(self):
        clock = [1000.0]
        alerts._now = lambda: clock[0]
        ev = self.event()
        self.assertEqual(ev["sent"], {"app": "shown in the page", "telegram": "queued"})
        self.fake.fail = 2
        t = 1000.0
        self.assertEqual(self.eng.pump(t), 0)
        self.assertTrue(self.st.logged(ev["seq"])["sent"]["telegram"].startswith("retry 1/5 in 5 s"))
        saved = json.loads((self.tmp / "outbox.json").read_text(encoding="utf-8"))
        self.assertEqual((len(saved), saved[0]["tries"], saved[0]["next"]), (1, 1, t + 5))
        eng2 = alerts.AlertEngine(NoBars(), self.st)                     # a restart: the outbox is read back
        self.assertEqual(eng2.pump(t + 4), 0)
        self.assertEqual(len(self.fake.calls), 1, "not before its retry time")
        self.assertEqual(eng2.pump(t + 5), 0)
        self.assertTrue(self.st.logged(ev["seq"])["sent"]["telegram"].startswith("retry 2/5 in 30 s"))
        self.assertEqual(eng2.pump(t + 35), 1)
        self.assertEqual(self.st.logged(ev["seq"])["sent"]["telegram"], "sent")
        self.assertEqual(json.loads((self.tmp / "outbox.json").read_text(encoding="utf-8")), [])
        self.assertNotIn("TEST-TOKEN", (self.tmp / "events.jsonl").read_text(encoding="utf-8"))
        # an endpoint that never answers: five retries, then given up
        clock[0] = 5000.0
        ev = self.event()
        self.fake.fail = 99
        t = 5000.0
        for _ in range(6):
            self.eng.pump(t)
            t += 3600
        self.assertTrue(self.st.logged(ev["seq"])["sent"]["telegram"].startswith("failed after 6 tries"))
        self.assertEqual(self.eng._outbox, [])

    def test_a_burst_is_one_digest_on_telegram_but_not_on_a_webhook(self):
        self.st.set_config({"webhook": {"enabled": True, "url": self.fake.url + "/hook", "format": "json"}})
        evs = [self.event(name=f"alert {k}", channels=("app", "telegram", "webhook")) for k in range(4)]
        self.assertEqual(self.eng.pump(), 5)
        tg = self.fake.texts()
        self.assertEqual(len(tg), 1)
        self.assertTrue(tg[0].startswith("ChartLab: 4 alerts"))
        self.assertEqual(len([c for c in self.fake.calls if c["path"] == "/hook"]), 4)
        for ev in evs:
            self.assertEqual(self.st.logged(ev["seq"])["sent"]["telegram"], "sent (digest of 4)")
            self.assertEqual(self.st.logged(ev["seq"])["sent"]["webhook"], "sent")

    def test_webhook_message_format_and_quiet_hours(self):
        self.st.set_config({"webhook": {"enabled": True, "url": self.fake.url + "/tv", "format": "message"}})
        self.event(channels=("webhook",), message='{"symbol": "EURUSD", "price": 1.1}')
        self.event(channels=("webhook",), message="plain words")
        self.eng.pump()
        hooks = [c for c in self.fake.calls if c["path"] == "/tv"]
        self.assertEqual(json.loads(hooks[0]["body"]), {"symbol": "EURUSD", "price": 1.1})
        self.assertEqual(hooks[0]["headers"]["Content-Type"], "application/json")
        self.assertEqual(hooks[1]["body"], b"plain words")
        self.assertTrue(hooks[1]["headers"]["Content-Type"].startswith("text/plain"))
        self.st.set_config({"quiet": {"enabled": True, "from": "00:00", "to": "23:59", "tz": "UTC",
                                      "channels": ["telegram"]}})
        alerts._now = lambda: float(_utc("2026-12-08 12:00"))
        ev = self.event()
        self.assertEqual(ev["sent"], {"app": "shown in the page", "telegram": "skipped: quiet hours"})
        self.assertEqual(self.eng._outbox, [])

    def test_deliver_takes_its_outbox_entry_and_resend(self):
        ev = self.event()
        out = self.eng.deliver(ev)
        self.assertEqual(out["sent"], {"app": "shown in the page", "telegram": "sent"})
        self.assertEqual(self.eng._outbox, [])
        self.assertEqual(self.eng.pump(), 0)
        self.assertEqual(len(self.fake.texts()), 1, "nothing goes twice")
        r = self.eng.resend(ev["seq"])
        self.assertEqual(r["sent"], {"telegram": "sent"})
        self.assertEqual(len(self.fake.texts()), 2)
        with self.assertRaises(alerts.AlertError):
            self.eng.resend(ev["seq"], ["app"])
        with self.assertRaises(alerts.AlertError):
            self.eng.resend(99999)

    def test_stop_message_and_the_gap_on_the_next_start(self):
        self.st.create({"symbol": "EURUSD", "cond": "above", "channels": ["app", "telegram"],
                        "geom": {"kind": "level", "price": 9.0}}, symbol_info=NoBars().symbol_info)
        self.eng.start()
        self.eng.stop()
        self.assertTrue(any("ChartLab stopped" in x for x in self.fake.texts()), self.fake.texts())
        alive = json.loads((self.tmp / "alive.json").read_text(encoding="utf-8"))
        self.assertTrue(alive["stopped"])
        alive["t"] -= 7200
        (self.tmp / "alive.json").write_text(json.dumps(alive), encoding="utf-8")
        eng = alerts.AlertEngine(NoBars(), self.st)
        eng._report_gap()
        gap = [e for e in self.st.events if e.get("gap")]
        self.assertEqual(len(gap), 1)
        self.assertIn("was stopped from", gap[0]["text"])
        self.assertEqual(gap[0]["sent"]["telegram"], "queued")
        eng.stop(notify=False)


# ================================================================================================ server routes
@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestServerRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.srv = server.make_server(0, root=REAL_PRICEDATA, workspace=Path(self.tmp.name) / "ws", alert_engine=False)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_routes(self):
        st, meta = self.call("GET", "/api/alerts/meta")
        self.assertEqual(st, 200)
        self.assertIn("EMA", meta["indicators"])
        self.assertIn("move", meta["for_geom"])
        ind = {"symbol": "EURUSD", "tf": "H1", "cond": "cross_up", "geom": {"kind": "indicator",
               "a": {"src": "ind", "id": "EMA", "params": {"length": 9}},
               "b": {"src": "ind", "id": "EMA", "params": {"length": 21}}}}
        st, j = self.call("POST", "/api/alerts", ind)
        self.assertEqual((st, j["alert"]["name"]), (200, "EURUSD H1 EMA 9 crossing up EMA 21"))
        aid = j["alert"]["id"]
        st, j = self.call("POST", f"/api/alerts/{aid}/clone")
        self.assertEqual(st, 200)
        clone = j["alert"]["id"]
        st, j = self.call("PUT", f"/api/alerts/{clone}", {"cond": "cross_down", "tf": "H4"})
        self.assertEqual((st, j["alert"]["name"]), (200, "EURUSD H4 EMA 9 crossing down EMA 21"))
        st, j = self.call("PUT", f"/api/alerts/{clone}", {"symbol": "NOPE"})
        self.assertEqual(st, 400)
        st, j = self.call("POST", "/api/alerts/bulk", {"action": "pause", "ids": [aid, clone]})
        self.assertEqual(j, {"action": "pause", "count": 2})
        st, j = self.call("POST", "/api/alerts/bulk", {"action": "nope"})
        self.assertEqual(st, 400)
        # a level alert: its distance now
        m1 = self.srv.feed.frame("EURUSD", "M1")
        lv = round(float(m1.c[-1]) + 0.0050, 5)
        st, j = self.call("POST", "/api/alerts", {"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level",
                                                                                                "price": lv}})
        lid = j["alert"]["id"]
        st, j = self.call("GET", "/api/alerts/distance")
        self.assertAlmostEqual(j["distance"][lid]["dist_pips"], 50.0, delta=0.11)
        # a watchlist alert: the list must exist; its symbols are watched
        st, wl = self.call("GET", "/api/watchlists")
        doc = wl["doc"]
        doc["lists"].append({"name": "Pair test", "rows": [{"symbol": "GBPUSD"}, {"symbol": "USDJPY"}]})
        st, _ = self.call("PUT", "/api/watchlists", {"doc": doc, "base": wl["rev"]})
        self.assertEqual(st, 200)
        body = {"scope": {"list": "Pair test"}, "cond": "cross", "geom": {"kind": "period", "tf": "D1",
                                                                          "level": "low"}}
        st, j = self.call("POST", "/api/alerts", body)
        self.assertEqual((st, j["alert"]["repeat"]), (200, "period"))
        self.assertTrue({"GBPUSD", "USDJPY"} <= set(self.srv.alert_engine.watched_symbols()))
        st, j = self.call("POST", "/api/alerts", {**body, "scope": {"list": "No such list"}})
        self.assertEqual(st, 400)
        st, j = self.call("POST", "/api/alerts", {**body, "geom": {"kind": "level", "price": 1.1}})
        self.assertEqual(st, 400, "a price is one symbol's")
        # a fired alert links to the chart at its bar; the Log has it; a re-send needs an outside channel
        since = _utc("2026-11-02 08:00")
        i = int(np.searchsorted(m1.t, since))
        st, j = self.call("POST", "/api/alerts", {"symbol": "EURUSD", "cond": "above", "since": since,
                                                  "geom": {"kind": "level", "price": round(float(m1.l[i]) - 0.01, 5)}})
        st, j = self.call("POST", "/api/alerts/check", {})
        fired = [e for e in j["fired"] if e["alert"] == j["fired"][0]["alert"]]
        self.assertTrue(fired)
        self.assertIn(f"Chart: http://127.0.0.1:{self.srv.server_address[1]}/?symbol=EURUSD&tf=M5&t=", fired[0]["text"])
        st, j = self.call("GET", "/api/alerts/log?limit=5")
        self.assertEqual(j["events"][0]["seq"], fired[-1]["seq"])
        st, j = self.call("POST", "/api/alerts/resend", {"seq": fired[0]["seq"]})
        self.assertEqual(st, 400)


# ================================================================================================ the page (alerts.js)
try:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from cdp import Browser, edge_path  # noqa: E402
    HAVE_BROWSER = edge_path() is not None
except ImportError:  # pragma: no cover
    HAVE_BROWSER = False
ALT = 1


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and Microsoft Edge")
class AlertsPageTest(unittest.TestCase):
    """Headless Edge on priceData's bars, a temp workspace, a free port (never the owner's), the engine thread off
    (each test runs the checks itself); a webhook to a local fake endpoint only."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_alpage_"))
        cls.feed = feeds.PriceDataFeed(REAL_PRICEDATA)
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False, feed=cls.feed)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1500, height=900, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        with self.srv.alert_store.lock:
            self.srv.alert_store.alerts = []
            self.srv.alert_store.save()
        (self.srv.workspace.path / "drawings" / "EURUSD.json").unlink(missing_ok=True)

    def open_page(self, query="symbol=EURUSD&tf=H1"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win=al{self._testMethodName[-6:]}&{query}")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.alerts() && "
                    "WS.watch() && WS.watch().debug().active", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def js(self, expr, timeout=None):
        return self.b.eval(expr, timeout=timeout)

    def set(self, el_id, value, event="change"):
        self.js(f"(function(){{var e=document.getElementById({json.dumps(el_id)}); e.value={json.dumps(value)};"
                f"e.dispatchEvent(new Event({json.dumps(event)}, {{bubbles:true}}));}})()")

    def click_id(self, el_id):
        self.js(f"document.getElementById({json.dumps(el_id)}).click()")

    def store(self):
        return json.loads(json.dumps(self.srv.alert_store.alerts))

    def dialog_done(self, n):
        self.b.wait(f"document.getElementById('modal').classList.contains('hide') || "
                    f"document.getElementById('aErr').textContent", timeout=20)
        err = self.js("document.getElementById('aErr') ? document.getElementById('aErr').textContent : ''")
        self.assertEqual(err, "", "the server refused the alert")
        self.b.wait(f"WS.debug().alerts.length === {n}", timeout=20)

    def new_dialog(self, **pre):
        self.js(f"WS.alerts().dialog({json.dumps(pre)})")
        self.b.wait("document.getElementById('aGo')", timeout=20)

    def no_errors(self):
        self.assertEqual(self.b.errors, [], "page errors")

    def chart_xy(self, price):
        """Client coordinates of a price on the first chart, in the middle of its plot."""
        return self.js(f"(function(){{var c=WS.cells()[0], r=c.chEl.getBoundingClientRect(), y=c.series.priceToCoordinate({price});"
                       f"return {{x:r.left+r.width*0.45, y:r.top+y, top:r.top}};}})()")

    def test_p1_the_dialog_makes_every_kind(self):
        self.open_page()
        lists = self.js("WS.watch().listNames()")
        self.assertTrue(lists, "the default watchlist")
        # an indicator: EMA 9 crossing up EMA 21 at the H1 close
        self.new_dialog(symbol="EURUSD")
        self.set("aKind", "indicator")
        self.set("aA_src", "ind")
        self.set("aA_id", "EMA")
        self.set("aA_p_length", "9", "input")
        self.set("aB_p_length", "21", "input")
        self.set("aCond", "cross_up")
        self.set("aTf", "H1")
        self.assertFalse(self.js("document.querySelector('#mBody .r-tf').classList.contains('hide')"), "the TF row shows")
        self.assertTrue(self.js("document.querySelector('#mBody .r-trig').classList.contains('hide')"))
        self.click_id("aGo")
        self.dialog_done(1)
        a = self.store()[0]
        self.assertEqual((a["name"], a["tf"], a["trigger"]), ("EURUSD H1 EMA 9 crossing up EMA 21", "H1", "close"))
        # a move: 15 pips up within 30 minutes, intrabar
        self.new_dialog(symbol="EURUSD")
        self.set("aKind", "move")
        self.set("aCond", "move_up")
        self.set("aAmt", "15", "input")
        self.set("aMin", "30", "input")
        self.click_id("aGo")
        self.dialog_done(2)
        self.assertEqual(self.store()[1]["geom"], {"kind": "move", "amount": 15.0, "unit": "pips", "minutes": 30})
        # a watchlist alert: yesterday's high on every symbol of the list, once per day
        self.new_dialog(symbol="EURUSD")
        self.set("aScope", "list:" + lists[0])
        self.assertTrue(self.js("document.querySelector('#aKind option[value=level]').disabled"), "a price is one symbol's")
        self.set("aKind", "period")
        self.set("aPLv", "high")
        self.set("aCond", "cross_up")
        self.assertEqual(self.js("document.getElementById('aRep').value"), "period")
        self.click_id("aGo")
        self.dialog_done(3)
        a = self.store()[2]
        self.assertEqual((a["scope"], a["repeat"], a["geom"]), ({"list": lists[0]}, "period",
                                                                 {"kind": "period", "tf": "D1", "level": "high"}))
        # a reminder: 08:00 London on weekdays
        self.new_dialog(symbol="EURUSD")
        self.set("aKind", "time")
        self.set("aDaily", "08:00", "input")
        self.set("aZone", "Europe/London")
        self.click_id("aGo")
        self.dialog_done(4)
        a = self.store()[3]
        self.assertEqual((a["symbol"], a["geom"]), ("", {"kind": "time", "daily": "08:00", "tz": "Europe/London",
                                                         "days": [0, 1, 2, 3, 4]}))
        # two conditions on one H1 bar
        last = self.js("WS.debug().cells[0].lastBar.c")
        self.new_dialog(symbol="EURUSD")
        self.set("aKind", "multi")
        self.set("aP0Price", f"{last:.5f}", "input")
        self.set("aTf", "H1")
        self.click_id("aGo")
        self.dialog_done(5)
        a = self.store()[4]
        self.assertEqual((a["cond"], [p["geom"]["kind"] for p in a["geom"]["parts"]]), ("all", ["level", "indicator"]))
        # a rectangle (inside, its own time span) and a fib level, from drawings
        t_last = self.js("WS.debug().cells[0].last")
        self.js("(function(t){var c=WS.cells()[0], off=WS.debug().off;"
                "c.dm.add({kind:'rectangle', points:[{time:t-40*3600+off, price:%s}, {time:t-10*3600+off, price:%s}]});"
                "c.dm.add({kind:'fib-retracement', points:[{time:t-30*3600+off, price:1.0}, {time:t-5*3600+off, price:1.2}]});"
                "return c.flushDrawings(true);})(%d)" % (last - 0.003, last + 0.003, t_last), timeout=30)
        saved = {d["kind"]: d for d in self.srv.workspace.drawings("EURUSD")[0]}
        for n, (kind, extra) in enumerate((("rectangle", None), ("fib-retracement", "0.618"))):
            d = saved[kind]
            self.new_dialog(symbol="EURUSD", drawing=d)
            if extra:
                self.set("aRatio", extra)
            else:
                self.assertTrue(self.js("document.getElementById('aSpan').checked"))
                self.set("aCond", "inside")
            self.click_id("aGo")
            self.dialog_done(6 + n)
        by = {a["drawing"]["kind"]: a for a in self.store() if a.get("drawing")}
        z, ts = by["rectangle"]["geom"], sorted(int(q["time"]) for q in saved["rectangle"]["points"])
        self.assertEqual((z["kind"], z["t1"], z["t2"]), ("zone", ts[0], ts[1]))
        self.assertEqual(by["rectangle"]["drawing"]["part"], {"span": True})
        self.assertEqual(by["rectangle"]["cond"], "inside")
        self.assertAlmostEqual(by["fib-retracement"]["geom"]["price"],
                               alerts.geom_from_drawing(saved["fib-retracement"], {"ratio": 0.618})["price"], places=9)
        self.no_errors()

    def test_p2_edit_list_search_sort_distance_bulk(self):
        self.open_page()
        last = self.js("WS.debug().cells[0].lastBar.c")
        for k, dp in enumerate((0.0050, -0.0020, 0.0100)):
            self.srv.alert_store.create({"symbol": "EURUSD", "cond": "cross", "label": f"lab{k}",
                                         "geom": {"kind": "level", "price": round(last + dp, 5)}}, symbol_info=self.feed.symbol_info)
        self.js("WS.refreshAlerts()")
        self.js("document.querySelector('#side .tab[data-side=alerts]').click()")
        self.b.wait("document.querySelectorAll('#alRows .al').length === 3", timeout=20)
        self.b.wait("Object.keys(WS.debug().alertUi.dist).length === 3", timeout=30)
        self.b.wait("document.querySelector('#alRows .dist').textContent.indexOf('pips away') >= 0", timeout=20)
        self.set("alQ", "lab1", "input")
        self.assertEqual(self.js("document.querySelectorAll('#alRows .al').length"), 1)
        self.set("alQ", "", "input")
        self.set("alSort", "distance")
        order = self.js("Array.prototype.map.call(document.querySelectorAll('#alRows .al'), function(r){return r.dataset.id;})")
        d = self.js("WS.debug().alertUi.dist")
        self.assertEqual(order, sorted(order, key=lambda i: abs(d[i]["dist_pips"])))
        # edit the nearest: filled in, a new condition re-arms it
        aid = order[0]
        before = json.loads(json.dumps(self.srv.alert_store.get(aid)))      # a copy: the edit changes it in place
        self.js("document.querySelector('#alRows .al[data-id=\"%s\"] a[data-a=edit]').click()" % aid)
        self.b.wait("document.getElementById('aGo')", timeout=20)
        self.assertEqual(self.js("document.getElementById('aCond').value"), "cross")
        self.assertAlmostEqual(float(self.js("document.getElementById('aPrice').value")), before["geom"]["price"], places=5)
        self.assertEqual(self.js("document.getElementById('aLabel').value"), before["label"])
        time.sleep(1.1)
        self.set("aCond", "cross_down")
        self.click_id("aGo")
        self.dialog_done(3)
        after = self.srv.alert_store.get(aid)
        self.assertEqual(after["cond"], "cross_down")
        self.assertGreater(after["armed"], before["armed"], "a new condition arms it again")
        # clone, then pause the shown ones in one go
        self.js("document.querySelector('#alRows .al[data-id=\"%s\"] a[data-a=clone]').click()" % aid)
        self.b.wait("WS.debug().alerts.length === 4", timeout=20)
        self.js("document.getElementById('alBulk').click()")
        self.js("document.querySelector('#pop .it').click()")
        self.b.wait("WS.debug().alerts.every(function(a){return a.status==='paused';})", timeout=20)
        self.assertTrue(all(a["status"] == "paused" for a in self.store()))
        self.no_errors()

    def test_p3_drag_menu_plus_and_alt_a(self):
        self.open_page()
        last = self.js("WS.debug().cells[0].lastBar.c")
        price = round(last + 0.0010, 5)
        a = self.srv.alert_store.create({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level", "price": price}},
                                        symbol_info=self.feed.symbol_info)
        self.js("WS.refreshAlerts()")
        self.b.wait("WS.debug().cells[0].alertLines === 1", timeout=20)
        self.b.pump(0.5)
        p = self.chart_xy(price)
        armed0 = a["armed"]
        time.sleep(1.1)
        # drag the line down by 40 px: the alert moves and is armed again
        self.b.mouse("mouseMoved", p["x"], p["y"])
        self.b.mouse("mousePressed", p["x"], p["y"], button="left", clickCount=1)
        for k in range(1, 9):
            self.b.mouse("mouseMoved", p["x"], p["y"] + 5 * k, button="left", buttons=1)
        want = self.js("(function(){var c=WS.cells()[0], r=c.chEl.getBoundingClientRect(); return c.series.coordinateToPrice(%f - r.top);})()"
                       % (p["y"] + 40))
        self.b.mouse("mouseReleased", p["x"], p["y"] + 40, button="left", clickCount=1)
        for _ in range(50):
            g = self.srv.alert_store.get(a["id"])["geom"]
            if abs(g["price"] - price) > 1e-9:
                break
            self.b.pump(0.2)
        self.assertAlmostEqual(g["price"], round(want, 5), places=5)
        self.assertGreater(self.srv.alert_store.get(a["id"])["armed"], armed0)
        self.assertFalse(self.js("WS.debug().alertUi.drag"))
        # right-click near the line: edit / pause / delete
        self.b.pump(0.5)
        q = self.chart_xy(g["price"])
        self.b.mouse("mousePressed", q["x"], q["y"] + 2, button="right", clickCount=1)
        self.b.mouse("mouseReleased", q["x"], q["y"] + 2, button="right", clickCount=1)
        self.b.pump(0.3)
        menu = self.js("document.getElementById('pop').innerText")
        self.assertIn("Edit alert", menu)
        self.assertIn("Pause this alert", menu)
        self.b.key("Escape", "Escape")
        # "+" at the crosshair: an alert there
        y2 = q["y"] - 120
        self.b.mouse("mouseMoved", q["x"], y2)
        self.b.pump(0.3)
        self.assertFalse(self.js("WS.cells()[0].alPlus.classList.contains('hide')"), "the + shows at the crosshair")
        top = self.js("WS.cells()[0].alPlus.getBoundingClientRect().top")
        yc = self.js("(function(){var c=WS.cells()[0]; return c.chEl.getBoundingClientRect().top + c.series.priceToCoordinate(c.crossPrice);})()")
        self.assertLess(abs(top + 9 - yc), 2, "on the crosshair's price (the magnet may move it off the mouse)")
        cross = self.js("WS.cells()[0].crossPrice")
        self.js("WS.cells()[0].alPlus.click()")
        self.assertIn("Add alert at", self.js("document.getElementById('pop').innerText"))
        self.js("document.querySelector('#pop .it').click()")
        self.b.wait("document.getElementById('aPrice')", timeout=20)
        self.assertAlmostEqual(float(self.js("document.getElementById('aPrice').value")), cross, places=4)
        self.js("document.getElementById('mClose').click()")
        # Alt+A at the crosshair price
        self.b.mouse("mouseMoved", q["x"], y2 + 60)
        self.b.pump(0.3)
        cross = self.js("WS.cells()[0].crossPrice")
        self.b.key("a", "KeyA", modifiers=ALT)
        self.b.wait("document.getElementById('aPrice')", timeout=20)
        self.assertAlmostEqual(float(self.js("document.getElementById('aPrice').value")), cross, places=4)
        self.js("document.getElementById('mClose').click()")
        self.no_errors()

    def test_p4_fired_card_show_on_chart_log_resend_link_and_ringing(self):
        fake = Endpoint()
        try:
            self.srv.alert_store.set_config({"webhook": {"enabled": True, "url": fake.url + "/hook", "format": "json"}})
            self.open_page()
            m1 = self.feed.frame("EURUSD", "M1")
            since = int(m1.t[-2000])
            lvl = round(float(np.max(m1.h[-2000:])) - 0.0001, 5)
            self.js("WS.state().notify.repeat = true; WS.state().notify.sound = true")
            self.srv.alert_store.create({"symbol": "EURUSD", "cond": "cross", "since": since, "channels": ["app", "webhook"],
                                         "geom": {"kind": "level", "price": lvl}}, symbol_info=self.feed.symbol_info)
            ev = self.srv.alert_engine.check()
            self.assertTrue(ev)
            self.b.wait("WS.debug().alertUi.cards.length >= 1", timeout=20)
            self.assertTrue(self.js("WS.debug().alertUi.ringing"), "repeat until dismissed")
            # Show on chart: the chart opens at the bar (M5)
            self.js("document.querySelector('.alCard [data-a=show]').click()")
            self.b.wait("WS.debug().cells[0].tf === 'M5' && WS.debug().cells[0].busy <= 0", timeout=30)
            v = self.js("WS.debug().cells[0].visible")
            self.assertTrue(v["from"] <= ev[0]["bar_t"] <= v["to"], (v, ev[0]["bar_t"]))
            self.js("document.querySelector('.alCard .x').click()")
            self.b.wait("!WS.debug().alertUi.ringing", timeout=10)
            # the Log: the webhook still queued (the sender thread is off here); a re-send sends it now
            self.js("document.querySelector('#side .tab[data-side=alerts]').click()")
            self.js("WS.alerts().openLog()", timeout=30)
            self.b.wait("WS.debug().alertUi.log.indexOf(%d) >= 0" % ev[0]["seq"], timeout=20)
            row = "#lgRows .lg[data-seq=\"%d\"]" % ev[0]["seq"]
            self.assertIn("webhook: queued", self.js(f"document.querySelector('{row}').innerText"))
            self.js(f"document.querySelector('{row} [data-a=resend]').click()")
            self.b.wait(f"document.querySelector('{row}') && document.querySelector('{row}').innerText.indexOf('webhook: sent') >= 0",
                        timeout=30)
            self.assertEqual(len([c for c in fake.calls if c["path"] == "/hook"]), 1)
            # the message's link opens the page at the bar
            link = ev[0]["link"]
            self.assertIn("symbol=EURUSD&tf=M5&t=%d" % ev[0]["bar_t"], link)
            self.open_page(link.split("?", 1)[1].replace("tf=M5", "tf=M15"))
            self.b.wait("WS.debug().cells[0].tf === 'M15' && WS.debug().cells[0].visible", timeout=30)
            v = self.js("WS.debug().cells[0].visible")
            self.assertTrue(v["from"] <= ev[0]["bar_t"] <= v["to"], (v, ev[0]["bar_t"]))
            self.no_errors()
        finally:
            fake.close()

    def test_p5_a_burst_is_one_card_and_one_sound(self):
        """Three or more fired in one pass (a refresh delivering hours of bars, a watchlist rule at a new day) are one
        card and one sound on the page, as the server's digest for Telegram / e-mail. Control: two at once are two."""
        self.open_page()
        m1 = self.feed.frame("EURUSD", "M1")
        since = int(m1.t[-2000])
        lo, hi = float(np.min(m1.l[-2000:])), float(np.max(m1.h[-2000:]))
        self.js("WS.state().notify.sound = true; WS.state().notify.repeat = false; WS.state().notify.soundName = 'beep';"
                "window.__osc = 0; (function(){var P = (window.AudioContext || window.webkitAudioContext).prototype,"
                " f = P.createOscillator; P.createOscillator = function(){ window.__osc++; return f.apply(this, arguments); };})()")

        def fire(n, base):
            for k in range(n):
                self.srv.alert_store.create({"symbol": "EURUSD", "cond": "cross", "since": since, "channels": ["app"],
                                             "geom": {"kind": "level", "price": round(lo + (hi - lo) * (base + k + 1) / 20, 5)}},
                                            symbol_info=self.feed.symbol_info)
            return self.srv.alert_engine.check()

        ev = fire(2, 0)                                     # control: two at once, two cards, two beeps (two tones each)
        self.assertEqual(len(ev), 2)
        self.b.wait("WS.debug().alertUi.cards.length === 2", timeout=20)
        self.b.pump(0.3)
        self.assertEqual(self.js("window.__osc"), 4)
        self.js("Array.prototype.forEach.call(document.querySelectorAll('.alCard .x'), function(x){ x.click(); })")
        self.b.wait("WS.debug().alertUi.cards.length === 0", timeout=10)
        ev = fire(6, 4)                                     # a burst: one card (the newest five, +1 more), one beep
        self.assertEqual(len(ev), 6)
        self.b.wait("WS.debug().alertUi.cards.length === 1", timeout=20)
        self.b.pump(0.5)
        self.assertEqual(self.js("WS.debug().alertUi.cards[0].n"), 6)
        self.assertEqual(self.js("window.__osc"), 6)
        txt = self.js("document.querySelector('.alCard').innerText")
        self.assertIn("6 alerts fired", txt)
        self.assertIn("+1 more", txt)
        self.assertEqual(self.js("document.querySelectorAll('.alCard [data-a=show]').length"), 5)
        newest = max(ev, key=lambda e: e["seq"])
        self.assertIn(newest["name"], self.js("document.querySelector('.alCard .small').innerText"), "the newest first")
        self.js("document.querySelector('.alCard [data-a=log]').click()")   # the Log holds all six
        self.b.wait("WS.debug().alertUi.tab === 'log' && document.querySelector('#side .tab[data-side=alerts]').classList"
                    ".contains('on') && " + " && ".join(f"WS.debug().alertUi.log.indexOf({e['seq']}) >= 0" for e in ev),
                    timeout=20)
        self.no_errors()


if __name__ == "__main__":
    unittest.main()
