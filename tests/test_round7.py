"""Round 7 (owner 2026-12-10, docs/ROUND7_PLAN.md), Phase 1: the top bar, Settings, the side panel, the timeframe switch.

* F1: Candles and Line are icons on the top bar, every type is in its ▾ menu, a menu type lights the ▾ button;
* F2 / F3: no Lin / Log / % and no MYT / UTC on the top bar; both are in Settings (every chart of the window), the scale
  also in the chart's right-click menu; Linear and MYT stay the defaults; saved and restored;
* B1: the side panel's left edge drags its width (200 px .. 60 % of the window), double-click gives 260 px back, the
  width survives a reload and the chart takes the room;
* B2: the data notes are asked only for the timeframe still shown, 1 s after it settles (control: with no delay every
  passing timeframe asks); the notes check is kept on disk and found again by a new feed (a restart), not when its
  source key differs; a frame being built no longer holds up a request for another, cached frame (control: the same
  frame is still built once); request timings and the slow log; the stall monitor reports a planted 0.7 s stall that
  holds Python's lock (control: none in a quiet second); the centred loading label; the switch records.

Headless Edge on priceData's real bars, a temp workspace, a free port: never the owner's port or workspace.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, pd  # noqa: E402

from chartlab import timing  # noqa: E402

if pd is not None:
    from chartlab import feeds, server  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402


class TimingsTest(unittest.TestCase):
    """``timing.Timings`` and ``SlowLog`` with a fake clock."""

    def test_paths_median_max_and_slow_log(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_timing_"))
        try:
            now = [0.0]
            t = timing.Timings(timing.SlowLog(tmp / "logs" / "slow.jsonl"), clock=lambda: now[0])
            for dt in (0.010, 0.020, 0.030, 1.5):
                t.begin("/api/bars", "symbol=EURUSD&tf=H1")
                now[0] += dt
                t.end()
            t.begin("/api/stream")
            t.forget()                                   # the push stream is never timed
            self.assertIsNone(t.end())
            info = t.info()
            self.assertEqual(info["paths"]["/api/bars"]["n"], 4)
            self.assertAlmostEqual(info["paths"]["/api/bars"]["median_ms"], 25.0, places=3)
            self.assertAlmostEqual(info["paths"]["/api/bars"]["max_ms"], 1500.0, places=3)
            self.assertNotIn("/api/stream", info["paths"])
            self.assertEqual(info["slow"], 1)
            lines = (tmp / "logs" / "slow.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            rec = json.loads(lines[0])
            self.assertEqual((rec["kind"], rec["path"], rec["ms"]), ("slow request", "/api/bars", 1500.0))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class StallMonitorTest(unittest.TestCase):
    """A call that holds Python's lock (the GIL) stalls every thread: the heartbeat wakes late and says where."""

    def busy_call(self):
        sum(range(3 * 10 ** 7))                          # ~0.7 s in C without releasing the GIL

    def test_quiet_second_has_no_stall(self):
        mon = timing.StallMonitor(threshold=0.3)
        try:
            time.sleep(1.0)
            self.assertEqual(mon.count, 0, mon.info())
        finally:
            mon.stop()

    def test_planted_stall_is_reported_with_its_thread(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_stall_"))
        log = timing.SlowLog(tmp / "slow.jsonl")
        mon = timing.StallMonitor(timing.Timings(log), log, threshold=0.3)
        try:
            time.sleep(0.3)
            th = threading.Thread(target=self.busy_call, name="planted-stall")
            th.start()
            th.join()
            time.sleep(0.3)
            self.assertGreaterEqual(mon.count, 1, mon.info())
            self.assertGreater(mon.worst, 0.3)
            rec = json.loads((tmp / "slow.jsonl").read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(rec["kind"], "stall")
            self.assertGreater(rec["ms"], 300)
            where = json.dumps(rec["threads"])
            self.assertIn("test_round7.py", where, "the stalling thread's line is recorded")
        finally:
            mon.stop()
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class FeedRound7Test(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_feed7_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_notes_kept_on_disk_and_found_after_a_restart(self):
        cache = self.tmp / "frames"
        f1 = feeds.PriceDataFeed(cache_dir=cache)
        t0 = time.perf_counter()
        n1 = f1.notes("EURUSD", "H4")
        cold = time.perf_counter() - t0
        p = cache / "EURUSD_H4_clean.notes.json"
        self.assertTrue(p.exists())
        f2 = feeds.PriceDataFeed(cache_dir=cache)             # a new server process, the same workspace
        f2.frame("EURUSD", "H4")
        calls = []
        orig = feeds.pricedata.check_vs_m1
        feeds.pricedata.check_vs_m1 = lambda *a, **k: calls.append(1) or orig(*a, **k)
        try:
            t0 = time.perf_counter()
            n2 = f2.notes("EURUSD", "H4")
            warm = time.perf_counter() - t0
            self.assertEqual(n2, n1)
            self.assertEqual(calls, [], "the check did not run again")
            print(f"\n  notes EURUSD H4: computed {cold * 1000:.0f} ms, from disk {warm * 1000:.1f} ms")
            # control: a cache made from other source files (planted key) is not used
            doc = json.loads(p.read_text(encoding="utf-8"))
            doc["key"][1][1] += 1
            p.write_text(json.dumps(doc), encoding="utf-8")
            f3 = feeds.PriceDataFeed(cache_dir=cache)
            self.assertEqual(f3.notes("EURUSD", "H4"), n1)
            self.assertEqual(len(calls), 1, "a foreign key is a miss: the check ran")
            self.assertEqual(json.loads(p.read_text(encoding="utf-8"))["key"], f3._notes_key(("EURUSD", "H4", False),
                                                                                             f3.frame("EURUSD", "H4").stamp))
        finally:
            feeds.pricedata.check_vs_m1 = orig

    def test_a_frame_being_built_does_not_hold_up_another(self):
        fd = feeds.PriceDataFeed()
        fd.frame("EURUSD", "D1")                              # cached
        orig = fd._load
        loads = []

        def slow_load(symbol, tf, pre):
            loads.append((symbol, tf))
            if tf == "H4":
                time.sleep(1.0)
            return orig(symbol, tf, pre)
        fd._load = slow_load
        done = {}

        def build(name):
            t0 = time.perf_counter()
            fd.frame("EURUSD", "H4")
            done[name] = time.perf_counter() - t0
        a = threading.Thread(target=build, args=("a",))
        b = threading.Thread(target=build, args=("b",))
        a.start()
        time.sleep(0.15)
        b.start()                                            # the SAME frame: waits, then finds it built
        t0 = time.perf_counter()
        fd.frame("EURUSD", "D1")                             # another, cached frame: at once
        other = time.perf_counter() - t0
        a.join()
        b.join()
        self.assertLess(other, 0.2, f"a cached frame waited {other:.2f} s behind another frame's build")
        self.assertEqual(loads.count(("EURUSD", "H4")), 1, "the frame was built once")
        self.assertGreater(done["b"], 0.6, "the second request for the same frame waited for the build")


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and Microsoft Edge")
class Round7PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r7_"))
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

    def open_page(self, win, tf="H1", symbol="EURUSD", extra=""):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}" + (f"&symbol={symbol}&tf={tf}" if symbol else "") + extra)
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def reload(self, win):
        self.b.eval("WS.flushAll()")
        time.sleep(1.0)
        self.open_page(win, symbol=None)

    def d(self):
        return self.b.eval("WS.debug()")

    def no_errors(self):
        self.assertEqual(self.b.errors, [], "page errors")

    # ---------------------------------------------------------------- F1-F3
    def test_top_bar_chart_types(self):
        self.open_page("r7types")
        top = self.d()["top"]
        self.assertEqual(top["styles"], ["candles", "line"])
        self.assertFalse(top["scaleSeg"], "no Lin / Log / % on the top bar")
        self.assertFalse(top["tzSeg"], "no MYT / UTC on the top bar")
        self.assertFalse(top["more"])
        self.b.eval("document.querySelector('#styleSeg button[data-style=line]').click()")
        self.b.eval("WS.idle()", timeout=30)
        self.assertEqual(self.d()["cells"][0]["style"], "line")
        self.b.eval("document.getElementById('styleMore').click()")
        menu = self.b.eval("Array.prototype.map.call(document.querySelectorAll('#pop .it.sty'), function(e){return e.dataset.style;})")
        self.assertEqual(menu, ["candles", "bars", "hollow", "heikin", "line", "area"])
        self.b.eval("document.querySelector('#pop .it.sty[data-style=area]').click()")
        self.b.eval("WS.idle()", timeout=30)
        d = self.d()
        self.assertEqual(d["cells"][0]["style"], "area")
        self.assertTrue(d["top"]["more"], "a menu type lights the ▾ button")
        self.assertIn("<svg", self.b.eval("document.getElementById('styleMore').innerHTML"))
        self.reload("r7types")
        self.assertEqual(self.d()["cells"][0]["style"], "area", "saved")
        self.assertTrue(self.d()["top"]["more"])
        self.b.eval("document.querySelector('#styleSeg button[data-style=candles]').click()")
        self.b.eval("WS.idle()", timeout=30)
        self.assertEqual(self.d()["cells"][0]["style"], "candles")
        self.assertFalse(self.d()["top"]["more"])
        self.no_errors()

    def test_scale_and_time_zone_in_settings(self):
        self.open_page("r7set")
        d = self.d()
        self.assertEqual((d["tz"], d["off"], d["cells"][0]["scale"]), ("MYT", 8 * 3600, 0), "the defaults")
        self.b.eval("WS.setLayout('2')")
        self.b.eval("WS.idle()", timeout=90)
        self.b.eval("WS.settingsModal()")
        self.assertEqual(self.b.eval("document.getElementById('sTz').value"), "MYT")
        self.assertEqual(self.b.eval("document.getElementById('sScale').value"), "0")
        self.b.eval("document.getElementById('sTz').value='UTC'; document.getElementById('sScale').value='1';"
                    "document.getElementById('sOk').click()")
        self.b.eval("WS.idle()", timeout=30)
        d = self.d()
        self.assertEqual((d["tz"], d["off"]), ("UTC", 0))
        self.assertEqual([c["scale"] for c in d["cells"]], [1, 1], "every chart of the window")
        modes = self.b.eval("WS.cells().map(function(c){return c.series.priceScale().options().mode;})")
        self.assertEqual(modes, [1, 1])
        self.reload("r7set")
        d = self.d()
        self.assertEqual((d["tz"], [c["scale"] for c in d["cells"]]), ("UTC", [1, 1]), "saved")
        # the chart menu's scale row
        self.b.eval("WS.chartMenuAt(300, 200)")
        self.assertEqual(self.b.eval("document.querySelector('#pop .scalerow button.on').dataset.scale"), "1")
        self.b.eval("document.querySelector('#pop .scalerow button[data-scale=\"2\"]').click()")
        self.assertEqual([c["scale"] for c in self.d()["cells"]], [2, 2])
        # Reset to defaults: Linear and MYT
        self.b.eval("WS.settingsModal(); document.getElementById('sReset').click()")
        self.b.eval("WS.idle()", timeout=30)
        d = self.d()
        self.assertEqual((d["tz"], [c["scale"] for c in d["cells"]]), ("MYT", [0, 0]))
        self.no_errors()

    # ---------------------------------------------------------------- B1
    def grip_drag(self, dx):
        r = self.b.eval("(function(){var r=document.getElementById('side').getBoundingClientRect(); return [r.left, r.top + 200];})()")
        x, y = r
        self.b.mouse("mouseMoved", x, y)
        self.b.mouse("mousePressed", x, y, button="left", buttons=1, clickCount=1)
        for k in range(1, 6):
            self.b.mouse("mouseMoved", x + dx * k / 5, y, button="left", buttons=1)
        self.b.mouse("mouseReleased", x + dx, y, button="left", buttons=0, clickCount=1)
        time.sleep(0.3)

    def test_side_panel_resizes(self):
        self.open_page("r7side")
        d = self.d()
        self.assertEqual(d["sideW"], 260)
        ch0 = self.b.eval("WS.cells()[0].chEl.getBoundingClientRect().width")
        self.grip_drag(-180)
        self.assertEqual(self.d()["sideW"], 440)
        time.sleep(0.3)
        ch1 = self.b.eval("WS.cells()[0].chEl.getBoundingClientRect().width")
        self.assertAlmostEqual(ch0 - ch1, 180, delta=3, msg="the chart gave the room")
        self.reload("r7side")
        self.assertEqual(self.d()["sideW"], 440, "saved with the layout")
        self.grip_drag(-2000)
        self.assertEqual(self.d()["sideW"], round(1400 * 0.6), "at most 60 % of the window")
        self.grip_drag(3000)
        self.assertEqual(self.d()["sideW"], 200, "at least 200 px")
        self.b.eval("document.getElementById('sideGrip').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
        self.assertEqual(self.d()["sideW"], 260, "double-click: the default")
        self.no_errors()

    # ---------------------------------------------------------------- B2
    def test_notes_asked_only_for_the_timeframe_shown(self):
        self.open_page("r7notes", tf="H1")
        time.sleep(1.5)
        base = len(self.d()["notesAsked"])
        for tf in ("H4", "D1", "M30", "M15"):
            self.b.eval(f"WS.desk().pickTF('{tf}')")
            self.b.wait(f"WS.debug().cells[0].tf === '{tf}' && WS.debug().cells[0].busy <= 0", timeout=60)
        time.sleep(1.8)
        asked = self.d()["notesAsked"][base:]
        self.assertEqual(asked, ["EURUSD M15"], "only the timeframe still shown")
        self.b.wait("WS.debug().cells[0].notesKey === 'EURUSD M15'", timeout=20)   # the check: up to ~2 s cold
        sw = self.d()["switches"][-1]
        self.assertEqual((sw["symbol"], sw["tf"]), ("EURUSD", "M15"))
        self.assertGreaterEqual(sw["total_ms"], sw["request_ms"])
        # control: with no delay every timeframe passed through asks (the old behaviour)
        self.b.eval("WS.notesDelay(0)")
        base = len(self.d()["notesAsked"])
        for tf in ("H4", "D1", "M15"):
            self.b.eval(f"WS.desk().pickTF('{tf}')")
            self.b.wait(f"WS.debug().cells[0].tf === '{tf}' && WS.debug().cells[0].busy <= 0", timeout=60)
            time.sleep(0.1)
        time.sleep(0.5)
        self.assertEqual(self.d()["notesAsked"][base:], ["EURUSD H4", "EURUSD D1", "EURUSD M15"])
        self.b.eval("WS.notesDelay(1000)")
        self.no_errors()

    def test_loading_label(self):
        self.open_page("r7busy")
        self.b.eval("WS.cells()[0].setBusy(true, 'Loading EURUSD H4…')")
        self.assertIsNone(self.d()["cells"][0]["busyText"], "nothing before 150 ms (no flicker)")
        time.sleep(0.4)
        self.assertEqual(self.d()["cells"][0]["busyText"], "Loading EURUSD H4…")
        self.assertTrue(self.b.eval("WS.cells()[0].busyEl.classList.contains('center')"))
        self.b.eval("WS.cells()[0].setBusy(false)")
        self.assertIsNone(self.d()["cells"][0]["busyText"])
        self.b.eval("WS.cells()[0].setBusy(true, '')")                # a page of older bars: the corner text
        time.sleep(0.4)
        self.assertEqual(self.d()["cells"][0]["busyText"], "loading…")
        self.assertFalse(self.b.eval("WS.cells()[0].busyEl.classList.contains('center')"))
        self.b.eval("WS.cells()[0].setBusy(false)")
        self.no_errors()

    def test_info_reports_timings(self):
        self.open_page("r7info")
        info = self.b.eval("fetch('/api/info').then(function(r){return r.json();})", timeout=10)
        t = info["timing"]
        self.assertIn("/api/bars", t["paths"])
        self.assertGreaterEqual(t["paths"]["/api/bars"]["n"], 1)
        self.assertIsNotNone(t["stalls"])
        self.assertIn("count", t["stalls"])


if __name__ == "__main__":
    unittest.main()
