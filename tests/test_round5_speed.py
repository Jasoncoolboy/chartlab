"""Round 5, Phase 2 (speed, docs/ROUND5_PLAN.md §3.2): faster, and every bar still exactly the bar priceData holds.

* the disk frame cache returns arrays bit-identical to a fresh load (native, built, pre-clean); it is not used when
  a source file, the manifest or the conversion code changed, nor when the file is damaged or fails the checks a
  fresh load makes (planted controls: a rewritten parquet, a truncated file, a file with times going backwards);
* priceData's symbol list is read once per manifest version (``pricedata.symbols``) and an unknown name still fails;
* the M1 kept for building holds several symbols (alternating two symbols on built timeframes loads each M1 once);
* binary bars (``&fmt=bin``) decode, in Python and in core.js, to exactly the JSON answer;
* HTTP/1.1 keep-alive: many requests on one connection, and a refused write's unread body never leaks into the
  next request on that connection;
* the page's tail updates (live minute, forming bar, replay step) leave the chart and every indicator series exactly
  as a full rebuild would, in candles, Heikin Ashi and line, and cost a fraction of the rebuild.
"""
from __future__ import annotations

import http.client
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, make_root, pd  # noqa: E402

if pd is not None:
    import numpy as np
    from chartlab import feeds, pricedata, server  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


def decode(buf: bytes) -> dict:
    """An independent reader of feeds.pack_binary (written from its docstring)."""
    hl = struct.unpack_from("<I", buf, 0)[0]
    head = json.loads(buf[4:4 + hl].decode("utf-8"))
    off = 4 + hl
    for name, n in head.pop("arrays"):
        arr = np.frombuffer(buf, dtype="<f8", count=n, offset=off).tolist()
        off += 8 * n
        if "." in name:
            g, k = name.split(".", 1)
            head.setdefault(g, {})[k] = arr
        else:
            head[name] = arr
    assert off == len(buf), (off, len(buf))
    return head


