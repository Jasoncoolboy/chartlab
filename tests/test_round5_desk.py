"""Round 5, Phase 3 (owner 2026-12-07, docs/ROUND5_PLAN.md §3.3): the desk, on the page.

* timeframes typed on a chart (a digit opens the box: "9", "0", Enter -> M90), the bars on the page equal the feed's
  frame of that timeframe, recent custom timeframes;
* 3M / 6M / 1Y / 2Y / 3Y: MN3 on the page equals the feed's MN3 bar for bar (built from priceData MN);
* favourite timeframes on the top bar (a star adds / removes one; they survive a reload);
* symbol search as you type (a letter on a chart opens it, arrows, Enter);
* the date-range bar (3M -> H1 over the last 92 days; 1D -> M1; All -> from the first clean bar);
* the countdown to the bar's close (live charts only; none on a chart that is not live);
* the data window: the bar under the crosshair and every indicator value, equal to the chart's own arrays;
* Focus mode: Shift+F hides everything but the charts, which take the room; Esc leaves; no full screen unless asked.

Headless Edge on priceData's real bars, a temp workspace, a free port: never the owner's port or workspace.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, pd  # noqa: E402

if pd is not None:
    import numpy as np
    from chartlab import feeds, server  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402

SHIFT = 8


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and Microsoft Edge")
class DeskPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_desk_"))
        cls.feed = feeds.PriceDataFeed()
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False, feed=cls.feed)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1400, height=820, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open_page(self, win, tf="H1", symbol="EURUSD"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol={symbol}&tf={tf}")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def wait_tf(self, tf):
        self.b.wait(f"WS.debug().cells[0].tf === '{tf}' && WS.debug().cells[0].bars > 0 && WS.debug().cells[0].busy <= 0",
                    timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def page_bars(self):
        return self.b.eval("(function(){var B=WS.cells()[0].B; return {t:B.t,o:B.o,h:B.h,l:B.l,c:B.c};})()")

    def assert_bars_equal_feed(self, symbol, tf):
        got, fr = self.page_bars(), self.feed.frame(symbol, tf)
        i = np.searchsorted(fr.t, got["t"][0])
        n = len(got["t"])
        self.assertGreater(n, 0)
        np.testing.assert_array_equal(np.asarray(got["t"]), fr.t[i:i + n])
        for k, a in (("o", fr.o), ("h", fr.h), ("l", fr.l), ("c", fr.c)):
            np.testing.assert_array_equal(np.asarray(got[k], dtype=np.float64), a[i:i + n], err_msg=f"{tf} {k}")

    def type_keys(self, text):
        for ch in text:
            code = ("Digit" + ch) if ch.isdigit() else ("Key" + ch.upper()) if ch.isalpha() else None
            self.b.key(ch, code, text=ch)
            self.b.pump(0.05)

    def click_chart(self):
        r = self.b.eval("(function(){var r=WS.cells()[0].root.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2};})()")
        self.b.mouse("mousePressed", r["x"], r["y"], button="left", clickCount=1)
        self.b.mouse("mouseReleased", r["x"], r["y"], button="left", clickCount=1)
        self.b.pump(0.2)

    # ------------------------------------------------------------------ timeframes
    def test_typed_timeframe_on_a_chart(self):
        self.open_page("dk_tf")
        self.click_chart()
        self.type_keys("9")
        self.b.wait("document.getElementById('tfIn') && document.activeElement === document.getElementById('tfIn')", timeout=10)
        self.type_keys("0")
        self.b.wait("document.getElementById('tfHits').innerText.indexOf('M90') >= 0", timeout=10)
        self.assertIn("90 minutes", self.b.eval("document.getElementById('tfHits').innerText"))
        self.b.key("Enter", "Enter", text="\r")
        self.wait_tf("M90")
        self.assert_bars_equal_feed("EURUSD", "M90")
        d = self.b.eval("WS.debug().desk")
        self.assertEqual(d["tfRecent"][0], "M90")
        self.assertIn("M90", d["tfBar"])                       # the current one is shown, not a favourite
        self.assertIn("built from M1", self.b.eval("WS.cells()[0].legend.innerText"))
        # a timeframe the symbol cannot have is refused in the box
        self.b.eval("WS.desk().tfMenu(document.getElementById('tfMore'), '30h')")
        self.b.pump(0.3)
        self.assertIn("not a timeframe", self.b.eval("document.getElementById('tfHits').innerText"))
        self.assertEqual(self.b.eval("WS.desk().shortNote('M7')"), " · the last bar of each day is 5 minutes")
        self.assertEqual(self.b.eval("WS.desk().shortNote('H5')"), " · the last bar of each day is 4 hours")
        self.assertEqual(self.b.eval("WS.desk().shortNote('M90')"), "")
        self.assertEqual(self.b.errors, [])

    def test_quarter_half_and_years_equal_the_feed(self):
        self.open_page("dk_mn3", tf="MN3")
        self.assert_bars_equal_feed("EURUSD", "MN3")
        self.assertIn("built from MN", self.b.eval("WS.cells()[0].legend.innerText"))
        for tf in ("MN6", "Y1", "Y2", "Y3", "D2", "W2"):
            with self.subTest(tf=tf):
                self.b.eval(f"WS.desk().pickTF('{tf}')")
                self.wait_tf(tf)
                self.assert_bars_equal_feed("EURUSD", tf)
        self.assertEqual(self.b.errors, [])

    def test_favourite_timeframes_on_the_top_bar_survive_a_reload(self):
        self.open_page("dk_fav")
        self.assertEqual(self.b.eval("WS.debug().desk.tfBar"), ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"])
        self.b.eval("WS.desk().tfMenu(document.getElementById('tfMore'))")
        self.b.pump(0.3)
        self.b.eval("document.querySelector(\"#pop a[data-fav='H2']\").click()")
        self.b.eval("document.querySelector(\"#pop a[data-fav='M1']\").click()")
        self.b.eval("document.querySelector(\"#pop a[data-fav='MN3']\").click()")
        bar = self.b.eval("WS.debug().desk.tfBar")
        self.assertEqual(bar, ["M5", "M15", "M30", "H1", "H2", "H4", "D1", "W1", "MN3"])
        self.b.wait("WS.debug().save.badge.indexOf('Saved') >= 0", timeout=20)
        self.b.eval("WS.flushAll()")
        self.b.pump(1.0)
        self.open_page("dk_fav")
        self.assertEqual(self.b.eval("WS.debug().desk.tfBar"), bar)
        self.b.eval("document.querySelector(\"#tfQuick button[data-tf='MN3']\").click()")
        self.wait_tf("MN3")
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ symbol search
    def test_symbol_search_as_you_type(self):
        self.open_page("dk_sym")
        self.click_chart()
        self.type_keys("g")
        self.b.wait("document.activeElement === document.getElementById('symIn') && "
                    "!document.getElementById('symDrop').classList.contains('hide')", timeout=10)
        self.type_keys("bp")
        hits = self.b.eval("Array.prototype.map.call(document.querySelectorAll('#symDrop .hit[data-s]'), function (h) { return h.dataset.s; })")
        self.assertEqual(hits[0], "GBPUSD")
        self.assertTrue(all("GBP" in h for h in hits))
        self.assertIn("EURGBP", hits)
        self.b.key("ArrowDown", "ArrowDown")
        self.b.key("Enter", "Enter", text="\r")
        self.b.wait(f"WS.debug().cells[0].symbol === '{hits[1]}' && WS.debug().cells[0].bars > 0", timeout=60)
        self.assertEqual(self.b.eval("WS.debug().desk.symRecent")[0], hits[1])
        self.assertTrue(self.b.eval("document.getElementById('symDrop').classList.contains('hide')"))
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ date range
    def test_date_range_bar(self):
        self.open_page("dk_rng", tf="D1")
        last = self.b.eval("WS.debug().cells[0].last")
        self.b.eval("document.querySelector(\"#rangeBar button[data-r='3M']\").click()")
        self.wait_tf("H1")
        self.b.pump(0.5)
        v = self.b.eval("WS.debug().cells[0].visible")
        h1_last = self.b.eval("WS.debug().cells[0].last")
        self.assertLess(abs(v["from"] - (last - 92 * 86400)), 3 * 86400)
        self.assertGreaterEqual(v["to"], h1_last - 3600)
        self.assert_bars_equal_feed("EURUSD", "H1")
        self.b.eval("document.querySelector(\"#rangeBar button[data-r='1D']\").click()")
        self.wait_tf("M1")
        self.b.eval("document.querySelector(\"#rangeBar button[data-r='All']\").click()")
        self.wait_tf("W1")
        self.b.pump(0.5)
        first = self.b.eval("WS.debug().cells[0].first")
        clean_from = self.feed.symbol_info("EURUSD")["clean_from"]
        self.assertLessEqual(abs(first - clean_from), 7 * 86400)
        self.assertLessEqual(self.b.eval("WS.debug().cells[0].visible.from"), first + 7 * 86400)
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ countdown
    def test_countdown_only_on_a_live_chart(self):
        self.open_page("dk_cd")
        last = self.b.eval("WS.debug().cells[0].last")
        self.assertIsNone(self.b.eval(f"WS.desk().countdown({last + 100})"))      # not live: no countdown
        self.assertTrue(self.b.eval("document.getElementById('stCount').classList.contains('hide')"))
        self.b.eval("WS.cells()[0].isLive = function () { return true; }")           # as the live layer would
        cd = self.b.eval(f"WS.desk().countdown({last + 100})")
        self.assertEqual((cd["tf"], cd["left"], cd["text"]), ("H1", 3500, "58:20"))
        self.assertFalse(self.b.eval("document.getElementById('stCount').classList.contains('hide')"))
        self.assertIn("58:20", self.b.eval("document.getElementById('stCount').textContent"))
        lab = self.b.eval("(function(){var c=WS.cells()[0], e=c.cdEl, n=c.B.t.length; return {txt: e.textContent, hide: e.classList.contains('hide'),"
                          " top: parseFloat(e.style.top), y: c.series.priceToCoordinate(c.B.c[n-1]), w: e.getBoundingClientRect().width,"
                          " right: c.root.getBoundingClientRect().right - e.getBoundingClientRect().right};})()")
        self.assertEqual((lab["txt"], lab["hide"]), ("58:20", False))          # on the price axis, under the last price
        self.assertAlmostEqual(lab["top"], round(lab["y"] + 10), delta=1)
        self.assertGreater(lab["w"], 30)
        self.assertLess(abs(lab["right"]), 2)
        self.assertIsNone(self.b.eval(f"WS.desk().countdown({last + 3700})"))      # past its close: none
        self.assertTrue(self.b.eval("WS.cells()[0].cdEl.classList.contains('hide')"))
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ data window
    def test_data_window_follows_the_crosshair(self):
        self.open_page("dk_dw")
        self.b.eval("WS.addIndicator('RSI', {length: 14})")
        self.b.eval("WS.idle()", timeout=60)
        self.b.eval("document.querySelector('#side .tab[data-side=data]').click()")
        self.b.pump(0.3)
        n = self.b.eval("WS.cells()[0].B.t.length")
        txt = self.b.eval("WS.debug().desk.data")
        self.assertIn(f"{n:,} of {n:,} loaded", txt)                    # the newest bar while the cursor is away
        r = self.b.eval("(function(){var c=WS.cells()[0], ts=c.chart.timeScale(), i=c.B.t.length-40;"
                        "var x=ts.timeToCoordinate(c.B.t[i]+WS.debug().off), rr=c.root.getBoundingClientRect();"
                        "return {x: rr.left + x, y: rr.top + rr.height * 0.3, i: i};})()")
        self.b.mouse("mouseMoved", r["x"], r["y"])
        self.b.pump(0.4)
        want = self.b.eval("(function(i){var c=WS.cells()[0], B=c.B, d=" + str(5) + ";"
                           "var rsi=c.indSeries.filter(function(o){return o.ind.id==='RSI';})[0].outs[0].values[i];"
                           "return {o:B.o[i].toFixed(d), h:B.h[i].toFixed(d), l:B.l[i].toFixed(d), c:B.c[i].toFixed(d),"
                           " rsi: rsi.toFixed(2), bar: (i+1).toLocaleString()};})(" + str(r["i"]) + ")")
        txt = self.b.eval("WS.debug().desk.data")
        for k in ("o", "h", "l", "c", "rsi"):
            self.assertIn(want[k], txt, k)
        self.assertIn(want["bar"] + " of", txt)
        self.assertIn("RSI 14", txt)
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ replay on long bars
    def test_replay_forming_quarter_and_year_are_whole_bars(self):
        self.open_page("dk_rp", tf="MN3")
        fr1 = self.feed.frame("EURUSD", "M1")
        cur = int(fr1.t[-60 * 24 * 60]) // 60 * 60                         # about three months back: mid-quarter
        for tf in ("MN3", "Y1"):
            with self.subTest(tf=tf):
                self.b.eval(f"WS.desk().pickTF('{tf}')")
                self.wait_tf(tf)
                self.b.eval(f"WS.replayTo({cur})", timeout=120)
                self.b.wait("WS.debug().replay && WS.debug().cells[0].busy <= 0", timeout=120)
                self.b.eval("WS.idle()", timeout=60)
                bar = self.b.eval("WS.debug().cells[0].lastBar")
                i, j = np.searchsorted(fr1.t, bar["t"]), np.searchsorted(fr1.t, cur)
                self.assertGreater(j - i, 40 * 1440 * 0.6, "the bar began long before the replay buffer")
                want = (float(fr1.o[i]), float(fr1.h[i:j].max()), float(fr1.l[i:j].min()), float(fr1.c[j - 1]))
                self.assertEqual((bar["o"], bar["h"], bar["l"], bar["c"]), want)
                # the control: the same fold without the head is a truncated bar
                short = self.b.eval("(function(){var c=WS.cells()[0], f=c.fold, b=f.buf, m=b.m, bins=b.bins['" + tf + "'];"
                                    "var g=new CLCore.Folder(m, bins, null), last=null;"
                                    "for (var i=0;i<m.t.length && m.t[i] < " + str(cur) + ";i++) last=g.push(i).forming;"
                                    "return last && {o:last.open, t:last.time};})()")
                self.assertEqual(short["t"], bar["t"])
                self.assertNotEqual(short["o"], bar["o"])
                self.b.eval("WS.replayExit()")
                self.b.pump(0.5)
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ focus mode
    def overlap(self):
        return self.b.eval("(function(){var a=document.getElementById('favBar').getBoundingClientRect(),"
                           "l=WS.cells()[0].legend.querySelector('.l1').getBoundingClientRect();"
                           "return a.left < l.right && l.left < a.right && a.top < l.bottom && l.top < a.bottom;})()")

    def test_focus_mode(self):
        self.open_page("dk_focus")
        self.assertFalse(self.overlap(), "the favourite tools bar covers the legend")
        w0 = self.b.eval("WS.cells()[0].root.getBoundingClientRect().width")
        h0 = self.b.eval("WS.cells()[0].root.getBoundingClientRect().height")
        self.click_chart()
        self.b.key("F", "KeyF", modifiers=SHIFT, text="F")
        self.b.pump(0.5)
        self.assertTrue(self.b.eval("WS.debug().desk.focus"))
        for el in ("tools", "side", "status"):
            self.assertIsNone(self.b.eval(f"document.getElementById('{el}').offsetParent"), el)
        w1 = self.b.eval("WS.cells()[0].root.getBoundingClientRect().width")
        h1 = self.b.eval("WS.cells()[0].root.getBoundingClientRect().height")
        self.assertGreater(w1, w0 + 200)                                   # the chart takes the room
        self.assertGreater(h1, h0 + 40)
        self.assertLess(self.b.eval("document.getElementById('top').getBoundingClientRect().bottom"), 1)   # slid away
        self.assertIsNone(self.b.eval("document.fullscreenElement"))     # no full screen unless the settings ask
        self.b.mouse("mouseMoved", 700, 2)                                 # the strip at the top shows the bar
        self.b.pump(0.4)
        self.assertGreaterEqual(self.b.eval("document.getElementById('top').getBoundingClientRect().top"), 0)
        self.b.mouse("mouseMoved", 700, 500)
        self.assertIsNotNone(self.b.eval("document.getElementById('favBar').offsetParent"))   # the favourite tools stay
        self.assertFalse(self.overlap(), "in Focus the favourite tools bar covers the legend")
        self.b.wait("WS.debug().save.badge.indexOf('Saved') >= 0", timeout=20)
        self.b.eval("WS.flushAll()")
        self.b.pump(1.0)
        self.open_page("dk_focus")                                         # each window remembers Focus
        self.assertTrue(self.b.eval("WS.debug().desk.focus"))
        self.click_chart()
        self.b.key("Escape", "Escape")
        self.b.pump(0.4)
        self.assertFalse(self.b.eval("WS.debug().desk.focus"))
        self.assertIsNotNone(self.b.eval("document.getElementById('tools').offsetParent"))
        self.assertEqual(self.b.errors, [])


if __name__ == "__main__":
    unittest.main()
