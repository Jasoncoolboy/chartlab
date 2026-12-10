"""The workstation PAGE (``assets/workstation``) in headless Edge, through the real server on real priceData bars.

What it proves (each test names its check):

* ``core.js``: every indicator is causal (the node cut test, with a planted look-ahead it must catch);
* the page boots with no script error, pages older bars in so the chart equals one big load, draws every style and
  scale, puts indicator panes in and takes them out again, and loads a built timeframe (H2) bar for bar from the feed;
* REPLAY IS CAUSAL: at a cursor T every chart (M5 .. MN, built H2 included) holds exactly the bars that
  ``pricedata.aggregate_m1`` builds from the M1 bars opening before T - the bar still forming included - and nothing
  opening at or after T; checked at cursors across both US DST switches, a weekend and mid-month, and after each step.
  Audit power: the reference one minute later differs in most checks, so a one-minute leak would fail;
* a second window follows the replay cursor (BroadcastChannel);
* drawings are saved per symbol in UTC, come back after a reload and do not move through an MYT <-> UTC switch;
* a setups file opened by URL shows its setup (zone + position) at the right UTC time, and the position label's net R
  uses priceData's costs;
* Export writes a static ChartLab page that opens without errors;
* v0.6.0: the look settings and the View toggles act on every chart, maximise, a screenshot, the bar cap by layout and
  Load all; session boxes = the high-low of their bars and the previous day / week levels = priceData's D1 / W1, both
  causal in replay (the forming day is never a level); the scrub slider keeps replay causal; a practice trade's fill,
  exit and net R = an independent re-walk of priceData M1 with priceData costs, and a backward jump saves the session;
  alerts from the page (a line on the chart, an event shown, a drawing-linked alert that follows its drawing); the
  drawings conflict banner merges both sides, and a presence notice shows.

Skips when the priceData folder, Microsoft Edge or ``websockets`` is missing (node: only the core test).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

try:
    import numpy as np
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None
try:
    import websockets  # noqa: F401
    from cdp import Browser, edge_path
    HAVE_BROWSER = edge_path() is not None
except ImportError:  # pragma: no cover
    HAVE_BROWSER = False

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
    from chartlab import feeds, pricedata, server, sources  # noqa: E402


def _utc(s: str) -> int:
    return int(pd.Timestamp(s).value // 1_000_000_000)


_M1 = {}


def _m1(sym: str):
    """priceData M1 in server time, with each bar's UTC open (seconds)."""
    if sym not in _M1:
        fr = pricedata.load_frame(sym, "M1", clock="server", root=REAL_PRICEDATA)
        utc = pd.DatetimeIndex(sources.ftmo_server_to_utc(fr.index)).asi8 // 1_000_000_000
        _M1[sym] = (fr, utc)
    return _M1[sym]


def reference(sym: str, tf: str, cursor: int, n: int = 3) -> list:
    """The last ``n`` ``tf`` bars as known at ``cursor``: aggregate_m1 of the M1 bars opening before it (UTC opens)."""
    fr, u = _m1(sym)
    b = int(np.searchsorted(u, cursor, side="left"))
    a = int(np.searchsorted(u, cursor - 130 * 86400, side="left"))   # whole bins: 3 MN bars back fit in 130 days
    cut = fr.iloc[a:b]
    agg = cut if tf == "M1" else pricedata.aggregate_m1(cut, tf)
    agg = agg.iloc[-n:]
    t = pd.DatetimeIndex(sources.ftmo_server_to_utc(agg.index)).asi8 // 1_000_000_000
    return [[int(t[i]), *(float(agg[k].iloc[i]) for k in ("Open", "High", "Low", "Close"))] for i in range(len(agg))]


PAGE_BARS = """(function (i, n) { var c = WS.cells()[i], B = c.B, k = B.t.length;
  var out = []; for (var j = Math.max(0, k - n); j < k; j++) out.push([B.t[j], B.o[j], B.h[j], B.l[j], B.c[j]]);
  return { tf: c.cfg.tf, bars: out, maxT: k ? Math.max.apply(null, B.t.slice(-50)) : null, count: k }; })"""


@unittest.skipUnless(NODE, "node not installed")
class TestCoreJs(unittest.TestCase):
    def test_core_indicators_are_causal_node(self):
        r = subprocess.run([NODE, "--test", str(HERE / "workstation_core.test.js")], capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-2000:])
        self.assertIn("# fail 0", r.stdout)


NODE_CALC = r"""
const C = require(process.argv[1]); const fs = require('fs');
const job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = {};
for (const [id, p] of job.inds) {
  const r = C.INDICATORS[id].calc(job.bars, p); out[id + JSON.stringify(p)] = r.map(s => [s.key, s.values]);
}
process.stdout.write(JSON.stringify(out));
"""


def _seeded(x: "pd.Series", n: int, alpha: float) -> "pd.Series":
    """An exponential average seeded with the SMA of its first n values (TradingView's ta.ema / ta.rma)."""
    full = x.index
    x = x.dropna()
    out = pd.Series(np.nan, index=full)
    if len(x) < n:
        return out
    y = x.iloc[n - 1:].copy()
    y.iloc[0] = x.iloc[:n].mean()
    out.loc[y.index] = y.ewm(alpha=alpha, adjust=False).mean()
    return out


