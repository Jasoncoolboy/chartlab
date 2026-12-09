"""Round 6 Phase 3 (v0.17.0): static pages in closable tabs (``pages.py``, ``assets/workstation/pages.js``).

What is proven (docs/ROUND6_PLAN.md section 5):
* The server keeps a page (raw HTML) or renders a spec ``.json`` (checked: a bad spec is refused by name), serves it
  at ``/pages/<id>.html`` with a ``sandbox`` Content-Security-Policy, lists it with the exports, deletes it; the same
  file twice is one page; not-HTML, empty, too big, another origin, a bad id and a path outside the folder are refused.
* The page (headless browser, a temp workspace and a free port, never the owner's):
  - opening (a dropped file, Export), switching and closing pages leaves the desk's drawings and alerts files
    byte-identical and its layout identical but for ``pages``; the desk's keys do nothing while a page is in front
    (Delete on a selected drawing, Shift+B);
  - a PLANTED page that tries to write the layout and add an alert from inside its frame is refused: both files stay
    as they were. Control (power): the same requests from the desk itself (same origin) do go through;
  - live bars that arrive while a page is in front are NOT painted then (the chart is marked) and are on the chart at
    once when Charts is in front again;
  - tabs come back after a reload; ``?page=<id>`` opens one;
  - a EURUSD page shows 5 decimals; a ~30 MB page opens (timed).
"""
from __future__ import annotations

import http.client
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_live_feed as LF  # noqa: E402
import test_round6_stream as RS  # noqa: E402  (LiveRoot, PassSync)

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None

if pd is not None:
    LF._load_package()
    from chartlab import feeds, pages, pricedata, server  # noqa: E402

HTML = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>{t}</title></head>"
        "<body style='background:#fff'><h1 id='h'>{t}</h1><script>{js}</script></body></html>")
SPEC = {"symbol": "EURUSD", "defaultTimeframe": "H1", "precision": 5,
        "timeframes": {"H1": {"time": [1767225600 + 3600 * i for i in range(5)],
                              "open": [1.1, 1.10012, 1.10021, 1.10005, 1.1003],
                              "high": [1.10019, 1.10031, 1.10029, 1.10034, 1.10041],
                              "low": [1.09991, 1.10003, 1.09998, 1.09997, 1.10022],
                              "close": [1.10012, 1.10021, 1.10005, 1.1003, 1.10027]}}}


def page_html(title, js=""):
    return HTML.format(t=title, js=js).encode("utf-8")


class Http:
    def __init__(self, port):
        self.port = port

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, dict(r.getheaders()), data

    def json(self, method, path, body=None, headers=None):
        st, h, data = self.req(method, path, body, headers)
        return st, json.loads(data) if data and h.get("Content-Type", "").startswith("application/json") else data


