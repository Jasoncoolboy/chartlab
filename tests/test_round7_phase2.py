"""Round 7 (owner 2026-12-10, docs/ROUND7_PLAN.md), Phase 2: the drawing style bar, the measure tool, the add progress.

* F4 "when draw rectangle and press on it no pop up or anything to change its style or colour": a selected drawing
  gets a floating bar (line colour, fill colour + opacity, width, line style, lock, ⚙, delete). A change is a drawing
  change (saved to the server, one undo step). New drawings of the tool start with the last style chosen for it, and
  that survives a reload. ⚙ (or a double-click) opens every setting with a live preview: Cancel or Esc puts the
  drawing back, Apply saves once. "Reset to default" forgets the remembered style. Setup drawings keep the tool's
  own style (control: the plugin's `defaultStyleFor` does carry the remembered one).
* F5 "a measure tool ... the price change, percentage and pips and points": Shift+click A on a real bar's high, move
  to another bar's low, click: the change, %, pips, points, bars and time equal the bars' own numbers (EURUSD,
  5 digits; XAUUSD, 2 digits). The magnet snaps A (control: with the magnet off, the same click is not the high). A
  third click, or Esc, clears. The ruler arms it for one measure. A drawing tool armed: a Shift+click is not a measure.
* B3 "when add symbol then press Add to priceData no progress no ntg showing if running or what":
  - priceData's own check, before the click: the reason in a red box and no button (ETHUSD), the "+" search marks ⊘;
  - after the click: every step with its time and the expected time; the job's log; why it waits (another
    priceData job); "Start again" when nothing runs a queued request (priceData's runner, recorded, never started);
  - a failed step in red; a status-bar badge (click: the card).
  ChartLab only reads priceData's files: a scratch priceData root, a fake runner.

Headless Edge, a temp workspace, a free port: never the owner's port or workspace.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, FakeSync, pd  # noqa: E402
from test_round5_add import CATALOG, HAVE_ADD, Runner, scratch_root  # noqa: E402

if pd is not None:
    from chartlab import adding, feeds, pricedata, server, watchlists  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


# ------------------------------------------------------------------------------------------------- B3, the reading
@unittest.skipUnless(HAVE_ADD, "needs priceData with its symbol registry and additions (2026-12-08)")
class AddProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = scratch_root(Path(tempfile.mkdtemp(prefix="chartlab_add7_")))
        self.runner = Runner()
        self.adds = adding.Additions(self.tmp, spawn=self.runner, ttl=0)
        self.mod = pricedata.additions_module(self.tmp)
        self.jobs = pricedata.jobs_module(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_req(self, sym, history, state=None, run=None, why=""):
        """A request as priceData's runner leaves it, with chosen times."""
        doc = self.mod.read_request(self.tmp, sym)
        doc["history"] = [{"t": _iso(t), "state": s, "why": w} for t, s, w in history]
        doc["state"] = state or history[-1][1]
        doc["label"] = self.mod.LABEL[doc["state"]]
        doc["why"] = why
        doc["updated_at"] = _iso(history[-1][0])
        doc["run"] = run
        self.mod.status_path(self.tmp, sym).write_text(json.dumps(doc), encoding="utf-8")

    def test_check_and_the_catalogue_mark(self):
        ok = self.adds.check("EURSEK", CATALOG)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual((ok["symbol"], ok["broker"]), ("EURSEK", "EURSEK"))
        no = self.adds.check("ETHUSD", CATALOG)
        self.assertFalse(no["ok"])
        self.assertIn("cannot be added by priceData's job", no["why"])
        self.assertIn("already holds EURUSD", self.adds.check("EURUSD", CATALOG)["why"])
        self.assertFalse((self.tmp / "data" / "additions" / "EURSEK.json").exists(), "a check writes nothing")
        rows = {r["symbol"]: r for r in watchlists.catalog_view(
            CATALOG, [{"symbol": "EURUSD", "digits": 5}], cannot_add=self.adds.cannot_add())["symbols"]}
        self.assertIsNone(rows["EURUSD"]["cannot_add"], "held")
        self.assertIsNone(rows["EURSEK"]["cannot_add"])
        self.assertIsNone(rows["US100.CASH"]["cannot_add"])
        self.assertTrue(rows["ETHUSD"]["cannot_add"])
        self.assertTrue(rows["XNGUSD"]["cannot_add"])
        # the mark is priceData's own rule: the same verdict as its full check for every row it would refuse
        for sym in ("ETHUSD", "XNGUSD"):
            self.assertFalse(self.adds.check(rows[sym]["broker"], CATALOG)["ok"])

    def test_steps_times_expected_log_and_staged(self):
        self.adds.request("EURSEK", CATALOG)
        t0 = datetime(2026, 12, 10, 14, 0, 0)
        run = Path("data") / "additions" / "EURSEK" / "20261210_140000"
        rd = self.tmp / run
        (rd / "stage" / "data" / "_raw_dumps").mkdir(parents=True)
        (rd / "stage" / "data" / "_raw_dumps" / "deep_EURSEK_M1.csv").write_bytes(b"x" * 2_500_000)
        (rd / "job.log").write_text("\n".join(f"line {k}" for k in range(10)) + "\n", encoding="utf-8")
        (rd / "dump.log").write_text("a\nb\n=== Running incremental dump for EURSEK\n  Start from: 2018.12.31\n", encoding="utf-8")
        self.write_req("EURSEK", [(t0, "queued", ""), (t0 + timedelta(seconds=16), "probing", "FTMO's spec"),
                                  (t0 + timedelta(seconds=30), "dumping", "the nine timeframes of EURSEK from 2019")],
                       run=str(run))
        p = self.adds.progress("EURSEK", now=t0 + timedelta(seconds=90))
        st = {s["state"]: s for s in p["steps"]}
        self.assertEqual([s["state"] for s in p["steps"]],
                         ["queued", "probing", "dumping", "verifying", "building", "second_session", "costs", "built"],
                         "waiting is left out: it was never entered")
        self.assertEqual([st[k]["kind"] for k in ("queued", "probing", "dumping", "verifying", "built")],
                         ["done", "done", "running", "next", "next"])
        self.assertEqual((st["queued"]["secs"], st["probing"]["secs"], st["dumping"]["secs"]), (16.0, 14.0, 60.0))
        self.assertEqual(st["dumping"]["expected_s"], adding.EXPECTED_S["dumping"])
        self.assertEqual(st["dumping"]["why"], "the nine timeframes of EURSEK from 2019")
        left = (adding.EXPECTED_S["dumping"] - 60) + sum(adding.EXPECTED_S[k] for k in
                                                        ("verifying", "building", "second_session", "costs"))
        self.assertEqual(p["left_s"], left)
        self.assertEqual(p["log"], [f"line {k}" for k in range(5, 10)])
        self.assertEqual(p["step_log"], ["b", "=== Running incremental dump for EURSEK", "Start from: 2018.12.31"])
        self.assertEqual(p["staged"], [{"name": "deep_EURSEK_M1.csv", "mb": 2.5}])
        self.assertEqual((p["active"], p["stalled"], p["waits"]), (True, False, []))
        # by priceData's FTMO name too
        self.assertEqual(self.adds.progress("eursek", now=t0)["symbol"], "EURSEK")
        with self.assertRaisesRegex(ValueError, "no request for XPTUSD"):
            self.adds.progress("XPTUSD")

    def test_failed_step_and_the_ones_never_run(self):
        self.adds.request("EURSEK", CATALOG)
        t0 = datetime(2026, 12, 10, 14, 0, 0)
        self.write_req("EURSEK", [(t0, "queued", ""), (t0 + timedelta(seconds=10), "probing", ""),
                                  (t0 + timedelta(seconds=20), "dumping", ""),
                                  (t0 + timedelta(seconds=200), "verifying", ""),
                                  (t0 + timedelta(seconds=205), "failed", "audit gate: 3 weekend bars")],
                       why="audit gate: 3 weekend bars")
        p = self.adds.progress("EURSEK", now=t0 + timedelta(seconds=600))
        kinds = {s["state"]: s["kind"] for s in p["steps"]}
        self.assertEqual(kinds, {"queued": "done", "probing": "done", "dumping": "done", "verifying": "failed",
                                 "building": "not_run", "second_session": "not_run", "costs": "not_run",
                                 "built": "not_run"})
        self.assertEqual({s["state"]: s["secs"] for s in p["steps"]}["verifying"], 5.0)
        self.assertEqual((p["active"], p["left_s"], p["why"]), (False, 0, "audit gate: 3 weekend bars"))

    def test_waits_stalled_and_start_again(self):
        self.adds.request("EURSEK", CATALOG)
        self.assertEqual(len(self.runner.calls), 1)                      # the request started the (fake) runner
        now = datetime.now()
        self.write_req("EURSEK", [(now - timedelta(seconds=40), "queued", "")])
        p = self.adds.progress("EURSEK")
        self.assertTrue(p["stalled"], "queued 40 s, no runner, no job: nothing runs it")
        # control: just asked (the runner takes a moment to take its lock) is not stalled
        self.write_req("EURSEK", [(now - timedelta(seconds=3), "queued", "")])
        self.assertFalse(self.adds.progress("EURSEK")["stalled"])
        # another priceData job holds the data: it waits, and says why; not stalled
        self.write_req("EURSEK", [(now - timedelta(seconds=40), "queued", "")])
        with self.jobs.job_lock(self.tmp, "update_data", "refreshing priceData", wait_s=0):
            p = self.adds.progress("EURSEK")
            self.assertFalse(p["stalled"])
            self.assertEqual(len(p["waits"]), 1)
            self.assertIn("priceData is busy: refreshing priceData", p["waits"][0])
            self.assertIn("starts when it ends", p["waits"][0])
        # "Start again": priceData's ensure_runner, the fake runner records it
        out = self.adds.start()
        self.assertTrue(out["started"])
        self.assertEqual(len(self.runner.calls), 2)
        self.assertTrue(self.runner.calls[-1][-1] == "--queue")
        # nothing queued: nothing started
        self.mod.cancel(self.tmp, "EURSEK")
        self.assertFalse(self.adds.start()["started"])
        self.assertEqual(len(self.runner.calls), 2)
        p = self.adds.progress("EURSEK")
        self.assertEqual([s["kind"] for s in p["steps"]][:2], ["cancelled", "not_run"])

    def test_api(self):
        srv = server.make_server(0, feed=feeds.PriceDataFeed(self.tmp), workspace=self.tmp / "ws", alert_engine=False)
        srv.hooks["additions"] = self.adds
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def call(path, body=None, method="GET"):
            req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.loads(e.read() or b"null")
        try:
            st, j = call("/api/pricedata/check?symbol=ETHUSD")
            self.assertEqual((st, j["ok"]), (200, False))
            st, j = call("/api/pricedata/check?symbol=EURSEK")
            self.assertEqual((st, j["ok"], j["symbol"]), (200, True, "EURSEK"))
            self.assertEqual(call("/api/pricedata/progress?symbol=EURSEK")[0], 404)
            self.assertEqual(call("/api/pricedata/add", {"symbol": "EURSEK"}, "POST")[0], 200)
            st, j = call("/api/pricedata/progress?symbol=EURSEK")
            self.assertEqual((st, j["state"], j["steps"][0]["kind"]), (200, "queued", "running"))
            st, j = call("/api/pricedata/start", {}, "POST")
            self.assertEqual(st, 200)
            self.assertIn("started", j)
            rows = {r["symbol"]: r for r in call("/api/catalog")[1]["symbols"]}
            self.assertTrue(rows["ETHUSD"]["cannot_add"])
            self.assertIsNone(rows["EURSEK"]["cannot_add"])
        finally:
            srv.shutdown()
            srv.server_close()


