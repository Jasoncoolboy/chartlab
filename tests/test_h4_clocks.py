"""The H4 broker-day switch (owner 2026-12-13: "clocks i dont mind using only myt, just the h4 needs to have switch to
display the other variants").

``H4@UTC`` / ``H4@EU`` / ``H4@CME`` are H4 cut on another broker's or provider's day (Dukascopy / Binance / Exness; XM;
CME), folded from priceData's clean M1 by priceData's ``price_data/clocks.py``; plain ``H4`` stays FTMO's own. The time
axis does not change. Each check carries a planted control that must FAIL, so it is shown to have power:

* names: ``timeframes.canonical`` and core.js ``tfCanonical`` agree on variants and refusals (H1@UTC, D1@UTC, H4@XYZ);
* the feed's frame equals priceData ``load(..., clock=...)`` bar for bar (control: another clock's bars differ); its
  times differ only on BTCUSD's bar in the hour FTMO's server clock repeats, which the feed places an hour later;
* every bar opens on its own clock's grid on the UTC axis, that bar included (control: FTMO's H4 is on none);
* replay bins put every minute in the bar that holds it; ``bar_end`` closes each bar where its clock does (4 h, 3 or 5
  h across its DST switch) and core.js ``barEnd`` closes it at the same instant (control: FTMO's rule disagrees);
* cut test: the clean data cut at a Friday close with the rest live: the feed without the live layer shows complete
  bins only, each equal to the uncut fold; with it, the live bars equal the uncut fold; the forming bar folds its bin;
* the page: on H4 a selector beside the H4 button switches the day; the chart then holds the variant's bars.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, REAL, FakeSync, make_root, pd  # noqa: E402

if pd is not None:
    import numpy as np
    from chartlab import feeds, pricedata, server, sources, timeframes as T  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
CORE = ROOT / "assets" / "workstation" / "core.js"
VARIANTS = {"H4@UTC": ("utc", "UTC", 0), "H4@EU": ("eu", "Europe/Athens", 0), "H4@CME": ("cme", "America/Chicago", 17)}
NAMES = ["H4@UTC", "h4@utc", "M240@eu", "H4@CME", "H4@cme", "H4@FTMO", "H4@", "H4", "H1@UTC", "D1@UTC", "H4@XYZ",
         "H4@@UTC", "@UTC", "H5@UTC", "MN@UTC", "H4@ UTC"]
# FTMO's server clock repeats 08:00-08:59 on the US autumn Sunday: BTCUSD's EU / CME bar that opens at 06:00Z then.
REPEATED = {"2022-11-06 06:00", "2023-11-05 06:00", "2024-11-03 06:00", "2025-11-02 06:00", "2026-11-01 06:00"}


def _canon(tf):
    try:
        return T.canonical(tf)
    except T.TimeframeError:
        return None


def _on_grid(t_sec, tz, h0):
    w = pd.to_datetime(np.asarray(t_sec, dtype=np.int64), unit="s").tz_localize("UTC").tz_convert(tz)
    return ((w.hour - h0) % 4 == 0) & (w.minute == 0)


def _node(js, payload):
    r = subprocess.run([NODE, "-e", js, str(CORE)], input=json.dumps(payload), capture_output=True, text=True,
                       timeout=180)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout)


@unittest.skipUnless(pd is not None, "needs pandas")
class NamesTest(unittest.TestCase):
    def test_variant_names(self):
        self.assertEqual(_canon("h4@utc"), "H4@UTC")
        self.assertEqual(_canon("M240@eu"), "H4@EU")
        self.assertEqual(_canon("H4@FTMO"), "H4")
        self.assertEqual(_canon("H4@"), "H4")
        for bad in ("H1@UTC", "D1@UTC", "H4@XYZ", "H4@@UTC", "@UTC", "MN@UTC"):
            self.assertIsNone(_canon(bad), bad)
        self.assertEqual(T.split("H4@CME"), ("H", 4))
        self.assertEqual(T.source("H4@UTC"), "M1")
        self.assertEqual(T.seconds("H4@EU"), 4 * 3600)

    @unittest.skipUnless(NODE, "needs node")
    def test_python_and_core_js_read_the_names_the_same(self):
        js = ("const C=require(process.argv[1]); const xs=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "console.log(JSON.stringify(xs.map(x=>C.tfCanonical(x))))")
        self.assertEqual(_node(js, NAMES), [_canon(x) for x in NAMES])


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class FeedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import warnings
        warnings.simplefilter("ignore")
        sys.path.insert(0, str(REAL))
        from price_data import PriceData, clocks
        cls.clocks = clocks
        cls.pdx = PriceData(REAL)
        cls.fd = feeds.PriceDataFeed()

    def _ref(self, sym, clock):
        ref = self.pdx.load(sym, "H4", clock=clock)
        return ref, (self.clocks.server_to_utc(ref.index).asi8 // 10**9)

    def test_frames_equal_pricedata_clock_load(self):
        for sym in ("EURUSD", "XAUUSD", "BTCUSD"):
            for v, (ck, _, _) in VARIANTS.items():
                with self.subTest(sym=sym, tf=v):
                    fr = self.fd.frame(sym, v)
                    ref, rt = self._ref(sym, ck)
                    self.assertEqual(len(fr.t), len(ref))
                    self.assertGreater(len(ref), 5000)
                    for a, col in ((fr.o, "Open"), (fr.h, "High"), (fr.l, "Low"), (fr.c, "Close")):
                        np.testing.assert_array_equal(np.asarray(a), ref[col].to_numpy())
                    moved = np.flatnonzero(np.asarray(fr.t) != rt)
                    want = {str(pd.Timestamp(x, unit="s"))[:16] for x in np.asarray(fr.t)[moved]}
                    if sym == "BTCUSD" and ck != "utc":
                        self.assertEqual(want, REPEATED)             # placed an hour after the server clock's reading
                        np.testing.assert_array_equal(np.asarray(fr.t)[moved] - rt[moved], 3600)
                    else:
                        self.assertEqual(len(moved), 0)

    def test_planted_other_clock_differs(self):
        fr = self.fd.frame("EURUSD", "H4@UTC")
        _, rt = self._ref("EURUSD", "eu")
        self.assertFalse(len(fr.t) == len(rt) and np.array_equal(np.asarray(fr.t), rt))

    def test_bars_open_on_their_own_grid(self):
        for sym in ("EURUSD", "BTCUSD", "GER40"):
            for v, (_, tz, h0) in VARIANTS.items():
                with self.subTest(sym=sym, tf=v):
                    self.assertTrue(_on_grid(self.fd.frame(sym, v).t, tz, h0).all())
        # control: FTMO's H4 is on neither the UTC nor the CME grid; on XM's EU day it is, except in the weeks the US and
        # EU DST dates disagree (March, late October), where the two days differ by an hour
        ftmo = np.asarray(self.fd.frame("EURUSD", "H4").t)
        for v in ("H4@UTC", "H4@CME"):
            self.assertEqual(int(_on_grid(ftmo, *VARIANTS[v][1:]).sum()), 0, v)
        off = pd.to_datetime(ftmo[~_on_grid(ftmo, *VARIANTS["H4@EU"][1:])], unit="s")
        self.assertGreater(len(off), 50)
        self.assertTrue(set(off.month) <= {3, 10, 11}, sorted(set(off.month)))

    def test_plain_h4_is_ftmo_and_unchanged(self):
        self.assertEqual(self.fd._check("EURUSD", "H4@FTMO")[1], "H4")
        native = pricedata.load_frame("EURUSD", "H4", clock="utc")
        fr = self.fd.frame("EURUSD", "H4")
        np.testing.assert_array_equal(np.asarray(fr.t), native.index.asi8 // 10**9)
        np.testing.assert_array_equal(np.asarray(fr.c), native["Close"].to_numpy())

    def test_replay_bins_put_each_minute_in_the_bar_that_holds_it(self):
        windows = {"EURUSD": None, "BTCUSD": ("2025-10-20", "2025-11-15")}       # BTCUSD: across the repeated hour
        for sym, win in windows.items():
            for v in VARIANTS:
                with self.subTest(sym=sym, tf=v):
                    fr = self.fd.frame(sym, v)
                    if win is None:
                        b = int(fr.t[-1])
                        a = b - 30 * 86400
                    else:
                        a, b = (int(pd.Timestamp(x).value // 10**9) for x in win)
                    out = self.fd.bins(sym, [v], a, b, raw=True)
                    t = np.asarray(out["t"], dtype=np.int64)
                    bins = np.asarray(out["bins"][v], dtype=np.int64)
                    self.assertGreater(len(t), 15_000)
                    i = np.searchsorted(fr.t, t, side="right") - 1
                    self.assertTrue((i >= 0).all())
                    np.testing.assert_array_equal(bins, np.asarray(fr.t)[i])
                    one = self.fd.bin_open(sym, v, t[::997])
                    np.testing.assert_array_equal(one, bins[::997])

    def test_bar_end_is_four_hours_on_its_clock(self):
        for sym in ("EURUSD", "BTCUSD"):
            for v, (_, tz, h0) in VARIANTS.items():
                with self.subTest(sym=sym, tf=v):
                    t = np.asarray(self.fd.frame(sym, v).t, dtype=np.int64)
                    e = self.fd.bar_end(sym, v, t)
                    self.assertTrue(_on_grid(e, tz, h0).all())                 # it closes where the next bin opens
                    self.assertTrue((t[1:] >= e[:-1]).all())                   # no bar opens inside another
                    span = set((np.unique(e - t) // 3600).tolist())
                    if tz == "UTC":
                        self.assertEqual(span, {4})
                    elif sym == "BTCUSD":                     # its clock's DST switches fall on its weekend bars
                        self.assertEqual(span, {3, 4, 5})
                    else:
                        self.assertIn(4, span)
                        self.assertLessEqual(span, {3, 4, 5})

    @unittest.skipUnless(NODE, "needs node")
    def test_core_js_bar_end_equals_python(self):
        cases = {}
        for sym in ("EURUSD", "BTCUSD"):
            for v in VARIANTS:
                t = np.asarray(self.fd.frame(sym, v).t, dtype=np.int64)
                cases[f"{sym} {v}"] = {"tf": v, "other": "H4@EU" if v == "H4@UTC" else "H4@UTC", "t": [int(x) for x in t],
                                       "end": [int(x) for x in self.fd.bar_end(sym, v, t)]}
        js = ("const C=require(process.argv[1]); const cs=JSON.parse(require('fs').readFileSync(0,'utf8')); const r={};"
              "for (const k in cs) { const c=cs[k]; let bad=0, other=0; c.t.forEach((t,i)=>{"
              " if (C.barEnd(t,c.tf)!==c.end[i]) bad++; if (C.barEnd(t,c.other)!==c.end[i]) other++; });"
              " r[k]=[bad, other, c.t.length]; } console.log(JSON.stringify(r))")
        for k, (bad, other, n) in _node(js, cases).items():
            with self.subTest(case=k):
                self.assertEqual(bad, 0, f"{k}: {bad} of {n} bars end elsewhere in core.js")
                # control: another clock's rule (bins floored to its own grid) closes most bars elsewhere
                self.assertGreater(other, n // 2, f"{k}: control: another clock's rule should disagree")


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean EURUSD")
class CutAndLiveTest(unittest.TestCase):
    """Real EURUSD of the last 40 days, clean up to a Friday close (T0), the rest in priceData's live layer."""

    @classmethod
    def setUpClass(cls):
        import warnings
        warnings.simplefilter("ignore")
        sys.path.insert(0, str(REAL))
        from price_data import clocks
        cls.clocks = clocks
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_h4clk_"))
        cls.full, cls.t0, cls.end = make_root(cls.tmp)
        cls.sync = FakeSync()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.plain = feeds.PriceDataFeed(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _uncut(self, ck, data_end):
        m1 = self.full["M1"]
        want = self.clocks.aggregate(m1, "H4", ck)
        want = want[self.clocks.bin_ends(want.index, "H4", ck) <= data_end]
        want = want[want.index >= self.clocks.bin_starts(m1.index[:1], "H4", ck)[0] + pd.Timedelta(hours=4)]
        want.index = self.clocks.server_to_utc(want.index)
        return want

    def test_cut_shows_complete_bins_equal_to_the_uncut_fold(self):
        t0_end = sources.ftmo_server_to_utc(pd.DatetimeIndex([self.t0 + pd.Timedelta(minutes=1)]))[0]
        for v, (ck, _, _) in VARIANTS.items():
            with self.subTest(tf=v):
                fr = self.plain.frame("EURUSD", v)
                self.assertGreater(len(fr.t), 100)
                ends = self.plain.bar_end("EURUSD", v, np.asarray(fr.t))
                self.assertLessEqual(int(ends.max()), int(t0_end.value // 10**9))    # nothing still forming at T0
                want = self._uncut(ck, self.end + pd.Timedelta(minutes=1))
                got = pd.DataFrame({"Open": fr.o, "High": fr.h, "Low": fr.l, "Close": fr.c},
                                   index=pd.to_datetime(np.asarray(fr.t), unit="s"))
                common = got.index.intersection(want.index)
                self.assertGreater(len(common), len(got) - 2)                       # at most the first, truncated bin
                np.testing.assert_array_equal(got.loc[common].to_numpy(),
                                              want.loc[common, ["Open", "High", "Low", "Close"]].to_numpy())
        # control: a bin cut at T0 (the one T0 falls in, folded from the minutes up to T0 only) is a wrong bar
        m1 = self.full["M1"]
        lab = self.clocks.bin_starts(pd.DatetimeIndex([self.t0]), "H4", "utc")[0]
        part = m1[(m1.index >= lab) & (m1.index <= self.t0)]
        whole = m1[(m1.index >= lab) & (m1.index < self.clocks.bin_ends(pd.DatetimeIndex([lab]), "H4", "utc")[0])]
        if len(whole) > len(part):
            self.assertNotEqual((part.High.max(), part.Low.min(), part.Close.iat[-1]),
                                (whole.High.max(), whole.Low.min(), whole.Close.iat[-1]))

    def test_live_bars_equal_the_uncut_fold(self):
        want_all = None
        for v, (ck, _, _) in VARIANTS.items():
            with self.subTest(tf=v):
                fr, base = self.feed.frame("EURUSD", v), self.plain.frame("EURUSD", v)
                self.assertGreater(len(fr.t), len(base.t), "the live part is there")
                want_all = self._uncut(ck, self.end + pd.Timedelta(minutes=1))
                got = pd.DataFrame({"Open": fr.o, "High": fr.h, "Low": fr.l, "Close": fr.c},
                                   index=pd.to_datetime(np.asarray(fr.t), unit="s"))
                live = got[got.index > pd.Timestamp(int(base.t[-1]), unit="s")]
                self.assertGreater(len(live), 5)
                np.testing.assert_array_equal(live.to_numpy(),
                                              want_all.loc[live.index, ["Open", "High", "Low", "Close"]].to_numpy())

    def test_forming_bar_folds_its_bin(self):
        m1 = self.full["M1"]
        last = m1.index[-1]
        nxt = last + pd.Timedelta(minutes=1)
        o = float(m1["Close"].iat[-1])
        self.sync.f = {"time": int(nxt.value // 10**9), "open": o, "high": o + 3e-5, "low": o - 2e-5, "close": o + 1e-5,
                       "volume": 4}
        try:
            for v, (ck, _, _) in VARIANTS.items():
                with self.subTest(tf=v):
                    f = self.feed.forming("EURUSD", v)
                    b0 = self.clocks.bin_starts(pd.DatetimeIndex([nxt]), "H4", ck)[0]
                    part = m1[(m1.index >= b0) & (m1.index < nxt)]
                    self.assertEqual(f["t"], int(self.clocks.server_to_utc(pd.DatetimeIndex([b0]))[0].value // 10**9))
                    self.assertEqual((f["o"], f["h"], f["l"], f["c"]),
                                     (float(part["Open"].iat[0]) if len(part) else o, max([o + 3e-5] + list(part["High"])),
                                      min([o - 2e-5] + list(part["Low"])), o + 1e-5))
        finally:
            self.sync.f = None


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's data and Edge / Chrome")
class PageTest(unittest.TestCase):
    """A real server on a scratch workspace (port 0) and headless Edge: nothing touches the owner's workspace."""

    @classmethod
    def setUpClass(cls):
        from cdp import Browser
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_h4page_"))
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1400, height=820, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _cell(self):
        return self.b.eval("WS.debug().cells[0]")

    def _switch(self, tf):
        self.b.eval(f"(function(){{var s=document.getElementById('h4Day'); s.value='{tf}';"
                    "s.dispatchEvent(new Event('change'));})()")
        self.b.wait(f"WS.debug().cells[0].tf === '{tf}' && WS.debug().cells[0].bars > 0 && !WS.debug().cells[0].busy",
                    timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def test_the_h4_day_selector_switches_the_bars(self):
        self.b.errors.clear()
        self.b.goto(self.url + "?win=h4day&symbol=EURUSD&tf=H4")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("WS.idle()", timeout=60)
        opts = self.b.eval("Array.prototype.map.call(document.querySelectorAll('#h4Day option'), o => o.value)")
        self.assertEqual(opts, ["H4", "H4@UTC", "H4@EU", "H4@CME"])
        self.assertEqual(self.b.eval("document.getElementById('h4Day').value"), "H4")
        ftmo_last = self._cell()["last"]
        fd = feeds.PriceDataFeed()
        for v, (_, tz, h0) in VARIANTS.items():
            with self.subTest(tf=v):
                self._switch(v)
                c = self._cell()
                fr = fd.frame("EURUSD", v)
                self.assertEqual(c["last"], int(fr.t[-1]))
                self.assertEqual(c["lastBar"]["c"], float(fr.c[-1]))
                self.assertTrue(bool(_on_grid([c["last"]], tz, h0)[0]))
                on = self.b.eval("Array.prototype.map.call(document.querySelectorAll('#tfQuick button.tb.on'), b => b.textContent)")
                self.assertEqual(on, [v])
                self.assertEqual(self.b.eval("document.getElementById('h4Day').value"), v)
        self._switch("H4")
        self.assertEqual(self._cell()["last"], ftmo_last)
        self.b.eval("(function(){var b=document.querySelector('#tfQuick button[data-tf=\"H1\"]'); b.click();})()")
        self.b.wait("WS.debug().cells[0].tf === 'H1' && !WS.debug().cells[0].busy", timeout=90)
        self.assertFalse(self.b.eval("!!document.getElementById('h4Day')"))      # only on H4
        self.assertEqual(self.b.errors, [], "page errors")


if __name__ == "__main__":
    unittest.main()
