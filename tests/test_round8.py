"""Round 8 (docs/ROUND8_PLAN.md, owner 2026-12-10 evening): the timeframe a drawing was drawn on; line opacity and line
on / off (fill only / line only).

Every page test runs a real server on a scratch workspace (port 0) and headless Edge / Chrome; nothing touches the
owner's workspace or port 8765.
"""
import base64
import io
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))
from chartlab import server  # noqa: E402
from cdp import Browser  # noqa: E402

try:
    from PIL import Image
except ImportError:                     # the pixel probe needs Pillow
    Image = None


class Round8PageTest(unittest.TestCase):
    """Drawings are kept per SYMBOL across windows: each test draws on its own symbol (the pixel probe once read the
    previous tests' rectangles at the same place)."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r8_"))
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

    # ---------------------------------------------------------------- helpers
    def open_page(self, win, tf="H1", symbol="EURUSD"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol={symbol}&tf={tf}")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.cells()[0].drawSym", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def no_errors(self):
        self.assertEqual(self.b.errors, [], "page errors")

    def put_drawings(self, sym, drawings):
        cur = json.loads(urllib.request.urlopen(self.url + "api/drawings/" + sym, timeout=20).read())
        req = urllib.request.Request(self.url + "api/drawings/" + sym, method="PUT",
                                     data=json.dumps({"drawings": drawings, "base": cur.get("rev", "0")}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=20).read()

    def server_drawings(self, sym="EURUSD"):
        with urllib.request.urlopen(self.url + "api/drawings/" + sym, timeout=20) as r:
            return json.loads(r.read())["drawings"]

    def flush(self):
        self.b.eval("WS.flushAll()")
        self.b.wait("document.getElementById('stSave').textContent.indexOf('Saved') >= 0", timeout=20)

    def click(self, x, y):
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.b.mouse(kind, x, y, **({} if kind == "mouseMoved" else
                                        {"button": "left", "buttons": 1 if kind == "mousePressed" else 0, "clickCount": 1}))
        time.sleep(0.15)

    def pane(self):
        """The price pane in page pixels: left, top, width, height."""
        return self.b.eval("""(function(){var c=WS.cells()[0], r=c.chEl.getBoundingClientRect(), ch=c.chart;
          var xl = ch.options().leftPriceScale.visible ? ch.priceScale('left').width() : 0;
          return {left: r.left + xl, top: r.top, w: ch.timeScale().width(), h: ch.panes()[0].getHeight()};})()""")

    def draw_rect_by_mouse(self):
        """Arm the rectangle tool and place it with two clicks (40 % / 30 % to 60 % / 60 % of the pane): its id."""
        g = self.pane()
        self.b.eval("WS.state().magnet = 'off'; WS.arm('rectangle')")
        n0 = self.b.eval("WS.cells()[0].dm.drawings().length")
        self.click(g["left"] + g["w"] * 0.40, g["top"] + g["h"] * 0.30)
        self.click(g["left"] + g["w"] * 0.60, g["top"] + g["h"] * 0.60)
        self.b.wait(f"WS.cells()[0].dm.drawings().length === {n0 + 1} && !WS.cells()[0].dm.tool()", timeout=10)
        return self.b.eval("(function(){var a=WS.cells()[0].dm.drawings(); return a[a.length-1].id;})()")

    def drawing(self, did):
        return self.b.eval(f"JSON.parse(JSON.stringify(WS.cells()[0].dm.get('{did}') || null))")

    def select(self, did):
        self.b.eval(f"WS.cells()[0].dm.select(['{did}'])")
        time.sleep(0.2)

    def ds(self):
        return self.b.eval("WS.drawStyle().debug()")

    # ---------------------------------------------------------------- the timeframe a drawing was drawn on
    def test_a_drawing_placed_by_mouse_carries_the_timeframe_it_was_drawn_on(self):
        self.open_page("r8tf", tf="M15")
        u0 = self.b.eval("WS.cells()[0].undo.length")
        t0 = time.time()
        did = self.draw_rect_by_mouse()
        d = self.drawing(did)
        self.assertEqual(d["tf"], "M15")
        self.assertTrue(t0 - 5 <= d["at"] <= time.time() + 5, d["at"])
        self.assertEqual(self.b.eval("WS.cells()[0].undo.length"), u0 + 1, "the drawing and its stamp: ONE undo step")
        # shown: the style bar's chip, the Objects list, the settings dialog's title
        self.select(did)
        self.assertEqual(self.b.eval("document.querySelector('#dsBar .tfchip').textContent"), "M15")
        self.assertIn("Drawn on M15", self.b.eval("document.querySelector('#dsBar .tfchip').title"))
        self.b.eval("document.querySelector('[data-side=objects]').click()")
        time.sleep(0.3)
        self.assertEqual(self.b.eval(f"document.querySelector('#sideObjects .ob[data-id=\"{did}\"] .tfc').textContent"), "M15")
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=settings]').click()")
        self.b.wait("document.getElementById('dsOk')", timeout=10)
        self.assertIn("drawn on M15", self.b.eval("document.getElementById('mTitle').textContent"))
        self.b.eval("document.getElementById('dsCancel').click()")
        # a whole-drawing drag (the plugin's own move) keeps it
        g = self.pane()
        y0 = self.b.eval(f"WS.cells()[0].series.priceToCoordinate(WS.cells()[0].dm.get('{did}').points[0].price)")
        x0 = g["left"] + g["w"] * 0.40
        y_mid = g["top"] + (y0 + g["h"] * 0.60) / 2
        before = self.drawing(did)["points"]
        self.b.mouse("mouseMoved", x0, y_mid)
        self.b.mouse("mousePressed", x0, y_mid, button="left", buttons=1, clickCount=1)
        for k in range(1, 6):
            self.b.mouse("mouseMoved", x0 + 8 * k, y_mid + 4 * k, button="left", buttons=1)
            time.sleep(0.03)
        self.b.mouse("mouseReleased", x0 + 40, y_mid + 20, button="left", buttons=0, clickCount=1)
        time.sleep(0.3)
        after = self.drawing(did)
        self.assertNotEqual(after["points"], before, "the drag moved it (else this tests nothing)")
        self.assertEqual((after["tf"], after["at"]), (d["tf"], d["at"]))
        # saved, and back after a reload; drawn on another timeframe = that timeframe
        self.flush()
        self.assertEqual([x.get("tf") for x in self.server_drawings() if x["id"] == did], ["M15"])
        self.open_page("r8tf", tf="H1")
        self.assertEqual(self.drawing(did)["tf"], "M15", "the timeframe it was DRAWN on, whatever the chart shows now")
        did2 = self.draw_rect_by_mouse()
        self.assertEqual(self.drawing(did2)["tf"], "H1")
        self.b.eval("WS.arm(null)")
        self.no_errors()

    def test_an_older_drawing_is_never_stamped(self):
        # control: a drawing saved before 0.20.0 has no timeframe; loading it, editing it, undoing must not invent one
        old = {"id": "dw_old_1", "kind": "rectangle", "points": [], "style": {}}
        self.open_page("r8old", symbol="GBPUSD")
        pts = self.b.eval("""(function(){var c=WS.cells()[0], B=c.B, n=B.t.length;
          return [{time: B.t[n-40], price: Math.max.apply(null, B.h.slice(n-40))}, {time: B.t[n-10], price: Math.min.apply(null, B.l.slice(n-40))}];})()""")
        old["points"] = pts                                     # stored as the page stores them: UTC
        old["style"] = self.b.eval("JSON.parse(JSON.stringify(LightweightChartsDrawing.defaultStyleFor('rectangle')))")
        self.put_drawings("GBPUSD", [old])
        self.open_page("r8old", symbol="GBPUSD")
        self.assertNotIn("tf", self.drawing("dw_old_1"))
        self.select("dw_old_1")
        self.assertEqual(self.b.eval("document.querySelector('#dsBar .tfchip').textContent"), "–")
        self.assertIn("not recorded", self.b.eval("document.querySelector('#dsBar .tfchip').title"))
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=lock]').click()")       # an edit
        time.sleep(0.2)
        self.assertNotIn("tf", self.drawing("dw_old_1"))
        self.b.eval("WS.cells()[0].undoStep(true)")
        time.sleep(0.2)
        self.assertNotIn("tf", self.drawing("dw_old_1"))
        self.no_errors()

    # ---------------------------------------------------------------- line opacity, line on / off
    def test_line_off_opacity_and_back_and_remembered(self):
        self.open_page("r8line", symbol="USDCHF")
        self.b.eval("WS.cells()[0].dm.setTool(null)")
        did = self.draw_rect_by_mouse()
        self.select(did)
        w0 = self.drawing(did)["style"]["width"]
        self.assertGreater(w0, 0)
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=color]').click()")
        self.b.wait("document.getElementById('dsLop')", timeout=5)
        self.assertTrue(self.b.eval("document.getElementById('dsLineOn').checked"))
        self.b.eval("var e=document.getElementById('dsLop'); e.value=40; e.onchange()")
        s = self.drawing(did)["style"]
        self.assertRegex(s["color"], r"^rgba\(\d+,\d+,\d+,0\.4\)$")
        self.assertEqual(s["width"], w0, "opacity leaves the width")
        # off: width 0, the fill stays, the bar says so, the tool remembers it
        u0 = self.b.eval("WS.cells()[0].undo.length")
        self.b.eval("var e=document.getElementById('dsLineOn'); e.checked=false; e.onchange()")
        s = self.drawing(did)["style"]
        self.assertEqual((s["width"], s["fillBackground"]), (0, True))
        self.assertEqual(self.b.eval("WS.cells()[0].undo.length"), u0 + 1)
        self.assertIn("no line", self.b.eval("document.querySelector('#dsBar .dsb[data-k=width]').textContent"))
        self.assertEqual(self.ds()["defaults"]["rectangle"]["width"], 0)
        nid = self.b.eval("""(function(){var c=WS.cells()[0], B=c.B, n=B.t.length, off=WS.debug().off;
          return c.dm.add({kind:'rectangle', points:[{time:B.t[n-50]+off, price:B.h[n-50]}, {time:B.t[n-45]+off, price:B.l[n-45]}]});})()""")
        self.assertEqual(self.drawing(nid)["style"]["width"], 0, "a new rectangle starts fill only")
        # still selectable by its edge with no line
        self.b.eval("WS.cells()[0].dm.select([])")
        g = self.pane()
        y1 = self.b.eval(f"WS.cells()[0].series.priceToCoordinate(WS.cells()[0].dm.get('{did}').points[0].price)")
        y2 = self.b.eval(f"WS.cells()[0].series.priceToCoordinate(WS.cells()[0].dm.get('{did}').points[1].price)")
        self.click(g["left"] + g["w"] * 0.40, g["top"] + (y1 + y2) / 2)
        self.assertEqual(self.b.eval("WS.cells()[0].dm.selection()"), [did], "a fill-only shape is still picked by its edge")
        # back on: the width it had, the opacity it had
        time.sleep(0.2)
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=color]').click()")
        self.b.wait("document.getElementById('dsLineOn')", timeout=5)
        self.b.eval("var e=document.getElementById('dsLineOn'); e.checked=true; e.onchange()")
        s = self.drawing(did)["style"]
        self.assertEqual(s["width"], w0)
        self.assertRegex(s["color"], r",0\.4\)$")
        # the width list offers "No line" for a shape, a trend line offers neither it nor the outline switch
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=width]').click()")
        self.assertIn("No line", self.b.eval("document.getElementById('dsPop').textContent"))
        tid = self.b.eval("""(function(){var c=WS.cells()[0], B=c.B, n=B.t.length, off=WS.debug().off;
          var id=c.dm.add({kind:'trend-line', points:[{time:B.t[n-30]+off, price:B.l[n-30]}, {time:B.t[n-3]+off, price:B.h[n-3]}]});
          c.dm.select([id]); return id;})()""")
        time.sleep(0.2)
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=color]').click()")
        self.b.wait("document.getElementById('dsLop')", timeout=5)
        self.assertFalse(self.b.eval("!!document.getElementById('dsLineOn')"), "a line drawing cannot drop its line")
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=width]').click()")
        self.assertNotIn("No line", self.b.eval("document.getElementById('dsPop').textContent"))
        self.assertTrue(tid)
        self.no_errors()

    def test_settings_dialog_line_opacity_and_no_line(self):
        self.open_page("r8dlg", symbol="USDCAD")
        did = self.draw_rect_by_mouse()
        self.select(did)
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=settings]').click()")
        self.b.wait("document.getElementById('dsOk')", timeout=10)
        self.assertEqual(self.b.eval("document.querySelector('#mBody [data-k=width]').min"), "0")
        self.b.eval("var a=document.querySelector('#mBody [data-alpha=color]'); a.value=25; a.oninput();"
                    "var w=document.querySelector('#mBody [data-k=width]'); w.value=0; w.oninput();")
        self.b.eval("document.getElementById('dsOk').click()")
        s = self.drawing(did)["style"]
        self.assertRegex(s["color"], r",0\.25\)$")
        self.assertEqual(s["width"], 0)
        self.no_errors()

    @unittest.skipUnless(Image is not None, "the pixel probe needs Pillow")
    def test_pixels_no_line_draws_no_stroke_and_opacity_blends(self):
        """What the owner sees: a magenta outline at full opacity is magenta on screen; at 30 % it is blended; with no
        line there is none (control: the same probe finds the full-opacity line, so it can see one)."""
        self.open_page("r8px", symbol="AUDUSD")      # its own symbol: no other test's drawings there
        did = self.draw_rect_by_mouse()
        self.b.eval(f"""(function(){{var c=WS.cells()[0], g=c.dm.get('{did}');
          c.dm.update(Object.assign({{}}, g, {{style: Object.assign({{}}, g.style, {{color:'#ff00ff', width:3, fillBackground:false}})}}));
          c.dm.select([]);}})()""")
        g = self.pane()
        x = g["left"] + g["w"] * 0.40
        top, bot = g["top"] + g["h"] * 0.33, g["top"] + g["h"] * 0.57

        def magenta():
            self.b.mouse("mouseMoved", 5, 5)
            time.sleep(0.5)
            img = Image.open(io.BytesIO(base64.b64decode(self.b.call("Page.captureScreenshot", format="png")["data"]))).convert("RGB")
            best, full = 0, 0
            for yy in range(int(top), int(bot), 3):
                for xx in range(int(x) - 3, int(x) + 4):
                    r, gg, b_ = img.getpixel((xx, yy))
                    if r > 120 and b_ > 120 and gg < 90:
                        best += 1
                        if r > 235 and b_ > 235 and gg < 30:
                            full += 1
            return best, full

        def restyle(color, width):
            self.b.eval(f"""(function(){{var c=WS.cells()[0], g=c.dm.get('{did}');
              c.dm.update(Object.assign({{}}, g, {{style: Object.assign({{}}, g.style, {{color:'{color}', width:{width}}})}}));}})()""")

        on_any, on_full = magenta()
        restyle("rgba(255,0,255,0.3)", 3)
        faint_any, faint_full = magenta()
        restyle("#ff00ff", 0)
        off_any, off_full = magenta()
        print(f"\n  outline pixels: full {on_any}/{on_full} pure, 30 % {faint_any}/{faint_full} pure, no line {off_any}")
        self.assertGreater(on_full, 10, "the probe sees the full-opacity line (else it tests nothing)")
        self.assertEqual(faint_full, 0, "at 30 % the line is blended, never pure magenta")
        self.assertEqual(off_any, 0, "no line: no stroke at all")
        self.no_errors()


if __name__ == "__main__":
    unittest.main()
