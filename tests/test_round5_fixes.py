"""Round 5, Phase 1 (owner 2026-12-07, docs/ROUND5_PLAN.md §2): the four bugs and the layer order.

Each test was run on the v0.8.0 page first and FAILED there (the planted control: the old code is the defect):

* B1 "when i change layout it doesnt reflect the changes i have done on my chart to the others": a chart a layout adds
  is a copy of the active chart (indicators, chart type, scale); hidden charts' old settings never come back; with
  Sync > Indicators & chart type on (the default), a change on one chart reaches every chart of the window.
* B2 "when drawing tool active not magneting properly to the candle high low open or close": with a tool armed the
  crosshair sits on the snapped price (it moved freely before), the placed point is the bar's exact high and time,
  and the weak reach is ChartLab's 20 px (the drawing plugin used its own 50 px before).
* B3 "when hovering over the drawn rectangle crosshair dissappears": the crosshair's pixels show inside a filled
  rectangle (a screenshot pixel probe; Pillow).
* B4 "why is tv icon showing": no TradingView logo on the chart; the credit is in Help.
* Layer order (request 9): drawings behind the price by default, in front on request; indicator lines in front of
  the price by default, behind on request.

Headless Edge on priceData's real EURUSD, a temp workspace, a free port: never the owner's port or workspace.
"""
from __future__ import annotations

import io
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, pd  # noqa: E402

if pd is not None:
    from chartlab import server  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402
try:
    from PIL import Image
except ImportError:                                     # pragma: no cover - the pixel probe is skipped
    Image = None