# ================================================================================================ the server
@unittest.skipIf(pd is None, "needs pandas")
class PagesApiTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_pages_api_"))
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.h = Http(cls.srv.server_address[1])

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_a_page_is_kept_served_sandboxed_listed_and_deleted(self):
        raw = page_html("kept")
        st, j = self.h.json("POST", "/api/pages?name=My%20setups.html&kind=html", raw)
        self.assertEqual(st, 200, j)
        self.assertTrue(j["id"].startswith("My_setups_"))
        self.assertEqual((j["url"], j["size"]), (f"/pages/{j['id']}.html", len(raw)))
        st, j2 = self.h.json("POST", "/api/pages?name=My%20setups.html", raw)
        self.assertEqual(j2["id"], j["id"], "the same file twice is one page")
        st, hdr, body = self.h.req("GET", j["url"])
        self.assertEqual((st, body), (200, raw))
        self.assertEqual(hdr["Content-Security-Policy"], pages.CSP)
        self.assertNotIn("allow-same-origin", pages.CSP)
        st, lst = self.h.json("GET", "/api/pages")
        self.assertIn((j["id"], "My_setups"), [(p["id"], p["name"]) for p in lst["pages"]])
        self.assertIn("exports", lst)
        st, d = self.h.json("DELETE", f"/api/pages/{j['id']}")
        self.assertEqual((st, d), (200, {"deleted": True}))
        self.assertEqual(self.h.req("GET", j["url"])[0], 404)
        self.assertEqual(self.h.json("DELETE", f"/api/pages/{j['id']}")[1], {"deleted": False})

    def test_a_spec_is_rendered_and_a_bad_one_refused_by_name(self):
        st, j = self.h.json("POST", "/api/pages?name=spec.json", json.dumps(SPEC).encode())
        self.assertEqual(st, 200, j)
        self.assertEqual(j["kind"], "spec")
        st, _, body = self.h.req("GET", j["url"])
        self.assertIn(b"lightweight-charts", body)                 # the library inlined
        self.assertIn(b"1.10027", body)
        bad = {**SPEC, "timeframes": {"H1": {**SPEC["timeframes"]["H1"], "close": [1.0]}}}
        st, j = self.h.json("POST", "/api/pages?name=bad.json", json.dumps(bad).encode())
        self.assertEqual(st, 400)
        self.assertIn("the spec is refused", j["error"])
        self.assertIn("close", j["error"])

    def test_refusals(self):
        for name, raw, want in (("x.html", b"just text", "not an HTML page"), ("x.html", b"", "empty"),
                                ("x.json", b"{not json", "not JSON"), ("x.html", b"\xff\xfe<html>", "UTF-8")):
            st, j = self.h.json("POST", f"/api/pages?name={name}", raw)
            self.assertEqual(st, 400, name)
            self.assertIn(want, j["error"])
        with mock.patch.object(pages, "PAGE_MAX", 1000):
            st, j = self.h.json("POST", "/api/pages?name=big.html", b"<html>" + b"x" * 2000)
            self.assertEqual(st, 413)
        st, j = self.h.json("POST", "/api/pages?name=x.html", page_html("o"), {"Origin": "null"})
        self.assertEqual(st, 403, "a sandboxed frame's write (Origin: null) is refused")
        for path, code in (("/pages/..%2Fsecret.html", (400, 404)), ("/pages/a%20b.html", (400,)), ("/pages/..%2Fsecret.html", (400,)),
                           ("/pages/lib/evil.js", (404,)), ("/pages/nope_12345678.html", (404,))):
            self.assertIn(self.h.req("GET", path)[0], code, path)
        st, hdr, body = self.h.req("GET", "/pages/lib/lightweight-charts.standalone.production.js")
        self.assertEqual(st, 200)
        self.assertGreater(len(body), 100_000)