def pandas_reference(df: "pd.DataFrame", ind: str, p: dict) -> dict:
    """Each indicator recomputed with pandas, written independently of core.js (rolling / ewm, not loops)."""
    c, h, lo = df["c"], df["h"], df["l"]
    if ind == "SMA":
        return {"SMA": c.rolling(p["length"]).mean()}
    if ind == "EMA":
        return {"EMA": _seeded(c, p["length"], 2 / (p["length"] + 1))}
    if ind == "WMA":
        w = np.arange(1, p["length"] + 1, dtype=float)
        return {"WMA": c.rolling(p["length"]).apply(lambda v: float(np.dot(v, w) / w.sum()), raw=True)}
    if ind == "BB":
        m, sd = c.rolling(p["length"]).mean(), c.rolling(p["length"]).std(ddof=0)
        return {"Upper": m + p["mult"] * sd, "Basis": m, "Lower": m - p["mult"] * sd}
    if ind == "DONCHIAN":
        up, dn = h.rolling(p["length"]).max(), lo.rolling(p["length"]).min()
        return {"Upper": up, "Mid": (up + dn) / 2, "Lower": dn}
    if ind == "RSI":
        d = c.diff()
        ru = _seeded(d.clip(lower=0), p["length"], 1 / p["length"])
        rd = _seeded((-d).clip(lower=0), p["length"], 1 / p["length"])
        r = 100 - 100 / (1 + ru / rd)
        return {"RSI": r.where(rd != 0, 100.0).where(ru.notna())}
    if ind == "MACD":
        line = _seeded(c, p["fast"], 2 / (p["fast"] + 1)) - _seeded(c, p["slow"], 2 / (p["slow"] + 1))
        sig = _seeded(line, p["signal"], 2 / (p["signal"] + 1)).reindex(c.index)
        return {"MACD": line, "Signal": sig, "Hist": line - sig}
    if ind == "ATR":
        pc = c.shift(1)
        tr = pd.concat([h - lo, (h - pc).abs(), (lo - pc).abs()], axis=1).max(axis=1)
        tr.iloc[0] = h.iloc[0] - lo.iloc[0]
        return {"ATR": _seeded(tr, p["length"], 1 / p["length"])}
    if ind == "STOCH":
        hh, ll = h.rolling(p["length"]).max(), lo.rolling(p["length"]).min()
        raw = (100 * (c - ll) / (hh - ll)).where(hh != ll, 50.0).where(hh.notna())
        k = raw.rolling(p["smoothK"]).mean()
        return {"%K": k, "%D": k.rolling(p["d"]).mean()}
    raise KeyError(ind)


