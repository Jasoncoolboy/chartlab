"""The workstation's data side: ``feeds.PriceDataFeed`` and ``server`` (``python run.py serve``).

Real-data tests: they read the priceData folder and skip when it is absent. What they prove:

* built timeframes (MT5's M2..H12) sit on the FTMO server-midnight grid and equal an independent build from native H1;
* paging with ``before`` gives exactly the bars of one big load, and nothing before ``clean_from`` without pre_clean;
* folding the replay M1 bars by their ``bins`` rebuilds every timeframe's bars, including across both US DST switches
  and a weekend (the page builds its forming bar this way);
* costs are priceData's own ``all_in_pips``;
* the server answers only 127.0.0.1 / localhost, refuses cross-origin writes, bad names, unknown symbols and
  clock-less setup rows, and exports a static page.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

try:
    import numpy as np
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None

ROOT = Path(__file__).resolve().parents[1]
REAL_PRICEDATA = Path(r"C:\personalCode\tradingProjects\priceData")
HAVE_DATA = pd is not None and (REAL_PRICEDATA / "data" / "clean" / "EURUSD" / "EURUSD_M1.parquet").exists()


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
    from chartlab import feeds, pricedata, server, sources  # noqa: E402

FEED = None


def feed():
    global FEED
    if FEED is None:
        FEED = feeds.PriceDataFeed(REAL_PRICEDATA)
    return FEED


def _utc(s: str) -> int:
    return int(pd.Timestamp(s).value // 1_000_000_000)


def _server(t):
    return sources.utc_to_ftmo_server(pd.DatetimeIndex(pd.to_datetime(np.asarray(t, dtype=np.int64), unit="s")))


@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestBuiltTimeframes(unittest.TestCase):
    def test_built_bins_sit_on_the_server_midnight_grid(self):
        for tf in feeds.BUILT:
            fr = feed().frame("EURUSD", tf)
            srv = _server(fr.t[-3000:])
            secs = (srv - srv.normalize()).total_seconds().astype(int)
            self.assertEqual(int((secs % feeds.SECONDS[tf]).max()), 0, tf)
            self.assertTrue((np.diff(fr.t) > 0).all(), tf)

    def test_h2_h6_h12_equal_an_independent_build_from_native_h1(self):
        h1 = pricedata.load_frame("EURUSD", "H1", clock="server", root=REAL_PRICEDATA).iloc[-20000:]
        for tf, hours in (("H2", 2), ("H6", 6), ("H12", 12)):
            key = h1.index.floor(f"{hours}h")
            g = h1.groupby(key).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"})
            g = g.iloc[1:-1]                               # the cut can split the first / last group
            fr = feed().frame("EURUSD", tf)
            utc = sources.ftmo_server_to_utc(g.index)
            t = (pd.DatetimeIndex(utc).asi8 // 1_000_000_000)
            ix = np.searchsorted(fr.t, t)
            self.assertTrue((fr.t[ix] == t).all(), f"{tf}: a bin of the H1 build is missing")
            for col, arr in (("Open", fr.o), ("High", fr.h), ("Low", fr.l), ("Close", fr.c)):
                self.assertLess(float(np.abs(arr[ix] - g[col].to_numpy()).max()), 1e-9, f"{tf} {col}")
            self.assertGreater(len(g), 1000)

    def test_built_frame_leaves_out_the_bar_still_forming(self):
        fr = feed().frame("EURUSD", "H12")
        m1 = feed().frame("EURUSD", "M1")
        self.assertLessEqual(fr.t[-1] + 12 * 3600, m1.t[-1] + 60 + 3600)   # +1 h: a DST day is 25 h long


@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestPaging(unittest.TestCase):
    def test_pages_equal_one_big_load(self):
        for tf in ("H1", "M20"):
            big = feed().bars("EURUSD", tf, limit=9000)
            t, before = [], None
            for _ in range(3):
                page = feed().bars("EURUSD", tf, before=before, limit=3000)
                t = page["t"] + t
                before = page["t"][0]
            self.assertEqual(t, big["t"], tf)
            self.assertTrue(page["more"])

    def test_nothing_before_clean_from_unless_pre_clean(self):
        info = feed().symbol_info("EURUSD")
        first = feed().bars("EURUSD", "D1", before=info["clean_from"] + 86400 * 3, limit=20000)
        self.assertFalse(first["more"])
        self.assertGreaterEqual(first["t"][0], info["clean_from"] - 86400)       # D1 opens the evening before
        pre = feed().bars("EURUSD", "D1", before=info["clean_from"], limit=20000, pre_clean=True)
        self.assertLess(pre["t"][0], info["clean_from"] - 86400 * 300)
        self.assertEqual(pre["pre_clean_until"], info["clean_from"])
        notes = feed().notes("EURUSD", "D1", pre_clean=True, check=False)
        self.assertTrue(any(n["level"] == "warn" and "PRE-CLEAN" in n["text"] for n in notes))

    def test_symbol_and_timeframe_are_refused_by_name(self):
        with self.assertRaises(feeds.FeedError):
            feed().bars("NOPE", "H1")
        for bad in ("S5", "H30", "D400", "M7x"):          # round 5: M7, H5, D2 ... are timeframes now
            with self.assertRaises(feeds.FeedError):
                feed().bars("EURUSD", bad)
        with self.assertRaises(feeds.FeedError):
            feed().bars("EURUSD", "H1", limit=feeds.MAX_LIMIT + 1)


@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestReplayBins(unittest.TestCase):
    """Folding the M1 bars by ``bins`` must rebuild the feed's own bars (forming-bar construction)."""

    TFS = ("M5", "M15", "H1", "H2", "H4", "D1", "W1")

    def _check_window(self, start: str, end: str):
        a, b = _utc(start), _utc(end)
        got = feed().bins("EURUSD", self.TFS, a, b)
        t = np.asarray(got["t"])
        self.assertGreater(len(t), 1000)
        for tf in self.TFS:
            bins = np.asarray(got["bins"][tf])
            fr = feed().frame("EURUSD", tf)
            # only bins wholly inside the window: the first and last bin may be cut by it
            keys = np.unique(bins)[1:-1]
            self.assertGreater(len(keys), 0, tf)
            ix = np.searchsorted(fr.t, keys)
            self.assertTrue((fr.t[ix] == keys).all(), f"{tf}: a folded bin is not a bar of the frame")
            for k, i in zip(keys, ix):
                sel = bins == k
                o, h = got["o"][int(np.argmax(sel))], max(np.asarray(got["h"])[sel])
                lo, c = min(np.asarray(got["l"])[sel]), got["c"][int(len(sel) - 1 - np.argmax(sel[::-1]))]
                self.assertEqual((o, h, lo, c), (fr.o[i], fr.h[i], fr.l[i], fr.c[i]), f"{tf} at {k}")

    def test_us_dst_start_week(self):              # 2026-03-08 07:00Z: server moves from UTC+2 to UTC+3
        self._check_window("2026-02-25", "2026-03-18")

    def test_us_dst_end_week(self):                # 2025-11-02 06:00Z: back to UTC+2
        self._check_window("2025-10-22", "2025-11-12")

    def test_an_ordinary_week_with_its_weekend(self):
        self._check_window("2026-06-10", "2026-06-24")