# ------------------------------------------------------------------------------------------------- the page
@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and Microsoft Edge")
class Phase2PageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r7p2_"))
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

    def open_page(self, win, tf="H1", symbol="EURUSD"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}" + (f"&symbol={symbol}&tf={tf}" if symbol else ""))
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.cells()[0].drawSym", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def no_errors(self):
        self.assertEqual(self.b.errors, [], "page errors")

    def server_drawings(self, sym="EURUSD"):
        with urllib.request.urlopen(self.url + "api/drawings/" + sym, timeout=20) as r:
            return json.loads(r.read())["drawings"]

    def add_rect(self):
        """A rectangle over the last 30 bars' range (as if drawn), selected; its id."""
        return self.b.eval("""(function(){
          var c = WS.cells()[0], B = c.B, n = B.t.length, off = WS.debug().off;
          var hi = Math.max.apply(null, B.h.slice(n - 30)), lo = Math.min.apply(null, B.l.slice(n - 30));
          var id = c.dm.add({ kind: 'rectangle', points: [{ time: B.t[n - 30] + off, price: hi }, { time: B.t[n - 5] + off, price: lo }] });
          c.dm.select([id]); return id; })()""")

    def ds(self):
        return self.b.eval("WS.drawStyle().debug()")

    def drawing(self, did):
        return self.b.eval(f"JSON.parse(JSON.stringify(WS.cells()[0].dm.get('{did}') || null))")

    def flush(self):
        self.b.eval("WS.flushAll()")
        self.b.wait("document.getElementById('stSave').textContent.indexOf('Saved') >= 0", timeout=20)

    # ---------------------------------------------------------------- F4
    def test_style_bar_changes_saves_and_remembers(self):
        self.open_page("r7ds")
        did = self.add_rect()
        time.sleep(0.2)
        d = self.ds()
        self.assertTrue(d["shown"], "a selected rectangle gets the bar")
        self.assertEqual(d["kind"], "rectangle")
        self.assertEqual(d["buttons"], ["color", "fill", "width", "lineStyle", "lock", "settings", "delete"])
        r = d["rect"]
        chart = self.b.eval("(function(){var r=WS.cells()[0].root.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom];})()")
        self.assertTrue(chart[0] <= r["x"] and r["x"] + r["w"] <= chart[2] and chart[1] <= r["y"] and r["y"] + r["h"] <= chart[3],
                        "inside the chart")
        undo0 = self.b.eval("WS.cells()[0].undo.length")
        # fill colour from the palette, then the opacity
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=fill]').click()")
        self.assertTrue(self.ds()["pop"])
        self.b.eval("document.querySelector('#dsPop .pal .c[data-c=\"#089981\"]').click()")
        self.b.eval("var o=document.getElementById('dsOp'); o.value='70'; o.dispatchEvent(new Event('change'))")
        self.b.eval("document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
        # line width and style
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=width]').click()")
        self.b.eval("document.querySelectorAll('#dsPop .it')[2].click()")
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=lineStyle]').click()")
        self.b.eval("document.querySelectorAll('#dsPop .it')[1].click()")
        st = self.drawing(did)["style"]
        self.assertEqual((st["backgroundColor"], st["transparency"], st["fillBackground"], st["width"], st["lineStyle"]),
                         ("#089981", 30, True, 3, "dashed"))
        self.assertEqual(self.b.eval("WS.cells()[0].undo.length") - undo0, 4, "one undo step per change")
        self.flush()
        saved = {x["id"]: x for x in self.server_drawings()}[did]["style"]
        self.assertEqual((saved["backgroundColor"], saved["width"], saved["lineStyle"]), ("#089981", 3, "dashed"))
        # remembered for the tool: a new rectangle starts with it, also after a reload
        self.assertEqual(self.b.eval("WS.drawStyles().rectangle"),
                         {"backgroundColor": "#089981", "fillBackground": True, "transparency": 30, "width": 3, "lineStyle": "dashed"})
        nid = self.add_rect()
        ns = self.drawing(nid)["style"]
        self.assertEqual((ns["backgroundColor"], ns["width"], ns["lineStyle"]), ("#089981", 3, "dashed"))
        self.flush()
        self.b.eval("WS.flushAll()")
        time.sleep(1.0)
        self.open_page("r7ds", symbol=None)
        self.assertEqual(self.b.eval("WS.drawStyles().rectangle.width"), 3, "kept with the layout")
        # the plugin's own default carries the remembered style (control), its factory style does not: the setup
        # drawings are built from the factory style, so they never take the owner's look
        dflt, fact = self.b.eval("(function(){var D = window.LightweightChartsDrawing;"
                                 " return [D.defaultStyleFor('rectangle').lineStyle, D.factoryStyleFor('rectangle').lineStyle];})()")
        self.assertEqual((dflt, fact), ("dashed", "solid"))
        src = (Path(__file__).resolve().parent.parent / "assets" / "workstation" / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("DR.defaultStyleFor(", src, "the setup drawings must not read the remembered style")
        # lock, then delete from the bar
        self.b.eval(f"WS.cells()[0].dm.select(['{nid}'])")
        time.sleep(0.1)
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=lock]').click()")
        self.assertTrue(self.drawing(nid)["locked"])
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=delete]').click()")
        self.assertIsNone(self.drawing(nid))
        self.assertFalse(self.ds()["shown"])
        self.no_errors()

    def test_style_bar_is_off_while_a_tool_places_points(self):
        # found by test_round5_fixes (2026-12-10): the bar of the drawing just placed floated over the chart and took
        # the next tool's click, so the horizontal line was never placed
        self.open_page("r7dstool")
        did = self.add_rect()
        time.sleep(0.2)
        self.assertTrue(self.ds()["shown"])
        self.b.eval("WS.arm('horizontal-line')")
        self.assertFalse(self.ds()["shown"], "a tool armed: no bar")
        r = self.b.eval("(function(){var r=WS.cells()[0].chEl.getBoundingClientRect(); return [r.left + r.width * 0.4, r.top + r.height * 0.3];})()")
        n0 = self.b.eval("WS.cells()[0].dm.drawings().length")
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.b.mouse(kind, r[0], r[1], **({} if kind == "mouseMoved" else {"button": "left", "buttons": 1 if kind == "mousePressed" else 0, "clickCount": 1}))
        time.sleep(0.2)
        d = self.b.eval("(function(){var a=WS.cells()[0].dm.drawings(); return a[a.length-1];})()")
        self.assertEqual((self.b.eval("WS.cells()[0].dm.drawings().length"), d["kind"]), (n0 + 1, "horizontal-line"))
        self.b.eval("WS.arm(null)")
        self.b.eval(f"WS.cells()[0].dm.select(['{did}'])")
        time.sleep(0.1)
        self.assertTrue(self.ds()["shown"], "back once no tool is armed")
        self.no_errors()

    def test_settings_dialog_preview_cancel_apply_reset(self):
        self.open_page("r7dlg")
        did = self.add_rect()
        time.sleep(0.2)
        before = self.drawing(did)["style"]
        undo0 = self.b.eval("WS.cells()[0].undo.length")
        self.b.eval("WS.cells()[0].chEl.dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
        # round 8: the title also says the timeframe the drawing was drawn on
        self.assertEqual(self.b.eval("document.getElementById('mTitle').textContent"), "Rectangle · drawn on H1 · settings")
        self.b.eval("var w=document.querySelector('#mBody input[data-k=width]'); w.value='5'; w.dispatchEvent(new Event('input'))")
        self.assertEqual(self.drawing(did)["style"]["width"], 5, "shown at once")
        self.assertEqual(self.b.eval("WS.cells()[0].undo.length"), undo0, "a preview is not a change")
        self.b.eval("document.getElementById('dsCancel').click()")
        self.assertEqual(self.drawing(did)["style"], before, "Cancel puts it back")
        # Esc (the modal's own close) puts it back too
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=settings]').click()")
        self.b.eval("var w=document.querySelector('#mBody input[data-k=width]'); w.value='6'; w.dispatchEvent(new Event('input'))")
        self.b.key("Escape")
        self.assertTrue(self.b.eval("document.getElementById('modal').classList.contains('hide')"))
        self.assertEqual(self.drawing(did)["style"], before, "Esc puts it back")
        # Apply: one change, saved, remembered
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=settings]').click()")
        self.b.eval("var w=document.querySelector('#mBody input[data-k=width]'); w.value='4'; w.dispatchEvent(new Event('input'))")
        self.b.eval("document.getElementById('dsOk').click()")
        self.assertEqual(self.drawing(did)["style"]["width"], 4)
        self.assertEqual(self.b.eval("WS.cells()[0].undo.length") - undo0, 1)
        self.assertEqual(self.b.eval("WS.drawStyles().rectangle.width"), 4)
        self.b.eval("WS.cells()[0].undoStep(true)")
        self.assertEqual(self.drawing(did)["style"]["width"], before["width"], "one undo step back to the original")
        # Reset to default: the tool's own style, and new rectangles start with it again
        self.b.eval(f"WS.cells()[0].dm.select(['{did}'])")
        self.b.eval("document.querySelector('#dsBar .dsb[data-k=settings]').click()")
        self.b.eval("document.getElementById('dsReset').click()")
        self.assertIsNone(self.b.eval("WS.drawStyles().rectangle || null"))
        self.assertEqual(self.drawing(self.add_rect())["style"]["width"], before["width"])
        self.no_errors()

    # ---------------------------------------------------------------- the % scale's base line (owner, 2026-12-10 evening)
    def light_rows(self):
        """The largest share of one pane row in the base line's colour (#B2B5BE), over every row of the price pane."""
        import base64
        import io
        from PIL import Image
        g = self.b.eval("""(function(){var c=WS.cells()[0], r=c.chEl.getBoundingClientRect(), ch=c.chart;
          var xl = ch.options().leftPriceScale.visible ? ch.priceScale('left').width() : 0;
          return {left: r.left + xl, top: r.top, w: ch.timeScale().width(), h: ch.panes()[0].getHeight()};})()""")
        self.b.mouse("mouseMoved", 5, 5)                       # no crosshair over the pane
        time.sleep(0.4)
        img = Image.open(io.BytesIO(base64.b64decode(self.b.call("Page.captureScreenshot", format="png")["data"]))).convert("RGB")
        x0, x1 = int(g["left"]) + 4, int(g["left"] + g["w"]) - 4
        best = 0.0
        for y in range(int(g["top"]) + 2, int(g["top"] + g["h"]) - 2):
            hits = sum(1 for x in range(x0, x1, 2) if all(abs(a - b) <= 30 for a, b in zip(img.getpixel((x, y)), (178, 181, 190))))
            best = max(best, hits / len(range(x0, x1, 2)))
        return best

    def test_no_base_line_on_the_percent_scale(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("the pixel probe needs Pillow")
        self.open_page("r7base", tf="M15", symbol="XAUUSD")
        self.b.eval("WS.setScale(2)")
        self.b.eval("WS.idle()", timeout=30)
        self.assertEqual(self.b.eval("WS.cells()[0].series.priceScale().options().mode"), 2)
        off = self.b.eval("""(function(){var c=WS.cells()[0], out=[c.series.options().baseLineVisible];
          c.indSeries.forEach(function(o){ o.series.forEach(function(s){ out.push(s.options().baseLineVisible); }); });
          return out;})()""")
        self.assertGreaterEqual(len(off), 2, "the price series and at least one indicator line")
        self.assertEqual(set(off), {False})
        without = self.light_rows()
        # control: the library's default draws it, a light line across the pane at the first visible bar's price
        self.b.eval("WS.cells()[0].series.applyOptions({baseLineVisible: true})")
        self.b.eval("WS.cells()[0].chart.timeScale().scrollToPosition(-3, false)")
        withit = self.light_rows()
        print(f"\n  base line: the lightest pane row {without:.0%} without, {withit:.0%} with the library's default")
        self.assertGreater(withit, 0.6, "the probe sees the base line when it is drawn (else it tests nothing)")
        self.assertLess(without, 0.2)
        self.b.eval("WS.cells()[0].series.applyOptions({baseLineVisible: false}); WS.setScale(0)")
        self.no_errors()

    # ---------------------------------------------------------------- F5
    def bar_xy(self, i, field):
        return self.b.eval(f"(function(){{var c=WS.cells()[0]; return [c.chart.timeScale().logicalToCoordinate({i}) + c.chEl.getBoundingClientRect().left,"
                           f" c.series.priceToCoordinate(c.B.{field}[{i}]) + c.chEl.getBoundingClientRect().top];}})()")

    def click(self, x, y, modifiers=0):
        self.b.mouse("mouseMoved", x, y, modifiers=modifiers)
        self.b.mouse("mousePressed", x, y, button="left", buttons=1, clickCount=1, modifiers=modifiers)
        self.b.mouse("mouseReleased", x, y, button="left", buttons=0, clickCount=1, modifiers=modifiers)
        time.sleep(0.15)

    def ms(self):
        return self.b.eval("WS.measure().debug()")

    def check_measure(self, symbol, tf, pip, digits):
        self.open_page("r7ms" + symbol, tf=tf, symbol=symbol)
        self.b.eval("WS.cells()[0].chart.timeScale().applyOptions({barSpacing: 12}); WS.cells()[0].showLatest()")
        time.sleep(0.4)
        n = self.b.eval("WS.cells()[0].B.t.length")
        i, j = n - 40, n - 12
        B = self.b.eval(f"(function(){{var B=WS.cells()[0].B; return {{t:[B.t[{i}],B.t[{j}]], h:B.h[{i}], l:B.l[{j}]}};}})()")
        x, y = self.bar_xy(i, "h")
        self.click(x, y - 3, modifiers=8)                     # Shift+click, 3 px above the high: the magnet takes the high
        m = self.ms()
        self.assertTrue(m["active"] and not m["frozen"])
        self.assertEqual((m["a"]["t"], m["a"]["p"]), (B["t"][0], B["h"]))
        x2, y2 = self.bar_xy(j, "l")
        self.b.mouse("mouseMoved", x2, y2 + 2)
        time.sleep(0.2)
        live = self.ms()
        self.assertEqual((live["b"]["t"], live["b"]["p"]), (B["t"][1], B["l"]), "B follows the cursor")
        self.click(x2, y2 + 2)
        m = self.ms()
        self.assertTrue(m["frozen"])
        v, change = m["values"], B["l"] - B["h"]
        self.assertAlmostEqual(v["change"], change, places=10)
        self.assertAlmostEqual(v["pct"], change / B["h"] * 100, places=10)
        self.assertAlmostEqual(v["pips"], change / pip, places=6)
        self.assertEqual(v["points"], round(change * 10 ** digits))
        self.assertEqual(v["bars"], j - i)
        self.assertEqual(v["secs"], B["t"][1] - B["t"][0])
        self.assertTrue(m["text"][0].startswith("−"), m["text"])
        self.assertIn("pips", m["text"][1])
        self.assertIn(f"{j - i} bars", m["text"][2])
        self.assertIsNotNone(m["shown"], "drawn")
        self.b.mouse("mouseMoved", x2 + 40, y2 + 40)
        time.sleep(0.15)
        self.assertEqual(self.ms()["b"]["p"], B["l"], "fixed after the second click")
        self.click(x2 + 40, y2 + 40)                          # the third click clears
        self.assertFalse(self.ms()["active"])
        return x, y, B

    def test_measure_eurusd_5_digits(self):
        x, y, B = self.check_measure("EURUSD", "H1", 0.0001, 5)
        # control: the magnet off, the same click is not the high (so the magnet is what made it equal)
        self.b.eval("WS.state().magnet = 'off'; WS.cells().forEach(function(c){ c.dm.setMagnet('off'); })")
        self.click(x, y - 3, modifiers=8)
        self.assertNotEqual(self.ms()["a"]["p"], B["h"])
        self.b.key("Escape")
        self.assertFalse(self.ms()["active"], "Esc clears")
        self.b.eval("WS.state().magnet = 'weak'; WS.cells().forEach(function(c){ c.dm.setMagnet('weak'); })")
        # the ruler: one measure, a plain click starts it
        self.b.eval("document.querySelector('#tools button[data-act=measure]').click()")
        self.assertTrue(self.ms()["armed"])
        self.assertTrue(self.b.eval("document.querySelector('#tools button[data-act=measure]').classList.contains('on')"))
        self.click(x, y)
        m = self.ms()
        self.assertTrue(m["active"] and not m["armed"], "armed for one measure")
        self.b.key("Escape")
        # a drawing tool armed: Shift+click places the drawing's point, never a measure
        self.b.eval("WS.cells()[0].dm.setTool('trend-line')")
        self.click(x, y, modifiers=8)
        self.assertFalse(self.ms()["active"])
        self.b.eval("WS.cells()[0].dm.cancelPending(); WS.cells()[0].dm.setTool(null)")
        # a timeframe switch clears a measure
        self.click(x, y, modifiers=8)
        self.assertTrue(self.ms()["active"])
        self.b.eval("WS.desk().pickTF('H4')")
        self.b.wait("WS.debug().cells[0].tf === 'H4' && WS.debug().cells[0].busy <= 0", timeout=60)
        self.assertFalse(self.ms()["active"])
        self.no_errors()

    def test_measure_xauusd_2_digits(self):
        with urllib.request.urlopen(self.url + "api/symbols", timeout=20) as r:
            x = {s["symbol"]: s for s in json.loads(r.read())["symbols"]}["XAUUSD"]
        self.assertEqual(x["digits"], 2)
        self.check_measure("XAUUSD", "M15", x["pip"], x["digits"])
        self.no_errors()


# ------------------------------------------------------------------------------------------------- B3, the page
@unittest.skipUnless(HAVE_ADD and HAVE_BROWSER, "needs priceData (2026-12-08) and Microsoft Edge")
class AddCardPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = scratch_root(Path(tempfile.mkdtemp(prefix="chartlab_add7page_")))
        cls.sync = FakeSync()
        cls.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None, "terminal_open": False}
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False, live=cls.sync,
                                     keep_live_set=False)
        cls.runner = Runner()
        cls.srv.hooks["additions"] = adding.Additions(cls.tmp, spawn=cls.runner, ttl=0)
        cls.srv.hooks["open_terminal"] = lambda: {"started": False, "why": "never in a test"}
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1400, height=820, timeout=90).__enter__()
        cls.mod = pricedata.additions_module(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def text(self, sel):
        return self.b.eval(f"(function(){{var e=document.querySelector({json.dumps(sel)}); return e ? e.textContent : null;}})()")

    def test_check_steps_log_badge_stalled_failed(self):
        self.b.errors.clear()
        self.b.goto(self.url + "?win=add7&symbol=EURUSD&tf=H1")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.watch() && "
                    "WS.watch().debug().active && WS.watch().debug().addsOk === true", timeout=90)
        self.b.eval("WS.idle()", timeout=60)
        self.b.eval("document.querySelector('#side .tab[data-side=watch]').click()")
        self.b.eval("WS.watch().add('EURSEK'); WS.watch().add('ETHUSD')")
        self.b.wait("WS.watch().debug().states.EURSEK === 'missing'", timeout=10)
        # before the click: priceData's verdict. ETHUSD: the reason in a red box, no button; the search marks it ⊘
        self.b.eval("WS.watch().open('ETHUSD')")
        self.b.wait("document.getElementById('addNo')", timeout=10)
        self.assertIn("cannot be added by priceData's job", self.text("#addNo"))
        self.assertFalse(self.b.eval("!!document.getElementById('addGo')"))
        self.b.eval("document.getElementById('mClose').click(); WS.watch().openAdd()")
        self.b.eval("var q=document.getElementById('wlQ'); q.value='ETH'; q.dispatchEvent(new Event('input'))")
        self.assertTrue(self.b.eval("!!document.querySelector(\"#wlHits .hit[data-s='ETHUSD'] .cannot\")"))
        self.b.eval("var q=document.getElementById('wlQ'); q.value='EURSEK'; q.dispatchEvent(new Event('input'))")
        self.assertFalse(self.b.eval("!!document.querySelector(\"#wlHits .hit[data-s='EURSEK'] .cannot\")"))
        self.b.eval("WS.hidePop ? WS.hidePop() : document.body.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
        # EURSEK can be added: the check says what it becomes; the click shows the steps at once
        self.b.eval("WS.watch().open('EURSEK')")
        self.b.wait("document.getElementById('addGo') && !document.getElementById('addGo').disabled", timeout=10)
        self.assertIn("priceData can add it", self.text("#addOk"))
        self.assertEqual(self.runner.calls, [], "asking is not adding")
        self.b.eval("document.getElementById('addGo').click()")
        self.b.wait("document.querySelector(\"ol.addsteps li.running[data-state='queued']\")", timeout=10)
        self.assertEqual(len(self.runner.calls), 1)
        self.b.wait("WS.watch().debug().badge && WS.watch().debug().badge.indexOf('⬇ Adding EURSEK · queued') === 0", timeout=10)
        # the job runs: the step, its time and the expected one; the job's log
        run = Path("data") / "additions" / "EURSEK" / "20261210_150000"
        (self.tmp / run).mkdir(parents=True)
        (self.tmp / run / "job.log").write_text("15:00:01 EURSEK: [dumping] the nine timeframes\n", encoding="utf-8")
        self.mod.update(self.tmp, "EURSEK", "probing", why="FTMO's spec", run=str(run))
        self.mod.update(self.tmp, "EURSEK", "dumping", why="the nine timeframes of EURSEK from 2019")
        self.b.wait("document.querySelector(\"ol.addsteps li.running[data-state='dumping']\")", timeout=10)
        self.assertIn("of about 3 min", self.text("ol.addsteps li.running .tm"))
        self.assertTrue(self.b.eval("!!document.querySelector(\"ol.addsteps li.done[data-state='queued']\")"))
        self.assertTrue(self.b.eval("!!document.querySelector(\"ol.addsteps li.next[data-state='built']\")"))
        self.assertIn("[dumping] the nine timeframes", self.text("details.addlog pre"))
        self.assertTrue(self.b.eval("!!document.querySelector('#addProg .addbar')"))
        self.b.wait("WS.watch().debug().badge.indexOf('downloading from 2019') > 0", timeout=10)
        # the badge opens the card
        self.b.eval("document.getElementById('mClose').click()")
        self.b.eval("document.getElementById('stAdd').click()")
        self.b.wait("document.getElementById('addCard') && document.getElementById('addCard').dataset.s === 'EURSEK'", timeout=10)
        # nothing runs a queued request (no runner, no job, 40 s): "Start again" starts priceData's runner
        doc = self.mod.read_request(self.tmp, "EURSEK")
        old = _iso(datetime.now() - timedelta(seconds=40))
        doc.update(state="queued", label=self.mod.LABEL["queued"], updated_at=old,
                   history=[{"t": old, "state": "queued", "why": ""}])
        self.mod.status_path(self.tmp, "EURSEK").write_text(json.dumps(doc), encoding="utf-8")
        self.b.wait("document.getElementById('addStart')", timeout=10)
        self.assertIn("Nothing is running this request", self.text("#addProg .errbox"))
        self.b.eval("document.getElementById('addStart').click()")
        self.b.wait(f"WS.watch().debug().polling", timeout=10)
        deadline = time.time() + 10
        while len(self.runner.calls) < 2 and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(len(self.runner.calls), 2, "Start again = priceData's runner")
        # it fails at a gate: the step in red, the reason in a red box, the badge goes
        self.mod.update(self.tmp, "EURSEK", "verifying", why="files, structure, aggregates")
        self.mod.update(self.tmp, "EURSEK", "failed", why="audit gate: 3 weekend bars")
        self.b.wait("document.querySelector(\"ol.addsteps li.failed[data-state='verifying']\")", timeout=15)
        self.assertIn("audit gate: 3 weekend bars", self.text("#addProg .errbox"))
        self.assertTrue(self.b.eval("!!document.querySelector(\"ol.addsteps li.not_run[data-state='building']\")"))
        self.assertTrue(self.b.eval("!!document.getElementById('addGo')"), "Try again")
        self.b.wait("!WS.watch().debug().badge", timeout=10)
        self.assertEqual([e for e in self.b.errors if "status of 4" not in e], [])