ROOT = Path(__file__).resolve().parent.parent
CROSS = (0x75, 0x86, 0x96)                              # THEMES.dark.cross in app.js


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean EURUSD and Microsoft Edge")
class Round5FixesPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r5_"))
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1300, height=800, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open_page(self, win, tf="H1"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf={tf}")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def idle(self):
        self.b.wait("WS.debug().cells.every(function (c) { return c.bars > 0; })", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def cells(self):
        return self.b.eval("WS.cells().map(function (c) { return {style: c.cfg.style, scale: c.cfg.scale, tf: c.cfg.tf, "
                           "inds: c.cfg.inds.map(function (i) { return i.id + ':' + JSON.stringify(i.params); }), "
                           "panes: c.chart.panes().length, series: c.indSeries.length}; })")

    # ------------------------------------------------------------------ B1
    def test_b1_new_charts_copy_the_active_chart(self):
        self.open_page("r5lay")
        self.b.eval("WS.setLayout('1')")
        self.idle()
        self.b.eval("(function(){var c=WS.cells()[0]; c.cfg.inds.push({id:'RSI', params:{length:14}, on:true, color:'#e91e63'});"
                    "c.cfg.style='heikin'; c.cfg.scale=1; c.makeSeries();})()")
        self.b.eval("WS.setLayout('4')")
        self.idle()
        cs = self.cells()
        self.assertEqual(len(cs), 4)
        for k, c in enumerate(cs):
            self.assertIn('RSI:{"length":14}', c["inds"], f"chart {k} did not get the active chart's RSI: {c}")
            self.assertEqual((c["style"], c["scale"]), ("heikin", 1), f"chart {k}: {c}")
            self.assertEqual(c["series"], 2, f"chart {k} draws {c['series']} indicators")
        self.assertEqual(len({c["tf"] for c in cs}), 4, f"each new chart gets its own timeframe: {cs}")
        # 4 -> 1, a change, -> 4: nothing of the old three comes back
        self.b.eval("WS.setLayout('1')")
        self.idle()
        self.b.eval("(function(){var c=WS.cells()[0]; c.cfg.inds=[{id:'SMA', params:{length:20}, on:true, color:'#2962ff'}];"
                    "c.cfg.style='bars'; c.cfg.scale=0; c.makeSeries();})()")
        self.b.eval("WS.setLayout('4')")
        self.idle()
        for k, c in enumerate(self.cells()):
            self.assertEqual((c["style"], c["inds"]), ("bars", ['SMA:{"length":20}']), f"chart {k} brought old settings back: {c}")
        self.assertEqual(self.b.errors, [])

    def test_b1_sync_indicators_and_chart_type(self):
        self.open_page("r5sync")
        self.b.eval("WS.setLayout('2')")
        self.idle()
        self.assertTrue(self.b.eval("WS.state().sync.inds === true"), "Sync > Indicators & chart type is on by default")
        # the real buttons: the chart-type icon acts on the active chart, sync carries it; the scale (round 7: in
        # Settings and the chart menu, no longer on the top bar) is set for every chart of the window
        self.b.eval("document.querySelector(\"#styleSeg button[data-style='line']\").click()")
        self.b.eval("WS.chartMenuAt(300, 200); document.querySelector('#pop .scalerow button[data-scale=\"1\"]').click()")
        self.b.eval("WS.addIndicator('BB')")
        self.idle()
        for k, c in enumerate(self.cells()):
            self.assertEqual((c["style"], c["scale"]), ("line", 1), f"chart {k}: {c}")
            self.assertTrue(any(i.startswith("BB:") for i in c["inds"]), f"chart {k}: {c}")
        # sync off: only the active chart changes
        self.b.eval("WS.state().sync.inds = false")
        self.b.eval("document.querySelector(\"#styleSeg button[data-style='candles']\").click()")
        self.idle()
        styles = [c["style"] for c in self.cells()]
        self.assertEqual(sorted(styles), ["candles", "line"], styles)
        self.b.eval("WS.state().sync.inds = true")
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ B2
    def geometry(self, back):
        """Page coordinates of bar n-back's high (and the bar's chart time) on the active chart."""
        return self.b.eval("(function(k){var c=WS.cells()[0], n=c.B.t.length, i=n-k, off=WS.debug().off, r=c.chEl.getBoundingClientRect();"
                           "return {t:c.B.t[i]+off, h:c.B.h[i], l:c.B.l[i], o:c.B.o[i], c:c.B.c[i], left:r.left, top:r.top,"
                           "x:c.chart.timeScale().timeToCoordinate(c.B.t[i]+off), yh:c.series.priceToCoordinate(c.B.h[i]),"
                           "yl:c.series.priceToCoordinate(c.B.l[i])};})(%d)" % back)

    def status_price(self):
        return self.b.eval("parseFloat(document.getElementById('stBar').textContent.split('·').pop().replace(/,/g, ''))")

    def click(self, x, y):
        self.b.mouse("mouseMoved", x, y)
        self.b.pump(0.15)
        self.b.mouse("mousePressed", x, y, button="left", clickCount=1)
        self.b.mouse("mouseReleased", x, y, button="left", clickCount=1)
        self.b.pump(0.25)

    def test_b2_magnet_with_a_tool_armed(self):
        self.open_page("r5mag")
        self.b.eval("WS.setLayout('1')")
        self.idle()
        self.assertEqual(self.b.eval("WS.state().magnet"), "weak")
        g = self.geometry(30)
        x, y = g["left"] + g["x"], g["top"] + g["yh"] - 10
        self.b.eval("WS.arm('trend-line')")
        self.b.mouse("mouseMoved", x, y)
        self.b.pump(0.3)
        self.assertAlmostEqual(self.status_price(), g["h"], places=6,
                               msg="with a tool armed the crosshair must sit on the snapped high (it moved freely before)")
        self.click(x, y)
        g2 = self.geometry(12)
        self.click(g2["left"] + g2["x"], g2["top"] + g2["yl"] + 8)
        d = self.b.eval("(function(){var a=WS.cells()[0].dm.drawings(); return a[a.length-1];})()")
        self.assertEqual(d["kind"], "trend-line")
        self.assertAlmostEqual(d["points"][0]["price"], g["h"], places=9)
        self.assertEqual(d["points"][0]["time"], g["t"])
        self.assertAlmostEqual(d["points"][1]["price"], g2["l"], places=9)
        self.assertEqual(d["points"][1]["time"], g2["t"])
        # weak reach: 30 px above the high is outside ChartLab's 20 px, so the point is NOT pulled to the high
        g3 = self.geometry(20)
        self.b.eval("WS.arm('horizontal-line')")
        self.click(g3["left"] + g3["x"], g3["top"] + g3["yh"] - 30)
        d = self.b.eval("(function(){var a=WS.cells()[0].dm.drawings(); return a[a.length-1];})()")
        self.assertEqual(d["kind"], "horizontal-line")
        self.assertNotAlmostEqual(d["points"][0]["price"], g3["h"], places=6,
                                  msg="30 px away the weak magnet must not snap (the plugin's own reach was 50 px)")
        self.b.eval("WS.arm(null)")
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ B3
    @unittest.skipUnless(Image is not None, "the pixel probe needs Pillow")
    def test_b3_crosshair_visible_over_a_filled_rectangle(self):
        self.open_page("r5cross")
        self.b.eval("WS.setLayout('1')")
        self.idle()
        self.b.eval("WS.state().magnet = 'off'")
        # the rectangle's prices come from PIXELS (25 % .. 65 % of the pane): the last bars' own high / low made it
        # 14 px tall in one full-suite run (2026-12-09: a zoomed-out view), and the probe below then had nothing to test
        g = self.b.eval("""(function(){var c=WS.cells()[0], ts=c.chart.timeScale(), n=c.B.t.length, off=WS.debug().off;
          var r=c.chEl.getBoundingClientRect(), s=c.series;
          var t1=c.B.t[n-60]+off, t2=c.B.t[n-20]+off, hi=s.coordinateToPrice(r.height*0.25), lo=s.coordinateToPrice(r.height*0.65);
          c.dm.add({kind:'rectangle', points:[{time:t1,price:hi},{time:t2,price:lo}]});
          return {left:r.left, top:r.top, x1:ts.timeToCoordinate(t1), x2:ts.timeToCoordinate(t2),
                  y1:c.series.priceToCoordinate(hi), y2:c.series.priceToCoordinate(lo)};})()""")
        mx = g["left"] + (g["x1"] + g["x2"]) / 2
        my = g["top"] + (g["y1"] + g["y2"]) / 2
        self.b.mouse("mouseMoved", mx, my)
        self.b.pump(0.6)
        png = self.b.call("Page.captureScreenshot", format="png")["data"]
        import base64
        img = Image.open(io.BytesIO(base64.b64decode(png))).convert("RGB")
        top, bot = int(g["top"] + g["y1"]) + 4, int(g["top"] + g["y2"]) - 4
        self.assertGreater(bot - top, 100, "the probe needs a tall rectangle (else it tests nothing)")
        near = lambda p: all(abs(a - b) <= 24 for a, b in zip(p, CROSS))
        hits = 0
        for yy in range(top, bot):
            if abs(yy - my) < 12:
                continue                                  # the price label / the horizontal line
            if any(near(img.getpixel((xx, yy))) for xx in range(int(mx) - 6, int(mx) + 7)):
                hits += 1
        self.assertGreater(hits, (bot - top) // 5,
                           f"the crosshair's vertical line shows on {hits} of {bot - top} rows inside the rectangle")
        self.b.eval("WS.state().magnet = 'weak'")

    # ------------------------------------------------------------------ B4 + layer order
    def test_b4_no_tradingview_logo_credit_in_help(self):
        self.open_page("r5logo")
        self.assertFalse(self.b.eval("WS.cells()[0].chart.options().layout.attributionLogo"))
        self.assertFalse(self.b.eval("!!document.querySelector('#grid a[href*=\"tradingview\"]')"))
        self.b.eval("document.getElementById('btnHelp').click()")
        self.assertIn("TradingView Lightweight Charts", self.b.eval("document.getElementById('mBody').textContent"))
        self.b.eval("document.getElementById('mClose').click()")
        for page in ("viewer.html", "review_viewer.html"):
            self.assertEqual((ROOT / "assets" / page).read_text(encoding="utf-8").count("attributionLogo:false"), 2, page)
        self.assertTrue((ROOT / "assets" / "workstation" / "lib" / "NOTICE-lightweight-charts.txt").is_file())

    def test_layer_order(self):
        self.open_page("r5layer")
        self.b.eval("WS.setLayout('1')")
        self.idle()
        z = "WS.cells()[0].dm.primitive.view.zOrder()"
        self.assertEqual(self.b.eval(z), "bottom", "drawings behind the price by default")
        self.assertEqual(self.b.eval("WS.cells()[0].series.seriesOrder()"), 0, "indicator lines in front of the price")
        self.b.eval("WS.settings({drawOrder: 'front', indOrder: 'back'})")
        self.idle()
        self.assertEqual(self.b.eval(z), "normal", "in front of the price, still under the crosshair")
        self.assertGreater(self.b.eval("WS.cells()[0].series.seriesOrder()"), 0, "the price over the indicator lines")
        self.assertEqual(self.b.eval("WS.cells()[0].overlay.paneViews().map(function (v) { return v.zOrder(); }).join()"),
                         "bottom,normal", "ChartLab's own lines never cover the crosshair")
        self.b.eval("WS.settings({drawOrder: 'back', indOrder: 'front'})")
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ v0.14.1 "Value is null"
    STALE_PROBE = """(function(){
      var api = WS.cells()[0].series, inner = null;
      Object.keys(api).forEach(function (k) { var v = api[k]; if (v && typeof v === 'object' && typeof v.$a === 'function') inner = v; });
      if (!inner) return 'no internal series';
      var P = Object.getPrototypeOf(inner);
      if (!P.__stale) {
        var orig = P.$a; P.__stale = []; window.__stale = P.__stale;
        P.$a = function () {                      // every conflated row's index must exist in the series' own rows
          var r = orig.apply(this, arguments), full = this.Un();
          if (r !== full && P.__stale.length < 5) {
            var rows = r.Bh();
            for (var i = 0; i < rows.length; i++) if (full.Mh(rows[i].$n) === null) { P.__stale.push(this.Sh() + ' row ' + rows[i].$n); break; }
          }
          return r;
        };
      }
      return 'ok';
    })()"""

    def test_timeframe_switches_under_a_moving_crosshair_never_throw(self):
        """v0.14.1: lightweight-charts 5.3.0 kept an indicator line's cached CONFLATED rows at their old indices when
        the price series' bars changed (another timeframe, older bars prepended) and threw "Value is null" from the
        hover hit test (the flaky test_round5_desk test). The page now removes the indicator series before the bars
        change. The probe wraps the library's conflated-rows getter (5.3.0's minified names: a library update that
        renames them makes this test fail loudly, by design) and records any row whose index the series lacks.
        Control: the v0.14.0 page threw 249 times in 80 switches here, with stale rows recorded."""
        import random
        rnd = random.Random(7)
        self.open_page("r5null")
        self.assertIn("EMA", self.b.eval("WS.cells()[0].cfg.inds.map(function (i) { return i.id; }).join()"))
        self.assertEqual(self.b.eval(self.STALE_PROBE), "ok")
        r = self.b.eval("(function(){var r=WS.cells()[0].root.getBoundingClientRect(); return {x:r.left, y:r.top, w:r.width, h:r.height};})()")
        for k in range(80):
            if k % 10 == 9:
                self.b.eval("WS.cells()[0].page(-1)")             # older bars prepended: the time scale shifts
            else:
                self.b.eval(f"WS.desk().pickTF('{rnd.choice(['H1', 'M90', 'M5', 'H4', 'M15', 'D1'])}')")
            for _ in range(rnd.randint(1, 5)):
                self.b.mouse("mouseMoved", r["x"] + rnd.random() * r["w"] * 0.9, r["y"] + 20 + rnd.random() * (r["h"] - 60))
                self.b.pump(rnd.choice([0, 0.005, 0.02]))
        self.idle()
        self.b.pump(0.5)
        self.assertEqual(self.b.eval("window.__stale"), [])
        self.assertEqual(self.b.errors, [])
        self.assertGreater(self.b.eval("WS.cells()[0].indSeries.length"), 0, "the indicators were rebuilt")


@unittest.skipUnless(pd is not None, "needs pandas (server imports it)")
class ListenBacklogTest(unittest.TestCase):
    """v0.14.1 (2026-12-09): the page never started in 2 of 30 fresh loads; its scripts failed with
    ERR_CONNECTION_REFUSED. The stdlib server listens with a backlog of 5 and Windows refuses a connection when the
    backlog is full, while the page opens about ten at once. Here nothing accepts at all, so a burst of 40
    connections must all wait in the backlog. The control (backlog 5, the old value) shows the check has power on
    this OS: it is refused there."""

    BURST = 40

    def _refused(self, cls, first_only=False) -> int:
        import socket
        from http.server import BaseHTTPRequestHandler
        srv = cls(("127.0.0.1", 0), BaseHTTPRequestHandler)   # bound and listening, never accepting
        socks, refused = [], 0
        try:
            for _ in range(self.BURST):
                c = socket.socket()
                c.settimeout(5)
                try:
                    c.connect(srv.server_address)
                    socks.append(c)
                except OSError:                         # Windows retries a refused SYN for ~2 s
                    refused += 1
                    c.close()
                    if first_only:
                        break
        finally:
            for c in socks:
                c.close()
            srv.server_close()
        return refused

    def test_a_burst_of_connections_waits_instead_of_being_refused(self):
        self.assertGreaterEqual(server.ChartLabServer.request_queue_size, self.BURST)
        self.assertEqual(self._refused(server.ChartLabServer), 0)

    @unittest.skipUnless(sys.platform == "win32", "Linux keeps retrying a SYN instead of refusing it")
    def test_control_the_old_backlog_is_refused_on_windows(self):
        class Old(server.ChartLabServer):
            request_queue_size = 5
        self.assertGreater(self._refused(Old, first_only=True), 0)


if __name__ == "__main__":
    unittest.main()