@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestCosts(unittest.TestCase):
    def test_costs_are_pricedatas_own(self):
        pkg = pricedata.package(REAL_PRICEDATA)
        for sym, px in (("EURUSD", 1.16), ("XAUUSD", 4540.0), ("USDJPY", 155.0), ("EURGBP", 0.87)):
            c = feed().costs(sym, px)
            for k in (0, 1, 2):
                self.assertEqual(c["all_in_pips"][str(k)], pkg.all_in_pips(sym, px, k), (sym, k))
            self.assertEqual(c["pip"], pkg.COST_MODELS[sym]["pip"])


@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.srv = server.make_server(0, workspace=cls.tmp.name, feed=feed())
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def call(self, path, method="GET", body=None, headers=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode())
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_foreign_host_and_cross_origin_writes_are_refused(self):
        self.assertEqual(self.call("/api/info", headers={"Host": f"evil.example:{self.port}"})[0], 403)
        st, _ = self.call("/api/layout", "PUT", {"a": 1}, headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403)
        self.assertEqual(self.call("/api/layout", "PUT", {"a": 1})[0], 200)
        self.assertEqual(self.call("/api/layout")[1]["layout"], {"a": 1})

    def test_drawings_round_trip_and_names_are_checked(self):
        st, out = self.call("/api/drawings/eurusd", "PUT", {"drawings": [{"kind": "trend-line", "id": "x"}]})
        self.assertEqual((st, out["symbol"]), (200, "EURUSD"))
        self.assertEqual(self.call("/api/drawings/EURUSD")[1]["drawings"], [{"kind": "trend-line", "id": "x"}])
        self.assertEqual(self.call("/api/drawings/..%2Fx", "PUT", {"drawings": []})[0], 400)
        self.assertEqual(self.call("/api/setups/..%2F..%2Fsecret")[0], 400)

    def test_setup_rows_need_a_clock_and_come_back_in_utc(self):
        rows = [{"dir": "long", "entry_time": "2026-11-20 10:15", "entry_price": 1.085, "stop": 1.083,
                 "target": 1.089}]
        st, out = self.call("/api/setups/parse", "POST", {"rows": rows, "symbol": "EURUSD"})
        self.assertEqual(st, 400)
        self.assertIn("clock", out["error"])
        st, out = self.call("/api/setups/parse", "POST", {"rows": rows, "symbol": "EURUSD", "clock": "ftmo"})
        self.assertEqual(st, 200)
        self.assertEqual(out["setups"][0]["entry_time"], _utc("2026-11-20 08:15"))   # server UTC+2 in November
        self.assertEqual(out["setups"][0]["rr"], 2.0)
        bad = [{"dir": "long", "entry_time": "2026-11-20 10:15", "entry_price": 1.085, "stop": 1.09}]
        self.assertEqual(self.call("/api/setups/parse", "POST", {"rows": bad, "clock": "utc"})[0], 400)

    def test_setup_files_in_the_workspace(self):
        doc = {"clock": "utc", "symbol": "GBPUSD", "timeframe": "H1", "label": "demo",
               "rows": [{"dir": "short", "entry_time": "2026-11-20 10:00", "entry_price": 1.30, "stop": 1.31}]}
        (Path(self.tmp.name) / "setups" / "demo.json").write_text(json.dumps(doc), encoding="utf-8")
        self.assertIn("demo", self.call("/api/setups")[1]["files"])
        st, out = self.call("/api/setups/demo")
        self.assertEqual((st, out["label"], out["setups"][0]["symbol"], out["setups"][0]["tf"]),
                         (200, "demo", "GBPUSD", "H1"))

    def test_bars_bins_and_errors(self):
        st, out = self.call("/api/bars?symbol=USDJPY&tf=H4&limit=5")
        self.assertEqual((st, out["count"], out["tf"]), (200, 5, "H4"))
        self.assertEqual(self.call("/api/bars?symbol=USDJPY&tf=H4&limit=abc")[0], 400)
        self.assertEqual(self.call("/api/bars?tf=H4")[0], 400)
        st, out = self.call(f"/api/bins?symbol=EURUSD&tfs=M15,H4&from={_utc('2026-06-10')}&to={_utc('2026-06-11')}")
        self.assertEqual(st, 200)
        self.assertEqual(len(out["bins"]["H4"]), len(out["t"]))

    def test_export_writes_a_static_page(self):
        a = _utc("2026-06-10")
        st, out = self.call("/api/export", "POST", {
            "symbol": "EURUSD", "timeframes": ["M15", "H1", "H3"], "from": a, "to": a + 86400, "name": "t1",
            "zones": [{"start": a + 3600, "end": a + 7200, "low": 1.0, "high": 1.2, "label": "z"}],
            "trades": [{"dir": "long", "entryTime": a + 7200, "entryPrice": 1.1, "sl": 1.0, "tp": 1.2}]})
        self.assertEqual(st, 200, out)
        self.assertEqual(out["skipped"], ["H3"])
        page = Path(out["path"]).read_text(encoding="utf-8")
        self.assertIn('"zones"', page)
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/exports/t1.html", timeout=30) as r:
            self.assertEqual(r.status, 200)


if __name__ == "__main__":
    unittest.main()
