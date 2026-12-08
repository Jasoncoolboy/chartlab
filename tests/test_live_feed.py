"""Live mode (``python run.py serve --live``): the feed's live splice, the forming bar, touch alerts and feed health.

What it proves:

* on REAL priceData bars (EURUSD, the last ~40 days, cut at a Friday close >= 4 days before the end, the rest to the live
  layer as priceData's LiveSync writes it): the feed's frames with the live bars equal priceData's own NATIVE bars on
  M1, M5, M15, M30, H1, H4, D1, W1 and MN, bar for bar (the live higher timeframes are built from M1 - MT5's grid,
  the weekend and the week / month boundaries inside the window), complete bars only, and a built H2 equals the same
  H2 built from the uncut data;
* the forming bar of every timeframe = the M1 of its bin folded with the terminal's forming minute (brute force);
* touch alerts fire on the first check at which the bar still forming meets the condition, once per bar, never
  again when that bar completes, and miss nothing when checks are sparse; a planted look-ahead (a feed that shows
  the forming bar's FINAL high / low) fires earlier and is caught - the power of the timing test;
* ``trigger="close"`` alerts wait for the complete bar; the feed-health messages (down after the grace, back once);
* ``/api/live``: off without a live layer; with one, the bars after ``after``, the forming bar and the tick;
* the PAGE (headless Edge): a chart follows the live layer - the forming bar is drawn and updated in place, bars
  that complete are appended, and the chart's bars always equal the feed's bars + its forming bar; the LIVE badge
  shows the layer's state.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace

try:
    import numpy as np
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import websockets  # noqa: F401
    from cdp import Browser, edge_path
    HAVE_BROWSER = edge_path() is not None
except ImportError:  # pragma: no cover
    HAVE_BROWSER = False
REAL = Path(r"C:\personalCode\tradingProjects\priceData")
HAVE_DATA = pd is not None and (REAL / "data" / "clean" / "EURUSD" / "EURUSD_M1.parquet").exists()
TFS = ("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN")


def _load_package():
    existing = sys.modules.get("chartlab")
    if existing is not None and Path(existing.__file__).resolve().parent == ROOT:
        return existing
    spec = importlib.util.spec_from_file_location("chartlab", ROOT / "__init__.py",
                                                  submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["chartlab"] = module
    spec.loader.exec_module(module)
    return module


if pd is not None:
    _load_package()
    from chartlab import alerts, feeds, pricedata, server, sources  # noqa: E402


def _end(t, tf):
    return pricedata.bin_end(t, tf)


class FakeSync:
    """What the feed reads from priceData's LiveSync: status, terminal info, the forming minute, the tick."""

    def __init__(self):
        self.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None}
        self.term = SimpleNamespace(info={"login": 1, "server": "FTMO-Demo"})
        self.f = self.tk = None

    def forming_bar(self, symbol):
        return dict(self.f) if self.f else None

    def tick(self, symbol):
        return dict(self.tk) if self.tk else None