def same_frame(a, b) -> bool:
    return all(np.array_equal(getattr(a, k), getattr(b, k)) for k in ("t", "o", "h", "l", "c", "v")) and \
        a.pre_clean_until == b.pre_clean_until and a.t.dtype == b.t.dtype


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class DiskCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_cache_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cached_frames_are_bit_identical(self):
        cases = [("EURUSD", "M1", False), ("EURUSD", "H1", False), ("GBPUSD", "H2", False), ("XAUUSD", "M20", False),
                 ("GBPUSD", "M15", True), ("EURUSD", "H3", True)]
        first = feeds.PriceDataFeed(cache_dir=self.tmp)
        fresh = {c: first._base_frame(*c) for c in cases}
        self.assertEqual(first.disk_hits, 0)
        second = feeds.PriceDataFeed(cache_dir=self.tmp)
        for c in cases:
            got = second._base_frame(*c)
            self.assertTrue(same_frame(got, fresh[c]), c)
            plain = feeds.PriceDataFeed()._base_frame(*c)             # no cache at all
            self.assertTrue(same_frame(got, plain), c)
        self.assertEqual(second.disk_hits, len(cases))
        self.assertIsNotNone(fresh[("GBPUSD", "M15", True)].pre_clean_until, "pre-clean years are in that frame")

    def test_a_changed_or_damaged_source_is_never_served_from_the_cache(self):
        root = self.tmp / "pd"
        make_root(root, days=20, cut_hours=24)
        cache = self.tmp / "cache"
        f1 = feeds.PriceDataFeed(root, cache_dir=cache)
        h1 = f1._base_frame("EURUSD", "H1", False)
        h2 = f1._base_frame("EURUSD", "H2", False)
        n_h1, n_h2 = len(h1.t), len(h2.t)
        # 1. priceData rewrites H1 (the last 5 bars gone): the next feed reads the new file, not the cache
        p = root / "data" / "clean" / "EURUSD" / "EURUSD_H1.parquet"
        pd.read_parquet(p).iloc[:-5].to_parquet(p)
        f2 = feeds.PriceDataFeed(root, cache_dir=cache)
        self.assertEqual(len(f2._base_frame("EURUSD", "H1", False).t), n_h1 - 5)
        # 2. M1 rewritten: the BUILT frame is rebuilt too (its stamp holds M1 and every native file)
        p1 = root / "data" / "clean" / "EURUSD" / "EURUSD_M1.parquet"
        m1 = pd.read_parquet(p1)
        m1.iloc[:-600].to_parquet(p1)
        f3 = feeds.PriceDataFeed(root, cache_dir=cache)
        self.assertLess(len(f3._base_frame("EURUSD", "H2", False).t), n_h2)
        self.assertEqual(f3.disk_hits, 0)
        # 3. a truncated cache file: rebuilt, no error
        npz = cache / "EURUSD_H1_clean.npz"
        npz.write_bytes(npz.read_bytes()[:1000])
        f4 = feeds.PriceDataFeed(root, cache_dir=cache)
        self.assertEqual(len(f4._base_frame("EURUSD", "H1", False).t), n_h1 - 5)
        self.assertEqual(f4.disk_hits, 0)
        # 4. a file with the right stamp but times going backwards fails the load checks
        fr = f4._base_frame("EURUSD", "H1", False)
        bad = feeds._Frame(None, fr.stamp)
        bad.t, bad.o, bad.h, bad.l, bad.c, bad.v = fr.t.copy(), fr.o, fr.h, fr.l, fr.c, fr.v
        bad.t[10], bad.t[11] = bad.t[11], bad.t[10]
        bad.pre_clean_until = None
        bad.save(npz, f4._stamp_key(fr.stamp, ("EURUSD", "H1", False)))
        f5 = feeds.PriceDataFeed(root, cache_dir=cache)
        self.assertTrue(np.all(np.diff(f5._base_frame("EURUSD", "H1", False).t) > 0))
        self.assertEqual(f5.disk_hits, 0)
        # control: the same file with the times in order IS served (so the check above is what refused it)
        bad.t = fr.t
        bad.save(npz, f5._stamp_key(fr.stamp, ("EURUSD", "H1", False)))
        f6 = feeds.PriceDataFeed(root, cache_dir=cache)
        f6._base_frame("EURUSD", "H1", False)
        self.assertEqual(f6.disk_hits, 1)
        # 5. other conversion code: a cache file made by it is ignored
        with mock.patch.object(feeds, "CODE_KEY", "something-else"):
            f7 = feeds.PriceDataFeed(root, cache_dir=cache)
            f7._base_frame("EURUSD", "H1", False)
            self.assertEqual(f7.disk_hits, 0)

    def test_disk_cache_is_capped(self):
        f = feeds.PriceDataFeed(cache_dir=self.tmp, disk_cache_bytes=1)
        f._base_frame("EURUSD", "H4", False)
        f._base_frame("EURUSD", "D1", False)
        self.assertEqual(len(list(self.tmp.glob("*.npz"))), 1, "over the cap only the newest file stays")


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class FeedSpeedTest(unittest.TestCase):
    def test_symbol_list_cached_and_unknown_names_refused(self):
        syms = pricedata.symbols()
        self.assertGreaterEqual(len(syms), 33)
        self.assertIn("EURJPY", syms)
        t0 = time.perf_counter()
        for _ in range(200):
            pricedata.parquet_path("EURJPY", "M1")
        self.assertLess((time.perf_counter() - t0) / 200, 0.002, "a name check no longer parses the manifest")
        with self.assertRaises(ValueError) as cm:
            pricedata.parquet_path("NOTASYM", "M1")
        self.assertIn("EURJPY", str(cm.exception), "the error lists priceData's own symbols")

    def test_m1_kept_for_several_symbols(self):
        f = feeds.PriceDataFeed()
        real = pricedata.load_frame
        calls = []

        def spy(sym, tf, **kw):
            if tf == "M1" and kw.get("clock") == "server":
                calls.append(sym)
            return real(sym, tf, **kw)
        with mock.patch.object(pricedata, "load_frame", spy):
            for sym, tf in (("EURUSD", "H2"), ("GBPUSD", "H2"), ("EURUSD", "M20"), ("GBPUSD", "M20")):
                f.bars(sym, tf, limit=10)
        self.assertEqual(calls, ["EURUSD", "GBPUSD"])

    def test_quotes_for_every_symbol_are_cheap_once_warm(self):
        f = feeds.PriceDataFeed()
        f.quotes()
        t0 = time.perf_counter()
        q = f.quotes()
        self.assertLess(time.perf_counter() - t0, 0.05)          # 107 ms before (a manifest parse per symbol)
        self.assertGreaterEqual(len(q), 33)


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class LiveExtensionReuseTest(unittest.TestCase):
    def test_built_live_bars_equal_with_the_feeds_m1(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_lext_"))
        try:
            make_root(tmp, days=30, cut_hours=80)
            m1 = pricedata.load_frame("EURUSD", "M1", root=tmp, clock="server")
            n = 0
            for tf in pricedata.BUILT_RULES:
                built = pricedata._m1_build(m1, tf, None, None, "server",
                                            until=pricedata.complete_until("EURUSD", m1.index[-1], tmp))
                after = built.index[-1]
                a = pricedata.live_extension("EURUSD", tf, after, tmp)
                b = pricedata.live_extension("EURUSD", tf, after, tmp, clean_m1=m1)
                pd.testing.assert_frame_equal(a, b, check_freq=False, obj=tf)
                n += len(a)
            self.assertGreater(n, 500, "the live layer holds bars for every built timeframe")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class BinaryAndKeepAliveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_bin_"))
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def conn(self):
        return http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)

    def get(self, c, path, method="GET", body=None, headers=None):
        h = {"Host": f"127.0.0.1:{self.port}"}
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r, r.read()

    def test_binary_equals_json(self):
        c = self.conn()
        for q in ("/api/bars?symbol=EURUSD&tf=M1&limit=5000", "/api/bars?symbol=XAUUSD&tf=H2&limit=3000&before=1767225600",
                  "/api/range?symbol=GBPUSD&tf=M15&from=1735689600&to=1738368000",
                  "/api/bins?symbol=EURUSD&tfs=M15,H1,H4,D1,W1,MN&from=1741219200&to=1741910400",
                  "/api/bars?symbol=EURUSD&tf=M5&limit=0"):
            rj, bj = self.get(c, q)
            rb, bb = self.get(c, q + "&fmt=bin")
            self.assertEqual(rj.status, rb.status, q)
            if rj.status != 200:                    # an error stays JSON either way
                self.assertTrue(rb.getheader("Content-Type").startswith("application/json"), q)
                self.assertEqual(json.loads(bb), json.loads(bj))
                continue
            self.assertEqual(rb.getheader("Content-Type"), "application/octet-stream")
            self.assertEqual(decode(bb), json.loads(bj), q)
            self.assertLess(len(bb), len(bj) * 1.6, q)
        c.close()

    @unittest.skipUnless(NODE, "needs node")
    def test_core_js_decodes_the_server_bytes(self):
        c = self.conn()
        q = "/api/bins?symbol=EURUSD&tfs=H1,D1&from=1741219200&to=1741392000"
        _, bj = self.get(c, q)
        _, bb = self.get(c, q + "&fmt=bin")
        c.close()
        f = self.tmp / "bars.bin"
        f.write_bytes(bb)
        js = ("const C=require(process.argv[1]);const b=require('fs').readFileSync(process.argv[2]);"
              "const ab=b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength);process.stdout.write(JSON.stringify(C.decodeBin(ab)));")
        r = subprocess.run([NODE, "-e", js, str(ROOT / "assets" / "workstation" / "core.js"), str(f)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), json.loads(bj))

    def test_keep_alive_and_unread_bodies(self):
        c = self.conn()
        r, _ = self.get(c, "/api/info")
        self.assertEqual(r.version, 11)
        sock = c.sock
        for _ in range(30):
            r, b = self.get(c, "/api/quotes?symbols=EURUSD")
            self.assertEqual(r.status, 200)
        self.assertIs(c.sock, sock, "30 requests on the one connection")
        # a write refused before its body is read (cross-origin): the body must not become the next request
        junk = b"GET /api/info HTTP/1.1\r\nHost: x\r\n\r\n" * 3
        r, b = self.get(c, "/api/layout", "PUT", junk, {"Origin": "http://evil.example", "Content-Type": "application/json"})
        self.assertEqual(r.status, 403)
        r, b = self.get(c, "/api/symbols")
        self.assertEqual(r.status, 200)
        self.assertIn("symbols", json.loads(b))
        # a DELETE with a body, a GET with a body
        r, _ = self.get(c, "/api/alerts/nope", "DELETE", b'{"x": 1}', {"Content-Type": "application/json"})
        r, b = self.get(c, "/api/info", "GET", b"0123456789")
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(b)["version"], server.__version__)
        c.close()