@unittest.skipUnless(HAVE_DATA and NODE, "needs the priceData folder and node")
class TestIndicatorParity(unittest.TestCase):
    """core.js indicator values = an independent pandas reference, on real bars (a 5-digit pair and gold)."""

    INDS = [("SMA", {"length": 50}), ("EMA", {"length": 50}), ("EMA", {"length": 9}), ("WMA", {"length": 20}),
            ("BB", {"length": 20, "mult": 2}), ("DONCHIAN", {"length": 20}), ("RSI", {"length": 14}),
            ("MACD", {"fast": 12, "slow": 26, "signal": 9}), ("ATR", {"length": 14}),
            ("STOCH", {"length": 14, "smoothK": 3, "d": 3})]

    def check(self, sym: str, tf: str):
        fd = feeds.PriceDataFeed(REAL_PRICEDATA)
        b = fd.bars(sym, tf, limit=3000)
        df = pd.DataFrame({k: b[k] for k in ("o", "h", "l", "c", "v")})
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp) / "job.json"
            job.write_text(json.dumps({"bars": {k: b[k] for k in ("t", "o", "h", "l", "c", "v")},
                                       "inds": self.INDS}), encoding="utf-8")
            r = subprocess.run([NODE, "-e", NODE_CALC, str(ROOT / "assets" / "workstation" / "core.js"), str(job)],
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        checked = 0
        for ind, p in self.INDS:
            ref = pandas_reference(df, ind, p)
            for key, vals in got[ind + json.dumps(p, separators=(",", ":"))]:
                js = np.array([np.nan if v is None else v for v in vals], dtype=float)
                py = ref[key].to_numpy(dtype=float)
                np.testing.assert_array_equal(np.isnan(js), np.isnan(py), f"{sym} {tf} {ind} {key}: warm-up")
                ok = ~np.isnan(py)
                scale = max(1.0, float(np.nanmax(np.abs(py))))
                np.testing.assert_allclose(js[ok], py[ok], rtol=1e-9, atol=1e-9 * scale,
                                           err_msg=f"{sym} {tf} {ind} {key}")
                checked += int(ok.sum())
        self.assertGreater(checked, 50_000)

    def test_eurusd_h1(self):
        self.check("EURUSD", "H1")

    def test_xauusd_m15(self):
        self.check("XAUUSD", "M15")


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs the priceData folder, Microsoft Edge and websockets")
class TestWorkstationPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="chartlab_ws_page_")
        cls.ws = Path(cls.tmp) / "workspace"
        cls.srv = server.make_server(0, root=REAL_PRICEDATA, workspace=cls.ws)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.feed = cls.srv.feed
        cls.b = Browser(width=1500, height=900, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------------ helpers
    def open(self, query: str = "", win: str | None = None):
        """Load the page as its own window name (each test starts from the default layout)."""
        self.b.errors.clear()
        win = win or self._testMethodName.split("_")[1]
        self.b.goto(self.url + "?win=t" + win + ("&" + query.lstrip("?") if query else ""))
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells.every(function (c) { return c.bars > 0; })",
                    timeout=90)
        self.idle()

    def idle(self):
        self.b.eval("WS.idle()", timeout=120)
        self.b.pump(0.3)

    def no_errors(self):
        self.assertEqual(self.b.errors, [], "page errors")

    def dbg(self):
        return self.b.eval("WS.debug()")

    # ------------------------------------------------------------------ live charts
    def test_01_boots_and_pages_older_bars_seamlessly(self):
        self.open()
        d = self.dbg()
        c = d["cells"][0]
        self.assertEqual((c["symbol"], c["tf"], c["bars"], c["seriesBars"]), ("EURUSD", "H1", 3000, 3000))
        full = self.feed.bars("EURUSD", "H1", limit=6000)
        self.assertEqual(c["last"], full["t"][-1])
        vis0 = self.b.eval("WS.cells()[0].chart.timeScale().getVisibleRange()")
        self.b.eval("(function(){var c=WS.cells()[0], ts=c.chart.timeScale(), r=ts.getVisibleLogicalRange();"
                    "ts.setVisibleLogicalRange({from: 5, to: 5 + (r.to - r.from)});})()")
        self.b.wait("WS.cells()[0].B.t.length >= 6000 && !WS.cells()[0].paging", timeout=60)
        self.idle()
        got = self.b.eval("(function(){var B=WS.cells()[0].B; return {t:B.t, c:B.c};})()")
        self.assertEqual(got["t"], full["t"], "paged bars = one big load")
        self.assertEqual(got["c"], full["c"])
        self.assertTrue(all(x < y for x, y in zip(got["t"], got["t"][1:])))
        vis1 = self.b.eval("(function(){var c=WS.cells()[0]; return c.chart.timeScale().getVisibleRange();})()")
        self.assertIsNotNone(vis1)
        # the view stays on the same bars while older ones come in (it was moved to logical 5 first)
        self.assertLess(vis1["from"], vis0["from"])
        self.no_errors()

    def test_02_styles_scales_and_indicator_panes(self):
        self.open()
        for st in ("bars", "hollow", "heikin", "line", "area", "candles"):     # round 7: the ▾ menu holds every type
            self.b.eval("document.getElementById('styleMore').click()")
            self.b.eval(f"document.querySelector('#pop .it.sty[data-style={st}]').click()")
            self.b.pump(0.2)
            c = self.dbg()["cells"][0]
            self.assertEqual((c["style"], c["seriesBars"]), (st, c["bars"]), st)
        for mode in (1, 2, 0):
            self.b.eval("WS.chartMenuAt(300, 200)")                            # round 7: Settings and the chart menu
            self.b.eval(f"document.querySelector('#pop .scalerow [data-scale=\"{mode}\"]').click()")
            self.assertEqual(self.b.eval("WS.cells()[0].series.priceScale().options().mode"), mode)
        self.b.eval("document.getElementById('btnInd').click()")
        self.b.eval("document.querySelector('#mBody button[data-id=RSI]').click()")
        self.b.eval("document.querySelector('#mBody button[data-id=MACD]').click()")
        self.b.eval("document.getElementById('mClose').click()")
        self.b.pump(0.3)
        c = self.dbg()["cells"][0]
        self.assertEqual(c["inds"], ["EMA", "RSI", "MACD"])
        self.assertEqual(c["panes"], 3)
        self.b.eval("(function(){var c=WS.cells()[0]; c.cfg.inds = c.cfg.inds.slice(0, 1); c.rebuildInds();})()")
        self.b.pump(0.3)
        self.assertEqual(self.dbg()["cells"][0]["panes"], 1, "empty indicator panes are taken out")
        self.no_errors()

    def test_03_built_timeframe_is_the_feeds_bars(self):
        self.open()
        self.b.eval("WS.cells()[0].setTF('H2')")
        self.b.wait("WS.cells()[0].cfg.tf === 'H2' && WS.cells()[0].busy === 0 && WS.cells()[0].B.t.length > 100")
        self.idle()
        got = self.b.eval("(function(){var B=WS.cells()[0].B; return {t:B.t,o:B.o,h:B.h,l:B.l,c:B.c};})()")
        fr = self.feed.frame("EURUSD", "H2")
        i = int(np.searchsorted(fr.t, got["t"][0]))
        n = len(got["t"])
        self.assertEqual(got["t"], fr.t[i:i + n].tolist())
        for k, arr in (("o", fr.o), ("h", fr.h), ("l", fr.l), ("c", fr.c)):
            self.assertEqual(got[k], arr[i:i + n].tolist(), k)
        # round 7: the data notes are asked 1 s after the chart settles (off the switch's path)
        self.b.wait("WS.debug().cells[0].notes && WS.debug().cells[0].notes.length > 0", timeout=20)
        notes = self.dbg()["cells"][0]["notes"]
        self.assertTrue(any("built" in x["text"].lower() for x in notes), notes)
        self.no_errors()

    # ------------------------------------------------------------------ replay
    def _check_replay(self, cursor: int, power: list):
        d = self.dbg()
        self.assertEqual(d["replay"]["cursor"], cursor)
        _, u = _m1("EURUSD")
        has_next = bool(len(u) and u[int(np.searchsorted(u, cursor))] == cursor) if cursor <= u[-1] else False
        for i, cell in enumerate(d["cells"]):
            got = self.b.eval(f"{PAGE_BARS}({i}, 3)")
            tf = got["tf"]
            ref = reference("EURUSD", tf, cursor)
            self.assertLess(got["maxT"], cursor, f"{tf}: a bar opening at/after the cursor is on the chart")
            self.assertEqual(len(got["bars"]), len(ref))
            for g, r in zip(got["bars"], ref):
                self.assertEqual(g[0], r[0], f"{tf} @ {cursor}: bar time")
                for k in range(1, 5):
                    self.assertAlmostEqual(g[k], r[k], places=9, msg=f"{tf} @ {cursor}: {g} vs {r}")
            if has_next:
                later = reference("EURUSD", tf, cursor + 60)
                power.append(later != ref)

    def test_04_replay_is_causal_on_every_timeframe(self):
        self.open()
        self.b.eval("WS.setLayout('8')")
        tfs = ["M5", "M15", "H1", "H2", "H4", "D1", "W1", "MN"]
        self.b.eval("(function(t){WS.cells().forEach(function(c,i){c.setTF(t[i]);});})(%s)" % json.dumps(tfs))
        self.idle()
        self.assertEqual([c["tf"] for c in self.dbg()["cells"]], tfs)
        self.b.eval("WS.state().active = 2")                                   # step one H1 bar at a time
        power = []
        cursors = [_utc("2026-03-09 10:37"),          # the Monday after the US DST start (FTMO server = UTC+3)
                   _utc("2025-11-03 00:13"),          # the Monday after the US DST end (server = UTC+2), 2 min in
                   _utc("2026-06-14 15:00"),          # a Sunday: the forming bars are Friday's
                   _utc("2025-07-17 13:29")]          # mid-month, mid-week
        for cur in cursors:
            self.b.eval(f"WS.replayTo({cur})", timeout=120)
            self.idle()
            self._check_replay(cur, power)
            for _ in range(3):
                self.b.eval("WS.replayStep()", timeout=120)
                self.idle()
                self._check_replay(self.dbg()["replay"]["cursor"], power)
        self.b.eval("document.getElementById('rpUnit').value = '60'")
        for _ in range(3):
            before = self.dbg()["replay"]["cursor"]
            self.b.eval("WS.replayStep()", timeout=120)
            self.idle()
            self.assertEqual(self.dbg()["replay"]["cursor"], before + 60)
            self._check_replay(before + 60, power)
        # audit power: one more minute changes the expected bars in most checks, so a one-minute leak would fail
        self.assertGreater(len(power), 60)
        self.assertGreater(sum(power) / len(power), 0.8, f"power {sum(power)}/{len(power)}")
        self.no_errors()

    def test_05_second_window_follows_the_replay_cursor(self):
        self.open()
        self.b.eval("window._w2 = window.open('/?win=t05b', 'w2', 'width=900,height=600'); true")
        self.b.wait("window._w2 && _w2.WS && _w2.WS.debug().cells.length && _w2.WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("_w2.WS.idle()", timeout=90)
        cur = _utc("2026-02-11 09:41")
        self.b.eval(f"WS.replayTo({cur})", timeout=120)
        self.b.wait(f"_w2.WS.debug().replay && _w2.WS.debug().replay.cursor === {cur}", timeout=60)
        self.b.eval("_w2.WS.idle()", timeout=90)
        self.b.eval("WS.replayStep()", timeout=120)
        self.idle()
        cur2 = self.dbg()["replay"]["cursor"]
        self.assertGreater(cur2, cur)
        self.b.wait(f"_w2.WS.debug().replay.cursor === {cur2}", timeout=60)
        self.b.eval("_w2.WS.idle()", timeout=90)
        w2 = self.b.eval("(function(){var c=_w2.WS.cells()[0], B=c.B, k=B.t.length;"
                         "return {tf:c.cfg.tf, last:[B.t[k-1],B.o[k-1],B.h[k-1],B.l[k-1],B.c[k-1]]};})()")
        ref = reference("EURUSD", w2["tf"], cur2, 1)[0]
        self.assertEqual(w2["last"][0], ref[0])
        for k in range(1, 5):
            self.assertAlmostEqual(w2["last"][k], ref[k], places=9)
        self.b.eval("WS.replayExit()")
        self.b.wait("!_w2.WS.debug().replay", timeout=30)
        self.b.eval("_w2.close(); true")
        self.no_errors()

    # ------------------------------------------------------------------ drawings
    def test_06_drawings_are_saved_in_utc_and_survive_reload_and_zone_switch(self):
        (self.ws / "drawings" / "EURUSD.json").unlink(missing_ok=True)
        self.open()
        self.b.eval("WS.setTZ('MYT')")
        t1, t2, p1, p2 = self.b.eval("(function(){var B=WS.cells()[0].B, n=B.t.length;"
                                     "return [B.t[n-60], B.t[n-12], B.l[n-60], B.h[n-12]];})()")
        self.b.eval(f"WS.cells()[0].dm.add({{kind:'trend-line', points:[{{time:{t1}+28800, price:{p1}}},"
                    f"{{time:{t2}+28800, price:{p2}}}]}})")
        path = self.ws / "drawings" / "EURUSD.json"
        end = time.time() + 20
        while time.time() < end and not (path.exists() and json.loads(path.read_text())):
            time.sleep(0.2)
        saved = json.loads(path.read_text())
        self.assertEqual(len(saved), 1)
        self.assertEqual([p["time"] for p in saved[0]["points"]], [t1, t2], "saved in UTC")
        stamp = path.stat().st_mtime_ns
        self.open()
        pts = self.b.eval("WS.cells()[0].dm.drawings()[0].points.map(function(p){return p.time;})")
        self.assertEqual(pts, [t1 + 28800, t2 + 28800])
        self.b.eval("WS.setTZ('UTC')")
        self.b.pump(1.0)
        pts = self.b.eval("WS.cells()[0].dm.drawings()[0].points.map(function(p){return p.time;})")
        self.assertEqual(pts, [t1, t2])
        self.assertEqual(path.stat().st_mtime_ns, stamp, "a zone switch does not rewrite the drawings")
        self.b.eval("WS.setTZ('MYT')")
        self.no_errors()

    # ------------------------------------------------------------------ setups
    def test_07_setup_file_opened_by_url_and_net_r_label(self):
        h1 = self.feed.frame("EURUSD", "H1")
        k = int(np.searchsorted(h1.t, _utc("2026-10-15 07:00")))      # 10:00 FTMO server (EEST)
        entry_t, entry = int(h1.t[k]), float(h1.o[k])
        stop, target = round(entry - 0.0015, 5), round(entry + 0.0030, 5)
        doc = {"clock": "ftmo", "symbol": "EURUSD", "timeframe": "H1", "label": "page test", "rows": [
            {"id": "s1", "dir": "long", "entry_time": "2026-10-15 10:00", "entry_price": entry, "stop": stop,
             "target": target, "exit_time": "2026-10-15 16:00", "exit_price": target, "net": 2.0, "net_unit": "R",
             "zone": {"start": "2026-10-14 08:00", "end": "2026-10-15 09:00", "low": round(entry - 0.0010, 5),
                      "high": round(entry + 0.0002, 5), "label": "demand"}}]}
        (self.ws / "setups").mkdir(parents=True, exist_ok=True)
        (self.ws / "setups" / "pagetest.json").write_text(json.dumps(doc), encoding="utf-8")
        self.open("?setups=pagetest&setup=s1")
        self.b.wait("WS.debug().cells[0].setup === 's1'", timeout=60)
        self.idle()
        s = self.b.eval("WS.setups().list[0]")
        self.assertEqual(s["entry_time"], entry_t, "ftmo 10:00 (EEST) = 07:00 UTC")
        c = self.dbg()["cells"][0]
        self.assertIn("long-position", c["overlay"])
        self.assertIn("rectangle", c["overlay"])
        self.assertLessEqual(c["visible"]["from"], entry_t)
        self.assertGreaterEqual(c["visible"]["to"], entry_t)
        costs = self.feed.costs("EURUSD", entry)
        pip = costs["pip"]
        rp, wp = (entry - stop) / pip, (target - entry) / pip
        win = (wp - costs["all_in_pips"]["1"]) / rp
        loss = -(rp + costs["all_in_pips"]["2"]) / rp
        self.b.wait("(function(){var c=WS.cells()[0], d=c.ov.drawings().filter(function(x){return x.kind==='long-position';})[0];"
                    "return d && c.formatLabel({id:'position-middle', text:'x', drawingId:d.id}).indexOf('net') >= 0;})()",
                    timeout=30)
        label = self.b.eval("(function(){var c=WS.cells()[0], d=c.ov.drawings().filter(function(x){return x.kind==='long-position';})[0];"
                            "return c.formatLabel({id:'position-middle', text:'x', drawingId:d.id});})()")
        self.assertEqual(label, f"RR {(target - entry) / (entry - stop):.2f}  \u00b7  net {'+' if win >= 0 else ''}{win:.2f}R / "
                                f"{loss:.2f}R after FTMO costs")
        tgt = self.b.eval("WS.cells()[0].formatLabel({id:'position-target', distance:%r, percent:0.27, digits:5})"
                          % (target - entry))
        self.assertEqual(tgt, f"Target {target - entry:.5f} (0.27%) {(target - entry) / pip:.1f} pips")
        self.no_errors()

    # ------------------------------------------------------------------ export
    def test_08_export_writes_a_static_page(self):
        self.open()
        r = self.b.eval("WS.exportStatic()", timeout=180)
        p = Path(r["path"])
        self.assertTrue(p.is_file())
        self.assertEqual(p.parent, (self.ws / "exports").resolve())
        self.assertGreater(p.stat().st_size, 150_000, "the library is inlined")
        self.b.errors.clear()
        self.b.goto(self.url.rstrip("/") + r["url"])
        self.b.wait("window.ChartLab && document.querySelector('canvas')", timeout=60)
        self.b.pump(1.0)
        self.no_errors()

    # ------------------------------------------------------------------ round 2 (v0.6.0)
    def test_09_look_visibility_maximise_screenshot_and_bar_cap(self):
        self.open()
        self.b.eval("WS.settings({theme: 'light', up: '#2962ff', scaleSide: 'left'})")
        self.b.pump(0.3)
        o = self.b.eval("(function(){var c=WS.cells()[0], o=c.chart.options(); return {bg:o.layout.background.color, "
                        "left:o.leftPriceScale.visible, right:o.rightPriceScale.visible, up:c.series.options().upColor, "
                        "light:document.body.classList.contains('light')};})()")
        self.assertEqual(o, {"bg": "#ffffff", "left": True, "right": False, "up": "#2962ff", "light": True})
        for key, probe, off in (("grid", "WS.cells()[0].chart.options().grid.vertLines.visible", False),
                                ("drawings", "WS.cells()[0].dm.drawingsVisible()", False),
                                ("indicators", "WS.cells()[0].indSeries.length", 0),
                                ("watermark", "!!WS.cells()[0].wm", False)):
            on = self.b.eval(probe)
            self.b.eval(f"WS.toggleShow('{key}', false)")
            self.b.pump(0.2)
            self.assertEqual(self.b.eval(probe), off, key)
            self.b.eval(f"WS.toggleShow('{key}', true)")
            self.b.pump(0.2)
            self.assertEqual(self.b.eval(probe), on, key + " back on")
        self.b.eval("WS.settings({theme: 'dark', up: '#26a69a', scaleSide: 'right'})")
        shot = self.b.eval("WS.screenshot()")
        self.assertGreater(shot["w"], 400)
        self.assertGreater(shot["h"], 300)
        self.b.eval("WS.setLayout('2')")
        self.idle()
        self.b.eval("WS.toggleMax(1)")
        self.b.pump(0.3)
        vis = self.b.eval("WS.cells().map(function(c){return c.root.offsetWidth > 0;})")
        self.assertEqual(vis, [False, True], "only the maximised chart shows")
        self.b.eval("WS.toggleMax(1)")
        self.b.pump(0.3)
        self.assertEqual(self.b.eval("WS.cells().map(function(c){return c.root.offsetWidth > 0;})"), [True, True])
        self.assertEqual(self.dbg()["cells"][0]["cap"], 300000, "two charts keep 300k bars each")
        self.b.eval("WS.setLayout('1')")
        self.idle()
        self.b.eval("WS.cells()[0].setTF('D1')")
        self.idle()
        self.b.eval("WS.loadAll()", timeout=120)
        self.idle()
        c = self.dbg()["cells"][0]
        full = self.feed.bars("EURUSD", "D1", limit=100000)
        self.assertEqual((c["bars"], c["first"], c["total"], c["moreOld"]), (len(full["t"]), full["t"][0], len(full["t"]), False))
        self.no_errors()

    def _period_bars(self, sym, tf):
        b = self.feed.bars(sym, tf, limit=100000)
        return {t: (h, l) for t, h, l in zip(b["t"], b["h"], b["l"])}, b["t"]

    def test_10_sessions_and_previous_period_levels_are_the_bars_and_causal(self):
        self.open()
        self.b.eval("WS.sessions(true)")
        self.b.wait("WS.debug().cells[0].levels.length > 0", timeout=60)
        self.idle()
        c = self.dbg()["cells"][0]
        B = self.b.eval("(function(){var B=WS.cells()[0].B; return {t:B.t, h:B.h, l:B.l};})()")
        t = np.array(B["t"])
        self.assertGreater(len(c["boxes"]), 100)
        london = [x for x in c["boxes"] if x["id"] == "london"]
        for x in c["boxes"]:
            a, b = np.searchsorted(t, x["start"]), np.searchsorted(t, x["end"])
            self.assertEqual(x["high"], max(B["h"][a:b]), x)
            self.assertEqual(x["low"], min(B["l"][a:b]), x)
        for x in london:               # 08:00 London: 07:00Z in summer time, 08:00Z in winter
            hh = pd.Timestamp(x["start"], unit="s", tz="UTC").tz_convert("Europe/London")
            self.assertEqual((hh.hour, hh.minute), (8, 0))
        d1, _ = self._period_bars("EURUSD", "D1")
        w1, _ = self._period_bars("EURUSD", "W1")
        kinds = {g["kind"] for g in c["levels"]}
        self.assertEqual(kinds, {"D1", "W1"}, "PD and PW on H1 (PM is off by default)")
        for g in c["levels"]:
            ref = (d1 if g["kind"] == "D1" else w1)[g["src"]]
            self.assertEqual((g["high"], g["low"]), ref, g)
            self.assertGreaterEqual(g["from"], g["src"] + (82800 if g["kind"] == "D1" else 6 * 86400))
        self.assertIsNone(c["levels"][-1]["to"])
        # replay: only periods complete at the cursor are read; the D1 bar forming at the cursor never is
        cur = _utc("2026-03-11 14:23")
        self.b.eval(f"WS.replayTo({cur})", timeout=120)
        self.b.wait(f"WS.debug().cells[0].levels.length && WS.cells()[0].lv.D1 && WS.cells()[0].lv.D1.cursor === {cur}", timeout=60)
        self.idle()
        c = self.dbg()["cells"][0]
        _, d1t = self._period_bars("EURUSD", "D1")
        forming = max(x for x in d1t if x <= cur)
        srcs = [g["src"] for g in c["levels"] if g["kind"] == "D1"]
        self.assertTrue(srcs and max(srcs) < forming, "the forming day is not a level")
        self.assertEqual(max(srcs), max(x for x in d1t if x < forming), "yesterday is the newest PD")
        for g in c["levels"]:
            self.assertLessEqual(g["from"], cur)
            if g["to"] is not None:
                self.assertLessEqual(g["to"], cur)
        BB = self.b.eval("(function(){var B=WS.cells()[0].B; return {t:B.t, h:B.h, l:B.l};})()")
        tt = np.array(BB["t"])
        self.assertLess(tt[-1], cur)
        for x in c["boxes"]:
            a, b = np.searchsorted(tt, x["start"]), np.searchsorted(tt, x["end"])
            self.assertEqual((x["high"], x["low"]), (max(BB["h"][a:b]), min(BB["l"][a:b])), x)
        self.b.eval("WS.replayExit()")
        self.idle()
        self.no_errors()

    def test_11_replay_scrub_slider_moves_the_cursor_causally(self):
        self.open()
        power = []
        cur = _utc("2026-02-10 09:41")
        self.b.eval(f"WS.replayTo({cur})", timeout=120)
        self.idle()
        w = self.b.eval("WS.scrubWindow()")
        self.assertLessEqual(w["from"], cur)
        self.assertGreaterEqual(w["to"], cur)
        for target in (cur + 5 * 3600, cur + 30 * 3600, cur - 7 * 3600, cur + 6 * 86400):
            target = target // 60 * 60
            self.b.eval(f"WS.scrubTo({target})", timeout=120)
            self.b.wait(f"WS.debug().replay.cursor === {target}", timeout=90)
            self.idle()
            self._check_replay(target, power)
        self.b.eval("WS.replayExit()")
        self.idle()
        self.no_errors()

    def test_12_practice_trade_is_walked_on_m1_with_pricedata_costs(self):
        self.open()
        cur = _utc("2026-02-12 13:07")
        self.b.eval(f"WS.replayTo({cur})", timeout=120)
        self.idle()
        self.b.wait("WS.debug().cells[0].bars > 0", timeout=60)
        oid = self.b.eval("WS.placeOrder({side: 1, type: 'market', slPips: 8, tpPips: 16})")
        self.assertEqual(oid, 1)
        self.b.eval("document.getElementById('rpUnit').value = '3600'")
        for _ in range(48):
            self.b.eval("WS.replayStep()", timeout=120)
            self.idle()
            if self.dbg()["practice"]["orders"][0]["status"] == "closed":
                break
        d = self.dbg()
        od = d["practice"]["orders"][0]
        self.assertEqual(od["status"], "closed")
        self.assertEqual(d["practice"]["at"], d["replay"]["cursor"], "walked to the cursor")
        # independent re-walk on priceData M1 (BID) with priceData costs
        cost = self.feed.costs("EURUSD")
        pip, sp = cost["pip"], cost["spread_pip"] * cost["pip"]
        fr, u = _m1("EURUSD")
        i = int(np.searchsorted(u, cur))
        self.assertEqual(u[i], cur, "the order acts from the M1 bar opening at the cursor")
        O, H, Lo = fr["Open"].to_numpy(), fr["High"].to_numpy(), fr["Low"].to_numpy()
        fill = O[i] + sp
        sl, tp = fill - 8 * pip, fill + 16 * pip
        self.assertAlmostEqual(od["fill"]["price"], fill, places=9)
        self.assertEqual(od["fill"]["t"], cur)
        j, ex, why = i, None, None
        while ex is None:
            if Lo[j] <= sl:                     # the stop first when both are inside one bar
                ex, why = (min(sl, O[j]) if j > i else sl), "stop"
            elif H[j] >= tp:
                ex, why = (max(tp, O[j]) if j > i else tp), "target"
            else:
                j += 1
        self.assertEqual(od["exit"]["t"], int(u[j]))
        self.assertAlmostEqual(od["exit"]["price"], ex, places=9)
        mkt = 1 + (1 if why == "stop" else 0)
        comm = cost["commission_line"][0] + cost["commission_line"][1] * fill
        net = ((ex - fill) / pip - comm - mkt * cost["slippage_pip_per_fill"]) / 8
        self.assertAlmostEqual(od["netR"], net, places=9)
        self.assertIn(od["exit"]["reason"], ("stop", "target"))
        # back in time: the session is saved and a new one starts (a trade cannot be taken twice)
        self.b.eval(f"WS.replayTo({cur - 3600})", timeout=120)
        self.idle()
        self.assertEqual(self.dbg()["practice"]["orders"], [])
        saved = list((self.ws / "practice").glob("*.json"))
        self.assertEqual(len(saved), 1)
        doc = json.loads(saved[0].read_text(encoding="utf-8"))
        self.assertEqual(doc["stats"]["n"], 1)
        self.assertAlmostEqual(doc["stats"]["net_r"], net, places=9)
        self.b.eval("WS.replayExit()")
        self.idle()
        self.no_errors()

    def test_13_alerts_from_the_page_lines_events_and_drawing_link(self):
        (self.ws / "drawings" / "EURUSD.json").unlink(missing_ok=True)
        self.open()
        self.b.eval("document.getElementById('btnAlert').click()")
        self.b.wait("document.getElementById('aGo')", timeout=10)
        self.b.eval("(function(){document.getElementById('aCond').value='cross_up'; document.getElementById('aPrice').value='9.5';"
                    "document.getElementById('aGo').click();})()")
        self.b.wait("WS.debug().alerts.length === 1 && WS.debug().cells[0].alertLines === 1", timeout=20)
        a = self.dbg()["alerts"][0]
        self.assertEqual((a["symbol"], a["cond"], a["status"]), ("EURUSD", "cross_up", "active"))
        # an alert armed in the past (a test only: the page arms from now) fires on the engine's next check and the
        # page shows it within its 4-second poll
        fr, u = _m1("EURUSD")
        since = int(u[-2000])
        lvl = float(fr["High"].to_numpy()[-2000:].max()) - 0.0001
        body = json.dumps({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level", "price": lvl}, "since": since,
                           "channels": ["app"]})
        self.b.eval("fetch('/api/alerts', {method:'POST', headers:{'Content-Type':'application/json'}, body:%s})"
                    ".then(function(r){return r.json();})" % json.dumps(body))
        self.b.eval("fetch('/api/alerts/check', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'})"
                    ".then(function(r){return r.json();})")
        self.b.wait("WS.debug().alertEvents >= 1", timeout=20)
        self.assertIn("🔔", self.b.eval("document.getElementById('stMsg').textContent"))
        # a trend-line alert follows its drawing when the drawing moves
        t2 = int(u[-1]) // 60 * 60
        self.b.eval("(function(t1,t2){var c=WS.cells()[0], off=WS.debug().off; c.dm.add({kind:'trend-line', points:[{time:t1+off, price:1.0}, {time:t2+off, price:1.2}]});"
                    "return c.flushDrawings(true);})(%d,%d)" % (t2 - 40 * 3600, t2), timeout=30)
        did = self.b.eval("WS.cells()[0].exportDrawings().filter(function(d){return d.kind==='trend-line';})[0].id")
        body = json.dumps({"symbol": "EURUSD", "cond": "cross", "drawing_id": did, "channels": ["app"]})
        self.b.eval("fetch('/api/alerts', {method:'POST', headers:{'Content-Type':'application/json'}, body:%s}).then(function(){return WS.refreshAlerts();})" % json.dumps(body), timeout=30)
        self.b.wait("WS.debug().cells[0].alertShapes.length === 1", timeout=20)
        self.b.eval("(function(){var c=WS.cells()[0], d=c.dm.drawings().filter(function(x){return x.kind==='trend-line';})[0];"
                    "var p=d.points.map(function(q){return {time:q.time, price:q.price+0.05};}); c.dm.update(Object.assign({}, d, {points:p}));"
                    "return c.flushDrawings(true);})()", timeout=30)
        geo = None
        for _ in range(50):
            self.b.pump(0.2)
            al = [x for x in json.loads(self.b.eval("fetch('/api/alerts').then(function(r){return r.text();})"))["alerts"]
                  if (x.get("drawing") or {}).get("id") == did]
            geo = al[0]["geom"] if al else None
            if geo and abs(geo["p1"] - 1.05) < 1e-9:
                break
        self.assertAlmostEqual(geo["p1"], 1.05, places=9)
        self.assertAlmostEqual(geo["p2"], 1.25, places=9)
        self.no_errors()

    def test_14_drawings_conflict_banner_and_merge(self):
        (self.ws / "drawings" / "EURUSD.json").unlink(missing_ok=True)
        self.open()
        t = self.dbg()["cells"][0]["last"]
        add = ("(function(t, p){var c=WS.cells()[0], off=WS.debug().off; c.dm.add({kind:'horizontal-line', points:[{time:t+off, price:p}]});"
               "return c.flushDrawings(true);})(%d, %s)")
        self.b.eval(add % (t, "1.05"), timeout=30)
        rev = self.dbg()["cells"][0]["rev"]
        self.assertTrue(rev and rev != "0")
        # another window / script saves first
        theirs = json.loads((self.ws / "drawings" / "EURUSD.json").read_text(encoding="utf-8"))
        theirs = theirs["drawings"] if isinstance(theirs, dict) else theirs
        other = dict(theirs[0], id="other-1", points=[{"time": t, "price": 1.07}])
        r = self.b.eval("fetch('/api/drawings/EURUSD', {method:'PUT', headers:{'Content-Type':'application/json'}, body:%s})"
                        ".then(function(r){return r.status;})" % json.dumps(json.dumps({"drawings": theirs + [other], "base": rev})))
        self.assertEqual(r, 200)
        self.b.eval(add % (t, "1.06"), timeout=30)
        self.b.wait("WS.debug().cells[0].conflict", timeout=10)
        self.assertFalse(self.b.eval("WS.cells()[0].banner.classList.contains('hide')"))
        self.b.eval("WS.cells()[0].banner.querySelector('[data-a=merge]').click()")
        self.b.wait("!WS.debug().cells[0].conflict", timeout=10)
        self.idle()
        self.b.pump(0.5)
        saved = json.loads((self.ws / "drawings" / "EURUSD.json").read_text(encoding="utf-8"))
        saved = saved["drawings"] if isinstance(saved, dict) else saved
        prices = sorted(round(d["points"][0]["price"], 5) for d in saved)
        self.assertEqual(prices, [1.05, 1.06, 1.07], "both sides kept")
        self.assertEqual(self.dbg()["cells"][0]["drawings"], 3)
        # presence: another window editing this symbol shows a notice
        self.b.eval("new BroadcastChannel('chartlab-ws').postMessage({type:'editing', symbol:'EURUSD', win:'w9'})")
        self.b.wait("!WS.cells()[0].presence.classList.contains('hide')", timeout=5)
        # the refused save is the browser's own 409 log line; nothing else may be logged
        self.assertEqual([e for e in self.b.errors if " 409 " not in e and "409 (Conflict)" not in e], [], "page errors")


if __name__ == "__main__":
    unittest.main()