def make_root(tmp: Path, days: int = 40, cut_hours: int | None = None):
    """A priceData root: the real package, the last `days` of real EURUSD, clean up to T0, the rest in data/live.

    T0 is `cut_hours` before the data end, or by default the LAST BAR OF A FRIDAY: the latest one that leaves at least
    4 days of bars after the weekend, so the live part starts after a weekend and holds a week boundary on any day
    priceData ends. (The default was "108 h before the end": a Friday close only when priceData ends on a Thursday;
    the 2026-12-08 refresh moved the end to a Tuesday and two splice tests failed on the data's weekday.)"""
    shutil.copytree(REAL / "price_data", tmp / "price_data", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp / "data" / "clean").mkdir(parents=True)
    for f in ("manifest.json", "verification.json"):
        shutil.copy(REAL / "data" / "clean" / f, tmp / "data" / "clean" / f)
    full = {tf: pd.read_parquet(REAL / "data" / "clean" / "EURUSD" / f"EURUSD_{tf}.parquet") for tf in TFS}
    end = full["M1"].index[-1]
    full["M1"] = full["M1"][full["M1"].index >= end - pd.Timedelta(days=days)]
    idx = full["M1"].index
    if cut_hours is not None:
        t0 = idx[idx <= end - pd.Timedelta(hours=cut_hours)][-1]
    else:
        t0 = None
        for fri in sorted(idx[idx.dayofweek == 4].normalize().unique(), reverse=True):
            last = idx[idx < fri + pd.Timedelta(days=1)][-1]                # that Friday's last bar
            after = idx[idx > last]
            if len(after) and end - after[0] >= pd.Timedelta(days=4):
                t0 = last
                break
        assert t0 is not None, f"no Friday with 4 days of bars after its weekend in the last {days} days"
    d = tmp / "data" / "clean" / "EURUSD"
    d.mkdir()
    for tf, df in full.items():
        if tf == "M1":
            clean = df[df.index <= t0]
        else:
            df = df[df.index >= full["M1"].index[0] - pd.Timedelta(days=62)]
            clean = df[[_end(t, tf) <= t0 + pd.Timedelta(minutes=1) for t in df.index]]
            full[tf] = df
        clean.to_parquet(d / f"EURUSD_{tf}.parquet")
    live = full["M1"][full["M1"].index > t0]
    (tmp / "data" / "live" / "EURUSD").mkdir(parents=True)
    live.to_parquet(tmp / "data" / "live" / "EURUSD" / "EURUSD_M1.parquet")
    return full, t0, end


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean EURUSD")
class LiveSpliceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_live_"))
        cls.full, cls.t0, cls.end = make_root(cls.tmp)
        cls.sync = FakeSync()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.plain = feeds.PriceDataFeed(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_window_holds_a_weekend_and_a_week_boundary(self):
        live = self.full["M1"][self.full["M1"].index > self.t0]
        self.assertTrue((live.index.dayofweek == 0).any() and live.index[0] - self.t0 > pd.Timedelta(days=1))

    def test_live_frames_equal_the_native_bars(self):
        data_end = self.end + pd.Timedelta(minutes=1)
        for tf in TFS:
            with self.subTest(tf=tf):
                fr, base = self.feed.frame("EURUSD", tf), self.plain.frame("EURUSD", tf)
                nat = self.full[tf]
                nat = nat[[_end(t, tf) <= data_end for t in nat.index]]          # complete at the data end
                want = nat.copy()
                want.index = pd.DatetimeIndex(sources.ftmo_server_to_utc(want.index))
                want = want[want.index >= pd.Timestamp(base.t[0], unit="s")]
                got_t = pd.to_datetime(fr.t, unit="s")
                self.assertEqual(list(got_t), list(want.index), tf)
                for a, k in ((fr.o, "Open"), (fr.h, "High"), (fr.l, "Low"), (fr.c, "Close"), (fr.v, "Volume")):
                    np.testing.assert_array_equal(a, want[k].to_numpy(np.float64), err_msg=f"{tf} {k}")
                if tf not in ("W1", "MN"):
                    self.assertGreater(len(fr.t), len(base.t), tf)                 # the live part is there
                self.assertEqual(fr.live_from is not None, len(fr.t) > len(base.t))

    def test_built_h2_equals_h2_from_the_uncut_data(self):
        fr = self.feed.frame("EURUSD", "H2")
        m1 = self.full["M1"]
        want = pricedata.aggregate_m1(m1, "H2")
        want = want[[_end(t, "H2") <= self.end + pd.Timedelta(minutes=1) for t in want.index]]
        want.index = pd.DatetimeIndex(sources.ftmo_server_to_utc(want.index))
        got = pd.Series(fr.h, index=pd.to_datetime(fr.t, unit="s"))
        common = got.index.intersection(want.index)
        self.assertGreater(len(common[common > pd.Timestamp(sources.ftmo_server_to_utc(
            pd.DatetimeIndex([self.t0]))[0])]), 40)
        np.testing.assert_array_equal(got.loc[common].to_numpy(), want.loc[common, "High"].to_numpy())

    def test_forming_bar_folds_its_bin(self):
        m1 = self.full["M1"]
        last = m1.index[-1]                                      # the live layer ends here; the next minute forms
        nxt = last + pd.Timedelta(minutes=1)
        o = float(m1["Close"].iat[-1])
        self.sync.f = {"time": int(nxt.value // 10**9), "open": o, "high": o + 3e-5, "low": o - 2e-5,
                       "close": o + 1e-5, "volume": 4, "prev_time": int(last.value // 10**9),
                       "prev_close": float(m1["Close"].iat[-1])}
        try:
            for tf in ("M1", "M5", "M15", "H1", "H4", "D1", "H2"):
                with self.subTest(tf=tf):
                    f = self.feed.forming("EURUSD", tf)
                    rule = pricedata.M1_RULES.get(tf) or pricedata.BUILT_RULES.get(tf) or "1min"
                    if tf == "D1":
                        b0 = nxt.normalize()
                    else:
                        b0 = nxt.floor(rule)
                    part = m1[(m1.index >= b0) & (m1.index < nxt)]
                    want_o = float(part["Open"].iat[0]) if len(part) else o
                    want_h = max([o + 3e-5] + list(part["High"]))
                    want_l = min([o - 2e-5] + list(part["Low"]))
                    self.assertEqual(f["t"], int(sources.ftmo_server_to_utc(pd.DatetimeIndex([b0]))[0].value // 10**9))
                    self.assertEqual((f["o"], f["h"], f["l"], f["c"]), (want_o, want_h, want_l, o + 1e-5))
                    self.assertEqual(f["v"], 4 + float(part["Volume"].sum()))
            self.assertIn("prev_c", self.feed.forming("EURUSD", "M1"))
        finally:
            self.sync.f = None

    def test_live_bars_answer_and_notes(self):
        fr = self.feed.frame("EURUSD", "H1")
        out = self.feed.live_bars("EURUSD", "H1", after=int(fr.t[-4]))
        self.assertTrue(out["live"])
        self.assertEqual(out["t"], [int(x) for x in fr.t[-3:]])
        self.assertIsNone(out["forming"])
        notes = self.feed.notes("EURUSD", "H1", check=False)
        self.assertTrue(any("LIVE layer" in n["text"] for n in notes))
        self.assertFalse(self.plain.live_bars("EURUSD", "H1")["live"])

    def test_quotes(self):
        d1 = self.feed.frame("EURUSD", "D1")
        q = self.plain.quotes(["EURUSD"])["EURUSD"]                 # no live layer: the last two complete D1 closes
        pd1 = self.plain.frame("EURUSD", "D1")
        self.assertEqual((q["c"], q["p"], q["live"]), (float(pd1.c[-1]), float(pd1.c[-2]), False))
        last = self.full["M1"].index[-1]
        nxt = last + pd.Timedelta(minutes=1)
        self.sync.f = {"time": int(nxt.value // 10**9), "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.23456,
                       "volume": 1}
        try:
            q = self.feed.quotes(["EURUSD"])["EURUSD"]               # live: the forming close against the day before
            day = pd.Timestamp(sources.ftmo_server_to_utc(pd.DatetimeIndex([nxt.normalize()]))[0])
            i = int(np.searchsorted(d1.t, int(day.value // 10**9)))
            self.assertEqual((q["c"], q["p"], q["t"], q["live"]), (1.23456, float(d1.c[i - 1]), int(d1.t[i - 1]), True))
            self.assertLess(q["t"], int(day.value // 10**9))
        finally:
            self.sync.f = None

    def test_api_live(self):
        srv = server.make_server(0, feed=self.feed, workspace=self.tmp / "ws", alert_engine=False)
        import threading
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            port = srv.server_address[1]
            j = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/live?symbol=EURUSD&tf=M5").read())
            self.assertTrue(j["live"] and j["status"]["state"] == "live" and len(j["t"]) == 1)
            info = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/info").read())
            self.assertTrue(info["live"] and "live layer" in info["feed"])
        finally:
            srv.shutdown()
            srv.server_close()


PAGE_TAIL = """(function (n) { var c = WS.cells()[0], B = c.B, k = B.t.length, out = [];
  for (var j = Math.max(0, k - n); j < k; j++) out.push([B.t[j], B.o[j], B.h[j], B.l[j], B.c[j]]);
  return { bars: out, series: c.series.data().length, count: k, forming: c.liveForm || null }; })"""


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean EURUSD and Microsoft Edge")
class LivePageTest(unittest.TestCase):
    """The page in live mode on a temp priceData root whose live layer the test grows minute by minute."""

    @classmethod
    def setUpClass(cls):
        import threading
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_livepage_"))
        cls.full, cls.t0, cls.end = make_root(cls.tmp, days=12, cut_hours=30)
        live = cls.full["M1"][cls.full["M1"].index > cls.t0]
        cls.cut = len(live) - 240                                   # 4 hours held back, handed in by the test
        cls.live_all = live
        cls.write_live(cls.cut)
        cls.sync = FakeSync()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1300, height=800, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def write_live(cls, n):
        import os
        import time
        path = cls.tmp / "data" / "live" / "EURUSD" / "EURUSD_M1.parquet"
        tmp = path.with_suffix(".tmp")
        cls.live_all.iloc[:n].to_parquet(tmp)
        for _ in range(50):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.05)
        raise RuntimeError("live file busy")

    def set_forming(self, n, high_add=0.0):
        """The terminal's forming minute: the minute after live minute n-1 (BID, partial)."""
        last = self.live_all.index[n - 1]
        nxt = last + pd.Timedelta(minutes=1)
        o = float(self.live_all["Close"].iat[n - 1])
        self.sync.f = {"time": int(nxt.value // 10**9), "open": o, "high": round(o + 4e-5 + high_add, 5),
                       "low": round(o - 3e-5, 5), "close": round(o + 1e-5, 5), "volume": 7,
                       "prev_time": int(last.value // 10**9), "prev_close": o}

    def want(self, tf, n=80):
        fr = self.feed.frame("EURUSD", tf)
        rows = [[int(fr.t[i]), float(fr.o[i]), float(fr.h[i]), float(fr.l[i]), float(fr.c[i])]
                for i in range(max(0, len(fr.t) - n), len(fr.t))]
        f = self.feed.forming("EURUSD", tf)
        if f:
            rows = (rows + [[f["t"], f["o"], f["h"], f["l"], f["c"]]])[-n:]
        return rows

    def wait_equal(self, tf, n=80, timeout=20.0):
        import time
        t_end, got, want = time.time() + timeout, None, None
        while time.time() < t_end:
            self.b.pump(0.25)
            want = self.want(tf, n)
            got = self.b.eval(PAGE_TAIL + "(%d)" % n)
            if got["bars"] == want and got["series"] == got["count"]:
                return got
        self.assertEqual(got["bars"], want)
        self.assertEqual(got["series"], got["count"])

    def test_page_follows_the_live_layer(self):
        for tf in ("M5", "H1"):
            with self.subTest(tf=tf):
                self.sync.f = None
                self.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None}
                self.write_live(self.cut)
                self.b.errors.clear()
                self.b.goto(self.url + "?win=tlive" + tf + "&symbol=EURUSD&tf=" + tf)
                self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
                self.b.eval("WS.idle()", timeout=60)
                self.assertTrue(self.b.eval("WS.debug().live.on"))
                got = self.wait_equal(tf)                                  # nothing forming yet
                self.assertIsNone(got["forming"])
                self.b.wait("document.getElementById('stLive').textContent.indexOf('● LIVE') === 0", timeout=10)
                self.set_forming(self.cut)                                 # a minute forms: drawn
                got = self.wait_equal(tf)
                self.assertEqual(got["forming"], got["bars"][-1][0])
                self.set_forming(self.cut, high_add=2e-4)                  # it moves: updated in place
                n0 = got["count"]
                got = self.wait_equal(tf)
                self.assertEqual(got["count"], n0)
                for k in (self.cut + 7, self.cut + 61, self.cut + 240):    # minutes complete, across bins
                    self.write_live(k)
                    if k < len(self.live_all):
                        self.set_forming(k)
                    else:
                        self.sync.f = None
                    got = self.wait_equal(tf)
                self.assertGreater(got["count"], n0)
                self.sync.status = {"state": "down", "why": "terminal closed", "integrity": "ok", "server_now": None}
                self.b.wait("document.getElementById('stLive').textContent.indexOf('DOWN') > 0", timeout=10)
                errs = [e for e in self.b.errors if not ("status of 400" in e and "symbol=EURUSD" not in e)]
                self.assertEqual(errs, [], "page errors")            # (the root holds EURUSD only: the watchlist's
                                                                     # other symbols answer 400)


# ------------------------------------------------------------------------------------------------ touch alerts
class StepFeed:
    """Complete M1 bars up to minute n-1 and the bar of minute n forming from its ticks so far."""

    def __init__(self, ticks: np.ndarray, t0: int, leaky: bool = False):
        self.ticks, self.t0, self.leaky = ticks, t0, leaky           # ticks: minutes x substeps
        self.live = object()
        self.state = "live"
        m = ticks.shape[0]
        self.t = t0 + 60 * np.arange(m)
        self.o, self.h, self.l, self.c = ticks[:, 0], ticks.max(1), ticks.min(1), ticks[:, -1]
        self.n, self.j = 0, 0

    def frame(self, sym, tf):
        k = self.n
        return SimpleNamespace(t=self.t[:k], o=self.o[:k], h=self.h[:k], l=self.l[:k], c=self.c[:k],
                               v=np.ones(k))

    def forming(self, sym, tf):
        m, j = self.n, self.j
        if m >= len(self.t):
            return None
        seen = self.ticks[m, :] if self.leaky else self.ticks[m, :j + 1]
        out = {"t": int(self.t[m]), "o": float(self.ticks[m, 0]), "h": float(seen.max()), "l": float(seen.min()),
               "c": float(self.ticks[m, j]), "v": 1.0}
        if m:
            out.update(prev_t=int(self.t[m - 1]), prev_c=float(self.c[m - 1]))
        return out

    def live_status(self):
        return {"state": self.state, "why": "test", "server_now": None}


def expected_touch(cond, g, ticks, every=1):
    """Independent walk: the first (minute, substep) CHECKED at which the forming bar meets the condition, or the
    minute's completion (substep None) when the touch came after the minute's last check."""
    prev_c = None
    for m in range(ticks.shape[0]):
        for j in range(0, ticks.shape[1], every):
            h, l = ticks[m, :j + 1].max(), ticks[m, :j + 1].min()
            if _meets(cond, g, prev_c, h, l):
                return (m, j)
        if _meets(cond, g, prev_c, ticks[m].max(), ticks[m].min()):
            return (m, None)
        prev_c = ticks[m, -1]
    return None


def _meets(cond, g, pc, h, l):
    if g["kind"] == "zone":
        lo, hi = g["low"], g["high"]
        if pc is None:
            return False
        if cond == "enter":
            return (pc < lo or pc > hi) and h >= lo and l <= hi
        return lo <= pc <= hi and (h > hi or l < lo)
    lv = g["price"]
    if cond == "above":
        return h >= lv
    if cond == "below":
        return l <= lv
    if pc is None:
        return False
    up, dn = pc < lv and h >= lv, pc > lv and l <= lv
    return {"cross": up or dn, "cross_up": up, "cross_down": dn}[cond]


@unittest.skipIf(pd is None, "needs pandas")
class TouchAlertTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_touch_"))
        rng = np.random.default_rng(11)
        steps = rng.normal(0, 2e-5, (180, 6)).ravel()
        self.ticks = (1.1 + np.cumsum(steps)).reshape(180, 6).round(5)
        self.t0 = 1_764_000_000 // 60 * 60
        self.alerts = []
        lo, hi = self.ticks.min(), self.ticks.max()
        for i in range(60):
            cond = ["cross", "cross_up", "cross_down", "above", "below"][i % 5]
            lv = float(np.round(rng.uniform(lo, hi), 5))
            self.alerts.append((cond, {"kind": "level", "price": lv}))
        for i in range(20):
            a, b = sorted(np.round(rng.uniform(lo, hi, 2), 5))
            self.alerts.append(("enter" if i % 2 else "exit", {"kind": "zone", "low": float(a), "high": float(b)}))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, every=1, leaky=False, trigger="touch"):
        feed = StepFeed(self.ticks, self.t0, leaky=leaky)
        store = alerts.AlertStore(self.tmp / f"a{every}{int(leaky)}{trigger}")
        info = lambda s: {"symbol": "EURUSD", "timeframes": ["M1", "H1"], "digits": 5}   # noqa: E731
        made = [store.create({"symbol": "EURUSD", "cond": c, "geom": g, "since": self.t0, "trigger": trigger},
                             symbol_info=info)["id"] for c, g in self.alerts]
        eng = alerts.AlertEngine(feed, store)
        fired = {}

        def check():
            for ev in eng.check():                      # label by the bar it fired on (a completion check also
                m_ev = (ev["bar_t"] - self.t0) // 60     # sees the next minute's first tick)
                fired.setdefault(ev["alert"], []).append((m_ev, feed.j if ev["intrabar"] else None, ev["intrabar"]))

        for m in range(self.ticks.shape[0]):
            for j in range(0, self.ticks.shape[1], every):
                feed.n, feed.j = m, j
                check()
            feed.n, feed.j = m + 1, 0                   # minute m completes: its bar is checked whole
            check()
        return made, fired

    def test_touch_fires_on_the_first_check_that_sees_it_once(self):
        made, fired = self._run()
        n_hit = 0
        for aid, (cond, g) in zip(made, self.alerts):
            want = expected_touch(cond, g, self.ticks)
            got = fired.get(aid, [])
            if want is None:
                self.assertEqual(got, [], (cond, g))
                continue
            n_hit += 1
            self.assertEqual(len(got), 1, (cond, g, got))                  # once, never again at completion
            self.assertEqual(got[0][:2], want, (cond, g))
            self.assertTrue(got[0][2])
        self.assertGreater(n_hit, 30)

    def test_sparse_checks_miss_nothing(self):
        made, fired = self._run(every=4)                 # checks at substeps 0 and 4: the last tick is unseen
        at_close = 0
        for aid, (cond, g) in zip(made, self.alerts):
            want = expected_touch(cond, g, self.ticks)
            got = fired.get(aid, [])
            self.assertEqual(len(got) == 1, want is not None, (cond, g, got))
            if want is not None:
                self.assertEqual(got[0][0], want[0], (cond, g))                 # the same minute, never missed
                self.assertEqual(got[0][:2], expected_touch(cond, g, self.ticks, every=4))
                at_close += got[0][1] is None
        self.assertGreater(at_close, 0)                  # some were caught only when their bar completed

    def test_planted_lookahead_fires_early_and_is_caught(self):
        made, fired = self._run(leaky=True)
        early = 0
        for aid, (cond, g) in zip(made, self.alerts):
            want = expected_touch(cond, g, self.ticks)
            got = fired.get(aid, [])
            if want is not None and got and got[0][:2] < want:
                early += 1
        self.assertGreater(early, 5)                         # the timing test has power

    def test_close_trigger_waits_for_the_complete_bar(self):
        made, fired = self._run(trigger="close")
        for aid, (cond, g) in zip(made, self.alerts):
            got = fired.get(aid, [])
            self.assertTrue(all(j is None and not intrabar for _, j, intrabar in got), (cond, got))

    def test_arming_never_fires_on_a_touch_before_the_alert_existed(self):
        """Minute 10 makes its high (1.10100) BEFORE the alerts are created at its third tick; after that it trades
        1.10020 - 1.10040. Minute 12 reaches 1.10090 at its fourth tick."""
        base = np.full((16, 6), 1.1001)
        base[10] = [1.1000, 1.1010, 1.1002, 1.1003, 1.1004, 1.1001]
        base[11] = [1.1001, 1.1002, 1.1005, 1.1003, 1.1002, 1.1002]
        base[12] = [1.1002, 1.1004, 1.1006, 1.1009, 1.1005, 1.1004]
        cases = {  # cond, level: (minute, substep) it must fire at (None: not by minute 15)
            ("above", 1.1008): (12, 3),        # the pre-arm high of minute 10 must not fire it
            ("above", 1.1003): (10, 3),        # touched after arming, inside the arm minute
            ("cross_up", 1.1003): (10, 3),     # price at arming 1.1002 < 1.1003, then 1.1003
            ("cross_down", 1.1005): None,      # the cross down (1.1010 -> 1.1002) was before arming
            ("below", 1.1000): None,           # the low 1.1000 was the minute's first tick, before arming
        }
        info = lambda s: {"symbol": "EURUSD", "timeframes": ["M1"], "digits": 5}   # noqa: E731
        old = alerts._now

        def run(nolive=False, floored=False):
            feed = StepFeed(base, self.t0)
            if nolive:
                feed.forming = lambda sym, tf: None
            store = alerts.AlertStore(self.tmp / f"arm{int(nolive)}{int(floored)}")
            eng = alerts.AlertEngine(feed, store)
            ids, got = {}, {}
            for m in range(9, 16):
                for j in range(6):
                    feed.n, feed.j = m, j
                    if (m, j) == (10, 2):
                        alerts._now = lambda: float(self.t0 + 600 + 25)
                        try:
                            for (cond, lv) in cases:
                                body = {"symbol": "EURUSD", "cond": cond, "geom": {"kind": "level", "price": lv}}
                                if floored:
                                    body["since"] = self.t0 + 600          # the old rule: the minute it was made
                                ids[store.create(body, symbol_info=info)["id"]] = (cond, lv)
                        finally:
                            alerts._now = old
                    for ev in eng.check():
                        got.setdefault(ids[ev["alert"]], (m, j if ev["intrabar"] else None))
                feed.n, feed.j = m + 1, 0
                for ev in eng.check():
                    got.setdefault(ids[ev["alert"]], ((ev["bar_t"] - self.t0) // 60, None))
            return got

        got = run()
        for k, want in cases.items():
            self.assertEqual(got.get(k), want, k)
        # no live layer: the arm minute is skipped; the first fire is on a later complete bar
        got = run(nolive=True)
        self.assertEqual(got.get(("above", 1.1008)), (12, None))
        self.assertEqual(got.get(("above", 1.1003)), (11, None))
        self.assertIsNone(got.get(("cross_down", 1.1005)))
        # planted: the old minute-floored rule fires on the pre-arm high and the pre-arm cross - the test's power
        got = run(floored=True)
        self.assertEqual(got.get(("above", 1.1008)), (10, 2))
        self.assertEqual(got.get(("below", 1.1)), (10, 2))

    def test_feed_health_messages(self):
        feed = StepFeed(self.ticks, self.t0)
        store = alerts.AlertStore(self.tmp / "h")
        eng = alerts.AlertEngine(feed, store)
        old = alerts.HEALTH_GRACE_S
        alerts.HEALTH_GRACE_S = 30
        try:
            self.assertEqual(eng.check(now=1000), [])
            feed.state = "down"
            self.assertEqual(eng.check(now=1010), [])        # inside the grace
            ev = eng.check(now=1045)
            self.assertEqual(len(ev), 1)
            self.assertIn("DOWN", ev[0]["name"])
            self.assertEqual(eng.check(now=1100), [])        # once
            feed.state = "live"
            ev = eng.check(now=1110)
            self.assertEqual(len(ev), 1)
            self.assertIn("back", ev[0]["name"])
            self.assertEqual(eng.check(now=1120), [])
            # a priceData job PAUSES the layer (its own MT5 sessions): the message must not say to open the terminal
            why = "priceData is busy (adding EURSEK): keep the FTMO terminal closed until it finishes"
            feed.live_status = lambda: {"state": "paused", "why": why, "terminal_open": False, "server_now": None}
            ev = eng.check(now=1200) or eng.check(now=1240)
            self.assertEqual(len(ev), 1)
            self.assertIn("DOWN", ev[0]["name"])
            self.assertIn("keep the FTMO terminal closed", ev[0]["text"])
            self.assertNotIn("Open the FTMO terminal", ev[0]["text"])
            # the control: a plain closed terminal still asks to open it
            feed.live_status = lambda: {"state": "live", "why": "", "terminal_open": True, "server_now": None}
            self.assertIn("back", eng.check(now=1300)[0]["name"])
            feed.live_status = lambda: {"state": "down", "why": "the FTMO terminal is closed", "terminal_open": False,
                                        "server_now": None}
            ev = eng.check(now=1310) or eng.check(now=1350)
            self.assertIn("Open the FTMO terminal again", ev[0]["text"])
        finally:
            alerts.HEALTH_GRACE_S = old


if __name__ == "__main__":
    unittest.main()