TAIL_JS = r"""(function (style, steps) {
  var c = WS.cells()[0], B = c.B, step = c.B.t[1] - c.B.t[0];
  c.cfg.style = style; c.makeSeries();
  c.cfg.inds = [{id:'EMA',params:{length:50},on:true,color:'#f7a21b'},{id:'BB',params:{length:20,mult:2},on:true,color:'#2962ff'},
    {id:'RSI',params:{length:14},on:true,color:'#e91e63'},{id:'MACD',params:{fast:12,slow:26,signal:9},on:true,color:'#26a69a'},
    {id:'VOL',params:{},on:true,color:'#888'}];
  c.rebuildInds();
  var s = 11; function rnd() { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; }
  c.liveForm = null;
  var tTail = 0, nTail = 0;
  for (var k = 0; k < steps; k++) {
    var n = B.t.length, last = B.t[n - 1], px = B.c[n - 1], j;
    if (c.liveForm != null && rnd() < 0.35) {          // the forming bar completes, the next one starts
      j = { t: [last], o: [B.o[n-1]], h: [B.h[n-1]], l: [B.l[n-1]], c: [B.c[n-1]], v: [B.v[n-1] + 1], more: false,
            forming: { t: last + step, o: px, h: px, l: px, c: px, v: 1 } };
    } else if (c.liveForm == null) {
      j = { t: [], o: [], h: [], l: [], c: [], v: [], more: false, forming: { t: last + step, o: px, h: px, l: px, c: px, v: 1 } };
    } else {                                           // the forming bar ticks
      var np = px + (rnd() - 0.5) * 0.001, f = { t: last, o: B.o[n-1], h: Math.max(B.h[n-1], np), l: Math.min(B.l[n-1], np), c: np, v: B.v[n-1] + 1 };
      j = { t: [], o: [], h: [], l: [], c: [], v: [], more: false, forming: f };
    }
    var t0 = performance.now(); c.liveApply(j); tTail += performance.now() - t0; nTail++;
  }
  function snap() {
    return { bars: c.series.data().map(function (b) { return [b.time, b.open, b.high, b.low, b.close, b.value]; }),
      inds: c.indSeries.map(function (o) { return o.series.map(function (x) { return x.data().map(function (p) { return [p.time, p.value, p.color || null]; }); }); }) };
  }
  var tail = __SNAP__ ? snap() : null, t1 = performance.now();
  c.setData(true);
  var tFull = performance.now() - t1, full = __SNAP__ ? snap() : null;
  return { tail: tail, full: full, n: B.t.length, tailMs: tTail / nTail, fullMs: tFull };
})('__STYLE__', __STEPS__)"""