# ================================================================================================ the page
@unittest.skipUnless(LF.HAVE_DATA and LF.HAVE_BROWSER, "needs priceData's clean EURUSD and a browser")
class PagesPageTest(RS.LiveRoot, unittest.TestCase):
    hold = 300

    @classmethod
    def setUpClass(cls):
        cls.make("chartlab_pages_page_")
        cls.write_live(cls.cut)
        cls.sync = RS.PassSync()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.ws = cls.tmp / "ws"
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.ws, alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]
        cls.url = f"http://127.0.0.1:{cls.port}/"
        cls.h = Http(cls.port)
        cls.b = LF.Browser(width=1400, height=850, timeout=120).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    want = LF.LivePageTest.want
    wait_equal = LF.LivePageTest.wait_equal

    def setUp(self):
        self.sync.f = None
        self.go(self.cut)
        self.b.errors.clear()

    def open(self, win, tf="H1", extra=""):
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf={tf}{extra}")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.pages()", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def drop(self, name, html):
        self.b.eval("(function (h, n) { var dt = new DataTransfer(); dt.items.add(new File([h], n, {type: 'text/html'}));"
                    "document.dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true})); })"
                    f"({json.dumps(html)}, {json.dumps(name)})")

    def pg(self):
        return self.b.eval("WS.pages().debug()")

    def saved(self, timeout=20):
        self.b.wait("WS.debug().save.pending.length === 0 && !WS.debug().save.inflight", timeout=timeout)

    def key(self, k, code):
        self.b.eval("window.dispatchEvent(new KeyboardEvent('keydown', {key: %s, code: %s, bubbles: true}))"
                    % (json.dumps(k), json.dumps(code)))

    def modal_open(self):
        return not self.b.eval("document.getElementById('modal').classList.contains('hide')")

    def files(self, win):
        """The desk's own files: the window's layout but for its tabs and save stamp, the drawings, the alerts."""
        lay = json.loads((self.ws / "layout.json").read_text(encoding="utf-8"))
        w = {k: v for k, v in lay["windows"][win].items() if k not in ("pages", "t")}
        others = {k: v for k, v in lay["windows"].items() if k != win}
        return {"window": w, "others": others, "favTools": lay.get("favTools"),
                "drawings": (self.ws / "drawings" / "EURUSD.json").read_bytes(),
                "alerts": (self.ws / "alerts" / "alerts.json").read_bytes()}

    def settle(self):
        self.saved()
        time.sleep(1.2)
        self.b.pump(0.3)
        self.saved()

    def test_open_switch_close_touch_nothing_on_the_desk(self):
        win = "pg_iso"
        self.open(win)
        # the owner's things on the desk: a drawing (selected) and an alert
        self.b.eval("(function(){var c=WS.cells()[0], n=c.B.t.length; c.dm.add({kind:'horizontal-line', points:"
                    "[{time:c.B.t[n-5]+WS.debug().off, price:c.B.c[n-5]}]}); var a=c.dm.drawings();"
                    "c.dm.select([a[a.length-1].id]);})()")
        st, j = self.h.json("POST", "/api/alerts", json.dumps({"symbol": "EURUSD", "tf": "M1", "cond": "cross",
                                                                "geom": {"kind": "level", "price": 1.2}}).encode(),
                            {"Content-Type": "application/json"})
        self.assertEqual(st, 200, j)
        self.settle()
        before = self.files(win)
        n_draw = self.b.eval("WS.debug().cells[0].drawings")
        # open a dropped file: its tab is in front
        self.drop("dropped page.html", page_html("dropped").decode())
        self.b.wait("WS.pages().debug().tabs.length === 1 && WS.pages().debug().front", timeout=20)
        front = self.pg()["front"]
        self.b.wait("WS.pages().debug().opened[%s].loaded !== null" % json.dumps(front), timeout=20)
        self.assertTrue(self.b.eval("document.body.classList.contains('pageFront')"))
        self.assertTrue(self.b.eval("getComputedStyle(document.querySelector('#pages iframe.on')).visibility === 'visible'"))
        self.assertEqual(self.b.eval("document.querySelector('#pages iframe.on').getAttribute('sandbox')"),
                         "allow-scripts allow-downloads allow-popups")
        # the desk's keys while a page is in front: nothing happens (the controls below show they act otherwise)
        self.assertEqual(self.b.eval("WS.cells()[0].dm.selection().length"), 1)
        self.key("Delete", "Delete")
        self.key("/", "Slash")
        self.b.pump(0.3)
        self.assertEqual(self.b.eval("WS.debug().cells[0].drawings"), n_draw, "Delete did not act on the hidden desk")
        self.assertFalse(self.modal_open(), "/ opened no dialog over the page")
        # a top-bar control brings the charts to the front before it acts
        self.b.eval("document.getElementById('btnGoto').click()")
        self.assertIsNone(self.pg()["front"])
        self.assertTrue(self.modal_open())
        self.key("Escape", "Escape")
        # Export opens its page in a second tab
        self.b.eval("document.getElementById('btnExport').click()")
        self.b.wait("WS.pages().debug().tabs.length === 2 && WS.pages().debug().front.indexOf('export_') === 0",
                    timeout=60)
        for _ in range(3):                                    # switch back and forth
            self.b.eval("WS.pages().show(null)")
            self.b.eval("WS.pages().show(%s)" % json.dumps(front))
        self.b.eval("WS.pages().show(null)")
        self.settle()
        lay = json.loads((self.ws / "layout.json").read_text(encoding="utf-8"))
        self.assertEqual(len(lay["windows"][win]["pages"]), 2, "open tabs are kept with the window's layout")
        for t in self.pg()["tabs"]:
            self.b.eval("WS.pages().close(%s)" % json.dumps(t["id"]))
        self.assertEqual((self.pg()["frames"], self.b.eval("document.querySelectorAll('#pages iframe').length")), ([], 0))
        self.assertTrue(self.b.eval("document.getElementById('pageTabs').classList.contains('hide')"))
        self.settle()
        after = self.files(win)
        self.assertEqual(after["drawings"], before["drawings"], "the drawings file is byte-identical")
        self.assertEqual(after["alerts"], before["alerts"], "the alerts file is byte-identical")
        self.assertEqual(after["window"], before["window"], "the window's layout is the same but for its tabs")
        self.assertEqual((after["others"], after["favTools"]), (before["others"], before["favTools"]))
        self.assertEqual(self.b.eval("WS.debug().cells[0].drawings"), n_draw)
        # controls (power): with the desk in front the same keys do act
        self.key("/", "Slash")
        self.assertTrue(self.modal_open(), "control: / opens the indicators dialog")
        self.key("Escape", "Escape")
        self.key("Delete", "Delete")
        self.assertEqual(self.b.eval("WS.debug().cells[0].drawings"), n_draw - 1, "control: Delete removes the drawing")
        self.assertEqual([e for e in self.b.errors if e.startswith("exception")], [])

    # A planted page: it waits for "go" (sent once its own tab is saved, so the files can be compared byte for
    # byte), then tries to overwrite the layout, add an alert, read the layout and read the desk's storage.
    PLANT = """
      var out = {};
      function done(k, v) { out[k] = String(v); if (Object.keys(out).length === 4) parent.postMessage({planted: out}, '*'); }
      function go() {
        fetch('/api/layout', {method: 'PUT', headers: {'Content-Type': 'application/json'},
                              body: JSON.stringify({windows: {}, favTools: []})})
          .then(function (r) { done('put', r.status); }, function (e) { done('put', 'refused: ' + e); });
        fetch('/api/alerts', {method: 'POST', headers: {'Content-Type': 'text/plain'},
                              body: JSON.stringify({symbol: 'EURUSD', tf: 'M1', cond: 'cross', geom: {kind: 'level', price: 1.3}})})
          .then(function (r) { done('post', r.status); }, function (e) { done('post', 'refused: ' + e); });
        fetch('/api/layout').then(function (r) { return r.text(); })
          .then(function (t) { done('read', 'read ' + t.length); }, function (e) { done('read', 'refused: ' + e); });
        try { done('storage', 'read ' + (localStorage.length)); } catch (e) { done('storage', 'refused: ' + e.name); }
      }
      window.addEventListener('message', function (e) { if (e.data === 'go') go(); });
      parent.postMessage({ready: true}, '*');
    """

    def test_planted_page_cannot_write_or_read_the_desk(self):
        win = "pg_plant"
        self.open(win)
        self.b.eval("window.__planted = null; window.__ready = false; window.addEventListener('message', function (e) "
                    "{ if (e.data && e.data.planted) window.__planted = e.data.planted; if (e.data && e.data.ready) window.__ready = true; });")
        self.drop("planted.html", page_html("planted", self.PLANT).decode())
        self.b.wait("window.__ready && WS.pages().debug().tabs.length === 1", timeout=30)
        self.settle()
        lay0 = (self.ws / "layout.json").read_bytes()
        alp = self.ws / "alerts" / "alerts.json"
        al0 = alp.read_bytes() if alp.exists() else None
        self.b.eval("document.querySelector('#pages iframe.on').contentWindow.postMessage('go', '*')")
        self.b.wait("window.__planted !== null", timeout=30)
        got = self.b.eval("window.__planted")
        print("\n  planted page:", got)
        for k in ("put", "post", "read", "storage"):
            self.assertTrue(got[k].startswith("refused"), (k, got))
        self.b.pump(0.5)
        self.assertEqual((self.ws / "layout.json").read_bytes(), lay0, "the layout file is byte-identical")
        self.assertEqual(alp.read_bytes() if alp.exists() else None, al0, "no alert was added")
        # control (power): the same writes from the desk's own origin do go through
        lay_now = self.h.json("GET", "/api/layout")[1]["layout"]
        ctl = self.b.eval(
            "(function (lay) { return Promise.all([fetch('/api/layout', {method: 'PUT', headers: {'Content-Type': "
            "'application/json'}, body: JSON.stringify(lay)}).then(function (r) { return r.status; }), "
            "fetch('/api/alerts', {method: 'POST', headers: {'Content-Type': 'text/plain'}, body: JSON.stringify("
            "{symbol: 'EURUSD', tf: 'M1', cond: 'cross', geom: {kind: 'level', price: 1.3}})}).then(function (r) "
            "{ return r.status; })]); })(%s)" % json.dumps(lay_now), timeout=30)
        self.assertEqual(ctl, [200, 200], "control: from the desk's own origin the same writes go through")
        self.assertNotEqual(alp.read_bytes(), al0)

    def test_live_bars_while_a_page_is_in_front(self):
        tf = "M5"
        self.open("pg_live", tf)
        self.wait_equal(tf, 60)
        self.drop("front.html", page_html("front").decode())
        self.b.wait("WS.pages().debug().front", timeout=20)
        n0 = self.b.eval("WS.debug().cells[0].bars")
        last0 = self.b.eval("WS.debug().cells[0].lastBar")
        for k, ha in self.plan()[:6]:                          # bars and ticks arrive while the page is in front
            self.go(k, ha)
            self.b.pump(0.4)
        self.b.pump(1.5)
        self.assertEqual(self.b.eval("WS.debug().cells[0].bars"), n0, "nothing painted behind the page")
        self.assertEqual(self.b.eval("WS.debug().cells[0].lastBar"), last0)
        self.assertTrue(self.b.eval("WS.debug().live.dirty[0]"), "the chart is marked to catch up")
        t0 = time.perf_counter()
        self.b.eval("WS.pages().show(null)")
        got = self.wait_equal(tf, 60, timeout=5)
        ms = (time.perf_counter() - t0) * 1000
        self.assertGreater(got["count"], n0)
        self.assertLess(ms, 2500, "caught up at once, not at the next poll")
        print(f"\n  back on the charts: live bars caught up in {ms:.0f} ms")

    def test_tabs_come_back_after_a_reload_and_page_in_the_url(self):
        win = "pg_reload"
        self.open(win)
        self.drop("one.html", page_html("one").decode())
        self.b.wait("WS.pages().debug().tabs.length === 1", timeout=20)
        self.drop("two.html", page_html("two").decode())
        self.b.wait("WS.pages().debug().tabs.length === 2", timeout=20)
        ids = [t["id"] for t in self.pg()["tabs"]]
        self.saved()
        self.open(win)
        self.assertEqual([t["id"] for t in self.pg()["tabs"]], ids)
        self.assertIsNone(self.pg()["front"], "after a reload the desk is in front")
        self.open(win, extra=f"&page={ids[0]}")
        self.assertEqual(self.pg()["front"], ids[0])
        self.assertFalse(self.b.eval("document.getElementById('pageTabs').classList.contains('hide')"))

    def test_a_five_digit_page_and_a_30mb_page(self):
        spec = pricedata.build_spec("EURUSD", ["M15"], max_bars=400, clock="ftmo", tz="MYT")
        st, j = self.h.json("POST", "/api/pages?name=eurusd.json", json.dumps(spec).encode())
        self.assertEqual(st, 200, j)
        self.b.goto(self.url.rstrip("/") + j["url"])                  # the page on its own (still sandboxed)
        self.b.wait("window.ChartLab && ChartLab.debug().ready !== false && "
                    "document.querySelector('#legend .vals')", timeout=60)
        vals = self.b.eval("document.querySelector('#legend .vals').textContent")
        import re
        nums = re.findall(r"\d+\.\d+", vals)
        self.assertTrue(nums and all(len(x.split(".")[1]) == 5 for x in nums[:4]), vals)
        # ~30 MB: a real M1 + M5 spec (a page carries at most 300,000 bars of one timeframe), opened in a tab
        big = pricedata.build_spec("EURUSD", ["M1", "M5", "M15"], max_bars=300_000, clock="ftmo", tz="MYT")
        raw = json.dumps(big).encode()
        t0 = time.perf_counter()
        st, j = self.h.json("POST", "/api/pages?name=big.json", raw)
        up = time.perf_counter() - t0
        self.assertEqual(st, 200, j)
        self.assertGreater(j["size"], 28_000_000, j["size"])
        self.open("pg_big")
        self.b.eval(f"WS.pages().open({json.dumps({'id': j['id'], 'name': 'big', 'url': j['url']})})")
        self.b.wait(f"WS.pages().debug().opened[{json.dumps(j['id'])}].loaded !== null", timeout=120)
        load_ms = self.pg()["opened"][j["id"]]["loaded"]
        print(f"\n  a {j['size'] / 1e6:.1f} MB page ({len(raw) / 1e6:.1f} MB spec): kept + rendered in {up:.1f} s, "
              f"opened in its tab in {load_ms / 1000:.1f} s")
        self.assertEqual([e for e in self.b.errors if e.startswith("exception")], [])


if __name__ == "__main__":
    unittest.main()
