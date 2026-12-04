"""Round 4, the page (owner 2026-12-04): "do you have auto save of the drawings ... a haven't saved chart drawings or
changes before closing the tab ... essential drawings ... favourite feature".

What it proves, in headless Edge on priceData's real EURUSD with a temp workspace:

* a drawing whose save FAILS (the server refuses it) is kept in this browser, the status bar says "Not saved", the
  tab would ask before closing (the beforeunload handler cancels), the save is retried by itself and lands in the
  file once the server takes it - then "Saved", nothing kept, the tab closes without asking;
* a change the server never got (this browser's copy, as a closed tab leaves it) comes back when the page opens and
  is saved; when the file changed meanwhile, the conflict banner lets the owner choose and "Keep mine" saves it;
* favourite tools: the essentials bar by default; a star in a tool menu adds a tool; favourites are kept in the
  layout file and come back after a reload; a bar button arms its tool; the Alt shortcuts arm the essential tools
  (Alt+R still resets the chart, it arms nothing).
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

if pd is not None:
    from chartlab import server  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402

ESSENTIALS = ["trend-line", "horizontal-line", "horizontal-ray", "vertical-line", "rectangle", "fib-retracement",
              "long-position", "short-position", "text", "price-range"]
LEAVE = "(function(){var e=new Event('beforeunload',{cancelable:true}); window.dispatchEvent(e); return e.defaultPrevented;})()"


def key(code, k, shift=False):
    return ("window.dispatchEvent(new KeyboardEvent('keydown',{key:'%s',code:'%s',altKey:%s,shiftKey:%s,bubbles:true}))"
            % (k, code, "true", "true" if shift else "false"))


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean EURUSD and Microsoft Edge")
class SavesFavouritesPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_saves_"))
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
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.debug().cells[0].rev", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def file_drawings(self):
        p = self.tmp / "ws" / "drawings" / "EURUSD.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []

    def add_line(self, price):
        return self.b.eval("(function(p){var c=WS.cells()[0], n=c.B.t.length, t=c.B.t[n-20]+WS.debug().off;"
                           "c.dm.add({kind:'horizontal-line', points:[{time:t, price:p}]}); return c.dm.drawings().length;})(%r)" % price)

    def badge(self):
        return self.b.eval("WS.debug().save.badge")

    # ------------------------------------------------------------------ saves
    def test_1_a_failed_save_is_kept_retried_and_saved(self):
        self.open_page("tsave")
        n0 = len(self.file_drawings())
        ws = self.srv.workspace

        def refuse(*a, **k):
            raise RuntimeError("disk refused (test)")

        ws.put_drawings = refuse
        try:
            self.add_line(1.07777)
            self.b.wait("WS.debug().save.failed['d:EURUSD']", timeout=10)
            self.assertEqual(self.badge(), "⚠ Not saved")
            kept = self.b.eval("JSON.parse(localStorage.getItem('chartlab.ws.draw.EURUSD')).drawings.length")
            self.assertEqual(kept, n0 + 1)                               # kept in this browser
            self.assertTrue(self.b.eval(LEAVE))                          # the tab would ask before closing
            self.assertEqual(len(self.file_drawings()), n0)
        finally:
            del ws.put_drawings                                          # the server takes saves again
        self.b.wait("WS.debug().save.unsaved === 0 && WS.debug().save.badge === '✓ Saved'", timeout=20)   # retried by itself
        self.assertEqual(len(self.file_drawings()), n0 + 1)
        self.assertIsNone(self.b.eval("localStorage.getItem('chartlab.ws.draw.EURUSD')"))
        self.assertFalse(self.b.eval(LEAVE))
        self.assertEqual([e for e in self.b.errors if "status of 500" not in e], [])

    def test_2_a_change_the_server_never_got_comes_back(self):
        self.open_page("trest")
        rev = self.b.eval("WS.debug().cells[0].rev")
        mine = self.b.eval("(function(){var c=WS.cells()[0]; return c.exportDrawings();})()")
        mine = mine + [dict(mine[-1], id="restored-1") if mine else None]
        mine = [d for d in mine if d]
        mine[-1]["points"] = [dict(mine[-1]["points"][0], price=1.06666)]
        self.b.eval("localStorage.setItem('chartlab.ws.draw.EURUSD', JSON.stringify({drawings:%s, base:%s, t:Date.now(), win:'trest'}))"
                    % (json.dumps(mine), json.dumps(rev)))
        self.open_page("trest")                                          # the tab "comes back"
        self.b.wait("WS.debug().save.unsaved === 0 && WS.debug().save.badge === '✓ Saved' && "
                    "!localStorage.getItem('chartlab.ws.draw.EURUSD')", timeout=20)
        self.assertEqual([d["id"] for d in self.file_drawings()], [d["id"] for d in mine])
        self.assertEqual(self.b.eval("WS.debug().cells[0].drawings"), len(mine))
        # the file changed meanwhile (another window): the banner, and "Keep mine"
        extra = [dict(mine[0], id="restored-2")]
        self.b.eval("localStorage.setItem('chartlab.ws.draw.EURUSD', JSON.stringify({drawings:%s, base:'stale', t:Date.now(), win:'trest'}))"
                    % json.dumps(mine + extra))
        self.open_page("trest")
        self.b.wait("WS.debug().cells[0].conflict && WS.debug().save.failed['d:EURUSD']", timeout=15)
        self.b.eval("WS.cells()[0].banner.querySelector('button[data-a=mine]').click()")
        self.b.wait("WS.debug().save.unsaved === 0 && WS.debug().save.badge === '✓ Saved'", timeout=15)
        self.assertEqual([d["id"] for d in self.file_drawings()], [d["id"] for d in mine + extra])
        self.assertEqual(self.b.errors, [])

    # ------------------------------------------------------------------ favourites and shortcuts
    def test_3_favourite_tools_and_shortcuts(self):
        self.open_page("tfav")
        d = self.b.eval("WS.debug()")
        self.assertEqual((d["fav"], d["favButtons"], d["favBar"]), (ESSENTIALS, ESSENTIALS, True))
        # a star in the Lines menu adds Ray
        self.b.eval("document.querySelector(\"#tools button[data-g='lines']\").dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:20,clientY:60}))")
        self.b.eval("(function(){var it=[].filter.call(document.querySelectorAll('#pop .it'), function(x){return x.querySelector('.lb').textContent==='Ray';})[0];"
                    "it.querySelector('.star').click();})()")
        self.assertEqual(self.b.eval("WS.debug().favButtons")[-1], "ray")
        self.assertEqual(self.b.eval("[].filter.call(document.querySelectorAll('#pop .it'), function(x){return x.querySelector('.lb').textContent==='Ray';})[0].querySelector('.star').textContent"), "★")
        self.b.wait("WS.debug().save.badge === '✓ Saved'", timeout=10)
        lay = json.loads((self.tmp / "ws" / "layout.json").read_text(encoding="utf-8"))
        self.assertEqual(lay["favTools"], ESSENTIALS + ["ray"])
        self.open_page("tfav")                                           # kept after a reload
        self.assertEqual(self.b.eval("WS.debug().favButtons"), ESSENTIALS + ["ray"])
        # a bar button arms its tool; again disarms
        self.b.eval("document.querySelector(\"#favBar button[data-k='rectangle']\").click()")
        self.assertEqual(self.b.eval("WS.debug().tool"), "rectangle")
        self.assertTrue(self.b.eval("document.querySelector(\"#favBar button[data-k='rectangle']\").classList.contains('on')"))
        self.b.eval("document.querySelector(\"#favBar button[data-k='rectangle']\").click()")
        self.assertIsNone(self.b.eval("WS.debug().tool"))
        # the Alt shortcuts
        for code, k, shift, want in (("KeyT", "t", False, "trend-line"), ("KeyH", "h", False, "horizontal-line"),
                                     ("KeyJ", "j", False, "horizontal-ray"), ("KeyV", "v", False, "vertical-line"),
                                     ("KeyF", "f", False, "fib-retracement"), ("KeyR", "R", True, "rectangle")):
            self.b.eval(key(code, k, shift))
            self.assertEqual(self.b.eval("WS.debug().tool"), want, code)
        self.b.eval("window.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',code:'Escape',bubbles:true}))")
        self.assertIsNone(self.b.eval("WS.debug().tool"))
        self.b.eval(key("KeyR", "r"))                                    # Alt+R resets the chart: no tool
        self.assertIsNone(self.b.eval("WS.debug().tool"))
        # the bar hides and comes back from the star button
        self.b.eval("document.querySelector('#favBar .x').click()")
        self.assertFalse(self.b.eval("WS.debug().favBar"))
        self.b.eval("document.querySelector(\"#tools button[data-act='fav']\").click()")
        self.assertTrue(self.b.eval("WS.debug().favBar"))
        self.b.eval("WS.toggleFav('ray')")
        self.assertEqual(self.b.eval("WS.debug().favButtons"), ESSENTIALS)
        self.assertEqual(self.b.errors, [])


if __name__ == "__main__":
    unittest.main()
