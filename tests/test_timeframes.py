"""Round 5, Phase 3: any timeframe (``timeframes.py``; owner 2026-12-07: "3M 6M 1Y 2Y 3Y ... custom timeframes").

Data integrity, each with a planted control that must FAIL so the check is shown to have power:

* names: typed text -> timeframes, the same in Python and core.js (one list of inputs, both answers compared);
* the fold equals an INDEPENDENT reference: bins labelled by plain datetime arithmetic written here (not the module's
  numpy), on priceData's real EURUSD and BTCUSD (which trades at weekends: calendar days for D<n>); a reference on the
  wrong anchor (D2 from a Tuesday, W2 a week late, MN3 from February, M7 one minute late) disagrees;
* MT5's own built timeframes (M2..H12) are unchanged: the new fold equals ``aggregate_m1`` bar for bar;
* D / W / MN / Y folded from priceData's D1 / W1 / MN equal the same fold of M1 (two sources, one answer);
* cut tests: data cut at a later START (paging) or an earlier END (time T) never moves a boundary or changes a
  complete bin; a bin still forming at T is not shown; a first bin the cut truncated is left out (control: kept, it
  is a wrong bar);
* the feed: custom frames on the UTC axis equal the fold, every replay bin of an M1 minute is the bar holding it
  (control: the weekday count used for BTCUSD's D2 puts minutes in the wrong bar);
* live: a custom timeframe spliced from clean + live equals the same timeframe from the uncut data; the forming bar
  of a custom timeframe folds its whole bin.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_DATA, REAL, FakeSync, make_root, pd  # noqa: E402

if pd is not None:
    import numpy as np
    from chartlab import feeds, pricedata, sources, timeframes as T  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
COLS = ["Open", "High", "Low", "Close", "Volume"]
TYPED = ["90", "4h", "4 H", "2d", "3w", "3mn", "3 months", "1y", "2 years", "M15", "m60", "H24", "MN", "mn", "MN1", "MN12",
         "MN3", "Y3", "1440", "M1440", "M1441", "H23", "H25", "D365", "D366", "W104", "W105", "MN120", "MN132", "Y10",
         "Y11", "0", "M0", "", "  ", "abc", "3x", "4hr", "45 min", "7", "60", "120", "1 week", "12mo", "S5", "1.5h"]


def _have_node():
    return NODE is not None


@unittest.skipUnless(pd is not None, "needs pandas")
class NamesTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(T.parse("90"), ["M90", "D90", "W90", "MN90"])     # 90 hours is out of range
        self.assertEqual(T.parse("4h"), ["H4"])
        self.assertEqual(T.parse("3 months"), ["MN3"])
        self.assertEqual(T.parse("1y"), ["Y1"])
        self.assertEqual(T.parse("60"), ["H1", "D60", "W60", "Y5"])         # M60 is H1, MN60 is Y5
        self.assertEqual(T.parse("MN"), ["MN"])
        self.assertEqual(T.parse("abc"), [])
        self.assertEqual(T.canonical("M240"), "H4")
        self.assertEqual(T.canonical("MN12"), "Y1")
        self.assertEqual(T.canonical("MN1"), "MN")
        self.assertEqual(T.source("MN3"), "MN")
        self.assertEqual(T.source("D2"), "D1")
        self.assertEqual(T.source("M7"), "M1")
        self.assertEqual(T.label("MN3"), "3 months")
        for bad in ("H24x", "H30", "D366", "S5", "", "M0"):
            with self.assertRaises(T.TimeframeError, msg=bad):
                T.canonical(bad)

    @unittest.skipUnless(_have_node(), "needs node")
    def test_python_and_core_js_read_typed_text_the_same(self):
        js = ("const C=require(process.argv[1]); const xs=JSON.parse(process.argv[2]);"
              "console.log(JSON.stringify(xs.map(x=>[C.tfParse(x), C.tfCanonical(x), C.tfCanonical(x)?C.tfLabel(x):null])))")
        r = subprocess.run([NODE, "-e", js, str(ROOT / "assets" / "workstation" / "core.js"), json.dumps(TYPED)],
                           capture_output=True, text=True, timeout=60)
        got = json.loads(r.stdout)

        def canon(x):
            try:
                return T.canonical(x)
            except T.TimeframeError:
                return None
        want = [[T.parse(x), canon(x), T.label(x) if canon(x) else None] for x in TYPED]
        self.assertEqual(got, want)


# ---------------------------------------------------------------------- an independent reference
MONDAY, SUNDAY = dt.date(2001, 1, 1), dt.date(2000, 1, 2)


def ref_labels(index, tf, weekends=False, anchor_shift=0):
    """Bin labels by plain datetime arithmetic, one distinct day / minute at a time. ``anchor_shift`` moves the anchor
    (the planted control): minutes for M / H, days for D / W, months for MN, years for Y."""
    unit, n = T.split(T.canonical(tf))
    idx = pd.DatetimeIndex(index)
    if unit in ("M", "H"):
        step = n                                              # minutes for M, hours for H
        out = []
        for t in idx:
            if unit == "M":
                mins = t.hour * 60 + t.minute - anchor_shift
                k = mins // step * step + anchor_shift
                out.append(pd.Timestamp(t.date()) + pd.Timedelta(minutes=k))
            else:
                k = (t.hour - anchor_shift) // step * step + anchor_shift
                out.append(pd.Timestamp(t.date()) + pd.Timedelta(hours=k))
        return pd.DatetimeIndex(out)
    days = sorted({t.date() for t in idx})
    lab = {}
    if unit == "D":
        anchor = MONDAY + dt.timedelta(days=anchor_shift)
        if weekends:
            for d in days:
                k = (d - anchor).days
                lab[d] = anchor + dt.timedelta(days=k // n * n)
        else:                                                   # count weekdays from the anchor, one day at a time
            first_of = {}
            d, k = anchor, 0
            while d <= days[-1]:
                if d.weekday() < 5:
                    first_of.setdefault(k // n, d)
                    lab[d] = first_of[k // n]
                    k += 1
                d += dt.timedelta(days=1)
            lab = {d: lab[d] for d in days}
    elif unit == "W":
        anchor = SUNDAY + dt.timedelta(days=anchor_shift)
        for d in days:
            sunday = d - dt.timedelta(days=(d.weekday() + 1) % 7)
            k = (sunday - anchor).days // 7
            lab[d] = anchor + dt.timedelta(days=k // n * n * 7)
    elif unit == "MN":
        for d in days:
            m = d.year * 12 + d.month - 1 - anchor_shift
            m = m // n * n + anchor_shift
            lab[d] = dt.date(m // 12, m % 12 + 1, 1)
    else:
        for d in days:
            lab[d] = dt.date((d.year - anchor_shift) // n * n + anchor_shift, 1, 1)
    return pd.DatetimeIndex([pd.Timestamp(lab[t.date()]) for t in idx])


def ref_build(src, tf, weekends=False, anchor_shift=0):
    lab = ref_labels(src.index, tf, weekends, anchor_shift)
    out = src[COLS].groupby(lab, sort=True).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last",
                                                 "Volume": "sum"})
    return out


def same(a, b):
    return a.index.equals(b.index) and np.array_equal(a[COLS].to_numpy(), b[COLS].to_numpy())


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class ReferenceBuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = {}
        for sym in ("EURUSD", "BTCUSD"):
            for tf in ("D1", "W1", "MN"):
                cls.src[sym, tf] = pricedata.load_frame(sym, tf, clock="server")
            m1 = pricedata.load_frame(sym, "M1", clock="server")
            cls.src[sym, "M1"] = m1[m1.index >= m1.index[-1] - pd.Timedelta(days=120)]   # 4 months: the M / H folds
        cls.wk = {"EURUSD": False, "BTCUSD": True}

    def test_weekend_flag(self):
        fd = feeds.PriceDataFeed()
        self.assertEqual((fd.weekends("EURUSD"), fd.weekends("BTCUSD"), fd.weekends("XAUUSD")), (False, True, False))

    def test_fold_equals_the_reference(self):
        n = 0
        for sym in ("EURUSD", "BTCUSD"):
            for tf in ("M7", "M45", "M90", "H5", "H7", "D2", "D3", "D5", "W2", "W3", "MN3", "MN4", "MN6", "Y1", "Y2", "Y3"):
                with self.subTest(sym=sym, tf=tf):
                    src = self.src[sym, T.source(tf)]
                    got = T.build(src, tf, self.wk[sym])
                    want = ref_build(src, tf, self.wk[sym])
                    self.assertTrue(same(got, want), f"{sym} {tf}")
                    n += len(got)
        self.assertGreater(n, 40_000)

    def test_planted_wrong_anchor_is_caught(self):
        for sym, tf, shift in (("EURUSD", "D2", 1), ("BTCUSD", "D2", 1), ("EURUSD", "W2", 7), ("EURUSD", "MN3", 1),
                               ("EURUSD", "M7", 1), ("EURUSD", "H5", 1), ("EURUSD", "Y2", 1), ("BTCUSD", "W3", 7)):
            with self.subTest(sym=sym, tf=tf):
                src = self.src[sym, T.source(tf)]
                got = T.build(src, tf, self.wk[sym])
                self.assertFalse(same(got, ref_build(src, tf, self.wk[sym], anchor_shift=shift)), f"{sym} {tf}")

    def test_weekday_count_on_btcusd_is_caught(self):
        src = self.src["BTCUSD", "D1"]
        self.assertFalse(same(T.build(src, "D2", True), T.build(src, "D2", False)))

    def test_mt5_built_timeframes_are_unchanged(self):
        m1 = self.src["EURUSD", "M1"]
        for tf in pricedata.BUILT_RULES:
            with self.subTest(tf=tf):
                old = pricedata.aggregate_m1(m1, tf)
                self.assertTrue(same(T.build(m1, tf), old[COLS]), tf)

    def test_day_week_month_year_from_their_source_equal_the_fold_of_m1(self):
        for sym in ("EURUSD", "BTCUSD"):
            m1 = pricedata.load_frame(sym, "M1", clock="server")
            until = pricedata.complete_until(sym, m1.index[-1])
            cover = pricedata.clean_from(sym)
            self.assertEqual(cover, pd.Timestamp("2022-01-01"))
            for tf in ("D2", "D5", "W2", "MN3", "Y1"):
                with self.subTest(sym=sym, tf=tf):
                    a = T.complete(T.build(self.src[sym, T.source(tf)], tf, self.wk[sym], cover), tf, until, self.wk[sym])
                    b = T.complete(T.build(m1, tf, self.wk[sym], cover), tf, until, self.wk[sym])
                    common = a.index.intersection(b.index)
                    self.assertGreater(len(common), 0)
                    self.assertTrue(a.index.equals(b.index), f"{sym} {tf}: the two folds hold different bins")
                    np.testing.assert_array_equal(a.loc[common, COLS[:4]].to_numpy(), b.loc[common, COLS[:4]].to_numpy())

    # ------------------------------------------------------------------ cut tests
    def test_a_later_start_never_moves_a_boundary(self):
        for sym in ("EURUSD", "BTCUSD"):
            for tf in ("M7", "H5", "D2", "D3", "W2", "MN3", "Y2"):
                src = self.src[sym, T.source(tf)]
                full = T.build(src, tf, self.wk[sym])
                for frac in (0.31, 0.57, 0.83):
                    s = src.index[int(len(src) * frac)] + pd.Timedelta(seconds=1)     # usually mid-bin
                    cut = src[src.index >= s]
                    with self.subTest(sym=sym, tf=tf, start=str(s)):
                        got = T.build(cut, tf, self.wk[sym], covered_from=s)
                        self.assertTrue((got.index >= s).all(), "a truncated first bin was kept")
                        want = full[full.index >= s]
                        self.assertTrue(same(got, want), f"{sym} {tf} from {s}")

    def test_planted_truncated_first_bin_would_be_a_wrong_bar(self):
        src = self.src["EURUSD", "D1"]
        full = T.build(src, "MN3")
        s = pd.Timestamp("2024-02-15")
        kept = T.build(src[src.index >= s], "MN3")                    # the control: the cut not declared
        first = kept.index[0]
        self.assertLess(first, s)
        self.assertFalse(np.array_equal(kept.loc[first, COLS[:4]].to_numpy(), full.loc[first, COLS[:4]].to_numpy()))
        self.assertGreaterEqual(T.build(src[src.index >= s], "MN3", covered_from=s).index[0], s)

    def test_an_earlier_end_shows_complete_bins_only(self):
        for sym in ("EURUSD", "BTCUSD"):
            for tf in ("M7", "H5", "D2", "W2", "MN3", "Y1"):
                src = self.src[sym, T.source(tf)]
                full = T.build(src, tf, self.wk[sym])
                ends = T.ends(full.index, tf, self.wk[sym])
                for frac in (0.4, 0.7, 0.95):
                    t = src.index[int(len(src) * frac)]
                    until = t + pd.Timedelta(seconds=T.seconds(T.source(tf)) if T.source(tf) != "MN" else 0)
                    if T.source(tf) == "MN":
                        until = t + pd.DateOffset(months=1)
                    elif T.source(tf) == "W1":
                        until = t + pd.Timedelta(days=7)
                    cut = src[src.index <= t]
                    with self.subTest(sym=sym, tf=tf, end=str(t)):
                        got = T.complete(T.build(cut, tf, self.wk[sym]), tf, until, self.wk[sym])
                        want = full[ends <= until]
                        self.assertTrue(same(got, want), f"{sym} {tf} to {t}")
                        forming = T.build(cut, tf, self.wk[sym]).index[-1]
                        if T.end(forming, tf, self.wk[sym]) > until:
                            self.assertNotIn(forming, got.index)


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class FeedTimeframesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fd = feeds.PriceDataFeed()

    def test_frames_on_the_utc_axis_equal_the_fold(self):
        for sym, tf in (("EURUSD", "M7"), ("EURUSD", "H5"), ("EURUSD", "D2"), ("BTCUSD", "D2"), ("EURUSD", "W2"),
                        ("XAUUSD", "MN3"), ("EURUSD", "Y1"), ("US30", "MN6")):
            with self.subTest(sym=sym, tf=tf):
                fr = self.fd.frame(sym, tf)
                wk = self.fd.weekends(sym)
                src = pricedata.load_frame(sym, T.source(tf), clock="server")
                m1_last = pd.read_parquet(pricedata.parquet_path(sym, "M1"), columns=[]).index[-1]
                want = T.complete(T.build(src, tf, wk), tf, pricedata.complete_until(sym, m1_last), wk)
                t = pd.DatetimeIndex(sources.ftmo_server_to_utc(want.index)).asi8 // 10**9
                np.testing.assert_array_equal(fr.t, t)
                for a, k in ((fr.o, "Open"), (fr.h, "High"), (fr.l, "Low"), (fr.c, "Close")):
                    np.testing.assert_array_equal(a, want[k].to_numpy(np.float64))
                self.assertTrue((np.diff(fr.t) > 0).all())

    def test_replay_bins_put_each_minute_in_the_bar_that_holds_it(self):
        for sym in ("EURUSD", "BTCUSD"):
            for tf in ("M7", "H5", "D2", "W2", "MN3", "Y1"):
                with self.subTest(sym=sym, tf=tf):
                    fr = self.fd.frame(sym, tf)
                    b = int(fr.t[-1])                       # 40 days of minutes before the last complete bar opens:
                    a = b - 40 * 86400                      # every one lies in a complete bar of the frame
                    out = self.fd.bins(sym, [tf], a, b, raw=True)
                    t = np.asarray(out["t"], dtype=np.int64)
                    bins = np.asarray(out["bins"][tf], dtype=np.int64)
                    self.assertGreater(len(t), 20_000)
                    i = np.searchsorted(fr.t, t, side="right") - 1          # the frame's bar at or before each minute
                    self.assertTrue((i >= 0).all())
                    np.testing.assert_array_equal(bins, fr.t[i])
                    self.assertTrue((bins <= t).all())

    def test_bin_heads_hold_the_part_before_the_window(self):
        fr1 = self.fd.frame("EURUSD", "M1")
        # a window starting mid-quarter on any data end: 45 days into the quarter holding the M1 bar 50 days of bars
        # back (that bar alone fell 11 hours into a quarter with priceData ending 2026-12-11: 667 minutes of head)
        back = pd.Timestamp(int(fr1.t[-60 * 24 * 50]), unit="s")
        q0 = pd.Timestamp(year=back.year, month=(back.month - 1) // 3 * 3 + 1, day=1)
        a = int(fr1.t[np.searchsorted(fr1.t, int((q0 + pd.Timedelta(days=45)).value // 10**9))])
        out = self.fd.bins("EURUSD", ["M7", "D1", "MN3", "Y1"], a, a + 10 * 86400)
        first = out["t"][0]
        for tf in ("MN3", "Y1"):
            with self.subTest(tf=tf):
                h = out["heads"][tf]
                self.assertEqual(h["t"], out["bins"][tf][0])
                self.assertLess(h["t"], first)
                i, j = np.searchsorted(fr1.t, h["t"]), np.searchsorted(fr1.t, first)
                self.assertGreater(j - i, 20_000)                              # weeks of M1 before the window
                self.assertEqual((h["o"], h["h"], h["l"], h["v"]),
                                 (float(fr1.o[i]), float(fr1.h[i:j].max()), float(fr1.l[i:j].min()), float(fr1.v[i:j].sum())))
        for tf in ("M7", "D1"):                                                 # bins that start inside the window
            if out["bins"][tf][0] >= first:
                self.assertNotIn(tf, out["heads"])
        raw = self.fd.bins("EURUSD", ["MN3"], a, a + 86400, raw=True)
        self.assertEqual(feeds.pack_binary(raw)[:4] != b"", True)
        self.assertIn("heads", json.loads(feeds.pack_binary(raw)[4:4 + int.from_bytes(feeds.pack_binary(raw)[:4], "little")]))

    def test_planted_weekday_bins_for_btcusd_are_caught(self):
        fr = self.fd.frame("BTCUSD", "D2")
        b = int(fr.t[-1])
        t = np.asarray(self.fd.bins("BTCUSD", ["M1"], b - 30 * 86400, b, raw=True)["t"], dtype=np.int64)
        server = sources.utc_to_ftmo_server(pd.DatetimeIndex(pd.to_datetime(t, unit="s")))
        holder = fr.t[np.searchsorted(fr.t, t, side="right") - 1]          # the bar each minute lies in
        good = self.fd._bin_open(server, "D2", True, True)
        bad = self.fd._bin_open(server, "D2", True, False)                 # the control: Monday-Friday counting
        np.testing.assert_array_equal(good, holder)
        self.assertGreater(int((bad != holder).sum()), 5000)


    def test_unknown_and_out_of_range_names_are_refused(self):
        for bad in ("S5", "H30", "D400", "xyz"):
            with self.subTest(tf=bad), self.assertRaises(feeds.FeedError):
                self.fd.bars("EURUSD", bad, limit=5)
        self.assertEqual(self.fd.bars("EURUSD", "m60", limit=3)["tf"], "H1")
        self.assertEqual(self.fd.bars("EURUSD", "MN1", limit=3)["tf"], "MN")
        self.assertFalse(self.fd.bars("EURUSD", "MN", limit=3)["built"])
        b = self.fd.bars("EURUSD", "D2", limit=3)
        self.assertEqual((b["built"], b["source"]), (True, "D1"))

    def test_menu_lists_the_new_timeframes(self):
        info = self.fd.symbol_info("EURUSD")
        for tf in ("MN3", "MN6", "Y1", "Y2", "Y3"):
            self.assertIn(tf, info["timeframes"])
        self.assertEqual(info["units"], ["M", "H", "D", "W", "MN", "Y"])
        self.assertEqual([g[0] for g in feeds.GROUPS][-2:], ["Months", "Years"])


@unittest.skipUnless(HAVE_DATA and _have_node(), "needs priceData's clean data and node")
class BarEndParityTest(unittest.TestCase):
    """The page's countdown (core.js barEnd) closes each bar where the server-side fold does (timeframes.end),
    on real bar opens across both DST changes. D<n> (n > 1) counts trading days: the page shows no countdown."""

    def test_core_js_bar_end_equals_python(self):
        fd = feeds.PriceDataFeed()
        cases = {}
        for tf in ("M7", "M45", "H5", "H1", "H4", "D1", "W1", "W2", "MN", "MN3", "Y1", "Y2"):
            fr = fd.frame("EURUSD", tf)
            t = fr.t[-3000:] if len(fr.t) > 3000 else fr.t
            server = sources.utc_to_ftmo_server(pd.DatetimeIndex(pd.to_datetime(t, unit="s")))
            ends = [T.end(x, tf) for x in server]
            cases[tf] = {"t": [int(x) for x in t],
                         "end": [int(pd.Timestamp(e).value // 10**9) for e in sources.ftmo_server_to_utc(pd.DatetimeIndex(ends))]}
        js = ("const C=require(process.argv[1]); const cs=JSON.parse(require('fs').readFileSync(0,'utf8')); const bad={};"
              "for (const tf in cs) { const c=cs[tf]; let n=0; c.t.forEach((t,i)=>{ if (C.barEnd(t,tf)!==c.end[i]) n++; }); bad[tf]=[n,c.t.length]; }"
              "console.log(JSON.stringify(bad))")
        r = subprocess.run([NODE, "-e", js, str(ROOT / "assets" / "workstation" / "core.js")], input=json.dumps(cases),
                           capture_output=True, text=True, timeout=120)
        bad = json.loads(r.stdout)
        for tf, (n, total) in bad.items():
            with self.subTest(tf=tf):
                self.assertEqual(n, 0, f"{tf}: {n} of {total} bars end elsewhere")
                self.assertGreater(total, 0)


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean EURUSD")
class LiveTimeframesTest(unittest.TestCase):
    """The live splice of test_live_feed (real EURUSD, cut at a Friday close, the rest live) on custom TFs."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_tf_live_"))
        cls.full, cls.t0, cls.end = make_root(cls.tmp)
        cls.sync = FakeSync()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.plain = feeds.PriceDataFeed(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_live_custom_frames_equal_the_uncut_fold(self):
        data_end = self.end + pd.Timedelta(minutes=1)
        for tf in ("M7", "M90", "H5", "D2"):
            with self.subTest(tf=tf):
                fr, base = self.feed.frame("EURUSD", tf), self.plain.frame("EURUSD", tf)
                self.assertGreater(len(fr.t), len(base.t), "the live part is there")
                src = self.full[T.source(tf)]
                if T.source(tf) == "D1":                                   # the uncut D1 up to the data end
                    src = src[[pricedata.bin_end(t, "D1") <= data_end for t in src.index]]
                want = T.build(src, tf)
                want = want[T.ends(want.index, tf) <= data_end]
                want.index = pd.DatetimeIndex(sources.ftmo_server_to_utc(want.index))
                got = pd.DataFrame({"Open": fr.o, "High": fr.h, "Low": fr.l, "Close": fr.c},
                                   index=pd.to_datetime(fr.t, unit="s"))
                live = got[got.index > pd.Timestamp(base.t[-1], unit="s")]
                self.assertGreater(len(live), 0)
                np.testing.assert_array_equal(live.to_numpy(), want.loc[live.index, COLS[:4]].to_numpy())

    def test_forming_custom_bar_folds_its_bin(self):
        m1 = self.full["M1"]
        last = m1.index[-1]
        nxt = last + pd.Timedelta(minutes=1)
        o = float(m1["Close"].iat[-1])
        self.sync.f = {"time": int(nxt.value // 10**9), "open": o, "high": o + 3e-5, "low": o - 2e-5, "close": o + 1e-5,
                       "volume": 4}
        try:
            for tf in ("M7", "H5", "D2"):
                with self.subTest(tf=tf):
                    f = self.feed.forming("EURUSD", tf)
                    b0 = T.labels(pd.DatetimeIndex([nxt]), tf)[0]
                    part = m1[(m1.index >= b0) & (m1.index < nxt)]
                    self.assertEqual(f["t"], int(sources.ftmo_server_to_utc(pd.DatetimeIndex([b0]))[0].value // 10**9))
                    self.assertEqual((f["o"], f["h"], f["l"], f["c"]),
                                     (float(part["Open"].iat[0]) if len(part) else o, max([o + 3e-5] + list(part["High"])),
                                      min([o - 2e-5] + list(part["Low"])), o + 1e-5))
        finally:
            self.sync.f = None


if __name__ == "__main__":
    unittest.main()