def tail_js(style: str, steps: int, snap: bool = True) -> str:
    return (TAIL_JS.replace("__STYLE__", style).replace("__STEPS__", str(int(steps)))
            .replace("__SNAP__", "true" if snap else "false"))


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean EURUSD and Microsoft Edge")
class TailUpdatePageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_tail_"))
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1300, height=800, timeout=120).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open(self, win, tf="M1"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf={tf}")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=120)
        self.b.eval("WS.idle()", timeout=60)
        self.b.eval("WS.setLayout('1')")
        self.b.eval("WS.idle()", timeout=60)

    def test_tail_updates_equal_a_full_rebuild(self):
        self.open("r5tail", "M5")
        for style in ("candles", "heikin", "line"):
            r = self.b.eval(tail_js(style, 120), timeout=300)
            self.assertEqual(len(r["tail"]["bars"]), r["n"], style)
            self.assertEqual(r["tail"]["bars"], r["full"]["bars"], f"{style}: the chart's bars after tail updates")
            self.assertEqual(r["tail"]["inds"], r["full"]["inds"], f"{style}: indicator series after tail updates")
        # planted controls: a tail update that skips the indicators, or bars, must be caught by this comparison
        self.b.eval("WS.cells()[0].updateIndsTail = function () { return true; }")
        r = self.b.eval(tail_js("candles", 40), timeout=300)
        self.assertNotEqual(r["tail"]["inds"], r["full"]["inds"], "control: indicators left behind are detected")
        self.b.eval("delete WS.cells()[0].updateIndsTail; WS.cells()[0].barAt = function (i) {"
                    " var b = Object.getPrototypeOf(this).barAt.call(this, i); b.close = b.open; return b; }")
        r = self.b.eval(tail_js("candles", 40), timeout=300)
        self.assertNotEqual(r["tail"]["bars"], r["full"]["bars"], "control: a wrong tail bar is detected")
        self.b.eval("delete WS.cells()[0].barAt")
        self.assertEqual(self.b.errors, [])

    def test_binary_bars_on_the_page_equal_json(self):
        self.open("r5binpage", "H1")
        same = self.b.eval("""(async function(){
          var c = WS.cells()[0], u = '/api/bars?symbol=EURUSD&tf=H1&limit=3000';
          var j = await (await fetch(u)).json(), B = c.B;
          return ['t','o','h','l','c','v'].every(function (k) { return JSON.stringify(j[k]) === JSON.stringify(B[k]); });
        })()""", timeout=60)
        self.assertTrue(same, "the chart loaded through &fmt=bin holds exactly the JSON bars")

    def test_a_completed_bar_on_100k_bars_costs_a_fraction_of_a_rebuild(self):
        self.open("r5tailspeed", "M1")
        self.b.eval("WS.cells()[0].page(-1, null, 97000)", timeout=120)
        self.b.wait("WS.cells()[0].B.t.length >= 99000", timeout=120)
        r = self.b.eval(tail_js("candles", 30, snap=False), timeout=300)
        self.assertGreater(r["n"], 99000)
        self.assertLess(r["tailMs"] * 5, r["fullMs"], f"tail {r['tailMs']:.1f} ms vs rebuild {r['fullMs']:.1f} ms")


if __name__ == "__main__":
    unittest.main()
