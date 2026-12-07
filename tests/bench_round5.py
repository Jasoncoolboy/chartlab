"""Round 5 speed benchmark (docs/ROUND5_PLAN.md §3.2, §10): the same measurements before and after Phase 2.

    python tests/bench_round5.py [server] [node] [page] [timeframes] [--json out.json]

server: priceData feed and HTTP; node: core.js indicators on 100,000 bars; page: the chart's live and replay updates in
headless Edge. Real priceData bars, a temp workspace, a free port (never the owner's). Not a unit test: numbers vary by
machine, the ratios are what matter. Each figure is the median of several runs.
"""
from __future__ import annotations

import http.client
import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(HERE))

from chartlab import feeds, pricedata, server  # noqa: E402

OUT: dict = {}


def med(fn, n=5):
    xs = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        xs.append((time.perf_counter() - t0) * 1000)
    return round(statistics.median(xs), 3)


def put(key, val, unit="ms"):
    OUT[key] = val
    print(f"  {key:58s} {val:>12,} {unit}" if isinstance(val, (int, float)) else f"  {key:58s} {val}")


def bench_server():
    print("server / feed")
    t0 = time.perf_counter()
    fd = feeds.PriceDataFeed()
    fd.bars("EURUSD", "M1", limit=3000)
    put("first open EURUSD M1 (cold feed), 3,000 bars", round((time.perf_counter() - t0) * 1000, 1))
    t0 = time.perf_counter()
    fd.bars("GBPUSD", "H1", limit=3000)
    put("first open GBPUSD H1 (cold), 3,000 bars", round((time.perf_counter() - t0) * 1000, 1))
    fd.bars("EURUSD", "M1", limit=100_000)
    put("warm EURUSD M1 100,000 bars (feed.bars)", med(lambda: fd.bars("EURUSD", "M1", limit=100_000)))
    body = fd.bars("EURUSD", "M1", limit=100_000)
    put("  JSON encode of those bars", med(lambda: json.dumps(body, separators=(",", ":"), allow_nan=False)))
    put("  JSON bytes", len(json.dumps(body, separators=(",", ":")).encode()), "B")
    if hasattr(feeds, "pack_binary"):
        rawb = fd.bars("EURUSD", "M1", limit=100_000, raw=True)
        put("  binary encode of those bars", med(lambda: feeds.pack_binary(rawb)))
        put("  binary bytes", len(feeds.pack_binary(rawb)), "B")
    # built timeframes on two symbols, alternating (the M1 cache held one symbol)
    fd2 = feeds.PriceDataFeed()
    t0 = time.perf_counter()
    fd2.bars("EURUSD", "H2", limit=3000)
    put("first open EURUSD H2 (built from M1)", round((time.perf_counter() - t0) * 1000, 1))
    t0 = time.perf_counter()
    fd2.bars("GBPUSD", "H2", limit=3000)
    put("first open GBPUSD H2 (built from M1)", round((time.perf_counter() - t0) * 1000, 1))
    t0 = time.perf_counter()
    fd2.bars("EURUSD", "M20", limit=3000)
    put("then EURUSD M20 (built; EURUSD M1 again)", round((time.perf_counter() - t0) * 1000, 1))
    put("parquet_path('EURJPY', 'M1') x 100", med(lambda: [pricedata.parquet_path("EURJPY", "M1") for _ in range(100)], 3))
    fd3 = feeds.PriceDataFeed()
    t0 = time.perf_counter()
    q = fd3.quotes()
    put(f"quotes(), every symbol ({len(q)}), cold", round((time.perf_counter() - t0) * 1000, 1))
    put("quotes(), every symbol, warm", med(lambda: fd3.quotes()))
    put("quotes(['EURUSD','XAUUSD']), warm", med(lambda: fd3.quotes(["EURUSD", "XAUUSD"])))

    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_"))
    srv = server.make_server(0, workspace=tmp / "ws", alert_engine=False, feed=fd)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        url = f"http://127.0.0.1:{port}/api/quotes?symbols=EURUSD"
        urllib.request.urlopen(url).read()
        put("200 x GET /api/quotes, a new connection each", med(lambda: [urllib.request.urlopen(url).read() for _ in range(200)], 3))

        def keep():
            c = http.client.HTTPConnection("127.0.0.1", port)
            for _ in range(200):
                c.request("GET", "/api/quotes?symbols=EURUSD", headers={"Host": f"127.0.0.1:{port}"})
                r = c.getresponse()
                r.read()
                if r.getheader("Connection", "").lower() == "close" or r.version == 10:
                    c.close()
                    c = http.client.HTTPConnection("127.0.0.1", port)
            c.close()
        put("200 x GET /api/quotes, one client trying keep-alive", med(keep, 3))
        u = f"http://127.0.0.1:{port}/api/bars?symbol=EURUSD&tf=M1&limit=100000"
        put("GET /api/bars EURUSD M1 limit=100000 (JSON), warm", med(lambda: urllib.request.urlopen(u).read(), 3))
        ub = u + "&fmt=bin"
        try:
            r = urllib.request.urlopen(ub)
            if r.headers.get("Content-Type", "").startswith("application/octet-stream"):
                put("GET /api/bars ... &fmt=bin, warm", med(lambda: urllib.request.urlopen(ub).read(), 3))
        except Exception:                                    # noqa: BLE001 - not there before Phase 2
            pass
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


def bench_timeframes():
    """Round 5 Phase 3: any timeframe. The fold (timeframes.build) against MT5's own (aggregate_m1) on the same M1, the
    first open of each new timeframe (a fresh feed, an empty disk cache, then the disk cache), and the replay heads."""
    print("timeframes (Phase 3)")
    from chartlab import timeframes
    m1 = pricedata.load_frame("EURUSD", "M1", clock="server")
    put(f"EURUSD M1 rows folded", len(m1), "rows")
    put("aggregate_m1(M1, H2) (MT5's built timeframes)", med(lambda: pricedata.aggregate_m1(m1, "H2"), 3))
    put("timeframes.build(M1, H2) (the same bars)", med(lambda: timeframes.build(m1, "H2"), 3))
    put("timeframes.build(M1, M7)", med(lambda: timeframes.build(m1, "M7"), 3))
    d1 = pricedata.load_frame("EURUSD", "D1", clock="server")
    mn = pricedata.load_frame("EURUSD", "MN", clock="server")
    put("timeframes.build(D1, D2)", med(lambda: timeframes.build(d1, "D2")))
    put("timeframes.build(MN, MN3)", med(lambda: timeframes.build(mn, "MN3")))
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_tf_"))
    try:
        fd = feeds.PriceDataFeed(cache_dir=tmp)
        for tf in ("MN3", "Y1", "D2", "W2", "H5", "M7"):
            t0 = time.perf_counter()
            fd.bars("EURUSD", tf, limit=3000)
            put(f"first open EURUSD {tf} (fresh feed, empty disk cache)", round((time.perf_counter() - t0) * 1000, 1))
        fd2 = feeds.PriceDataFeed(cache_dir=tmp)
        for tf in ("MN3", "M7"):
            t0 = time.perf_counter()
            fd2.bars("EURUSD", tf, limit=3000)
            put(f"first open EURUSD {tf} (new feed, from the disk cache)", round((time.perf_counter() - t0) * 1000, 1))
        fr1 = fd2.frame("EURUSD", "M1")
        a = int(fr1.t[-60 * 24 * 50])
        put("bins(MN3, Y1) 40 days, with heads", med(lambda: fd2.bins("EURUSD", ["MN3", "Y1"], a, a + 40 * 86400, raw=True)))
        put("  of which the heads", med(lambda: fd2._heads("EURUSD", [a + 60], {"MN3": [a - 40 * 86400], "Y1": [a - 300 * 86400]}, False)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


NODE_BENCH = r"""
const C = require(process.argv[1]);
let s = 7, p = 1.1; const rnd = () => { s = (s * 1103515245 + 12345) % 2147483648; return s / 2147483648; };
const n = 100000, b = { t: [], o: [], h: [], l: [], c: [], v: [] };
for (let i = 0; i < n; i++) { const o = p, c = p + (rnd() - 0.5) * 0.002; b.t.push(i * 60); b.o.push(o);
  b.h.push(Math.max(o, c) + rnd() * 0.0008); b.l.push(Math.min(o, c) - rnd() * 0.0008); b.c.push(c); b.v.push(1); p = c; }
const out = {};
for (const id of Object.keys(C.INDICATORS)) {
  const ind = C.INDICATORS[id]; ind.calc(b, ind.params);
  const xs = []; for (let k = 0; k < 7; k++) { const t0 = process.hrtime.bigint(); ind.calc(b, ind.params); xs.push(Number(process.hrtime.bigint() - t0) / 1e6); }
  xs.sort((a, b) => a - b); out[id] = +xs[3].toFixed(3);
}
console.log(JSON.stringify(out));
"""


def bench_node():
    print("node: core.js indicators on 100,000 bars")
    node = shutil.which("node")
    if not node:
        print("  (no node)")
        return
    r = subprocess.run([node, "-e", NODE_BENCH, str(ROOT / "assets" / "workstation" / "core.js")],
                       capture_output=True, text=True, timeout=300)
    for k, v in json.loads(r.stdout).items():
        put(f"indicator {k} (default params)", v)


PAGE_JS = r"""(function (n) {
  var c = WS.cells()[0], B = c.B, step = 60, xs = [], ys = [], zs = [];
  function med(a) { a = a.slice().sort(function (p, q) { return p - q; }); return +a[a.length >> 1].toFixed(3); }
  c.liveForm = null;
  for (var k = 0; k < n; k++) {
    var last = B.t[B.t.length - 1], px = B.c[B.c.length - 1];
    // a bar completes and the next one starts forming
    var j = { t: [], o: [], h: [], l: [], c: [], v: [], more: false,
      forming: { t: last + step, o: px, h: px + 1e-4, l: px - 1e-4, c: px, v: 1 } };
    if (c.liveForm != null) { j.t = [last]; j.o = [B.o[B.o.length-1]]; j.h = [B.h[B.h.length-1]]; j.l = [B.l[B.l.length-1]]; j.c = [px]; j.v = [1];
      j.forming.t = last + step; }
    var t0 = performance.now(); c.liveApply(j); xs.push(performance.now() - t0);
    // then the forming bar ticks 5 times
    for (var m = 0; m < 5; m++) {
      var f = Object.assign({}, j.forming, { c: px + (m - 2) * 1e-5, h: px + 2e-4 });
      var j2 = { t: [], o: [], h: [], l: [], c: [], v: [], more: false, forming: f };
      var t1 = performance.now(); c.liveApply(j2); ys.push(performance.now() - t1);
    }
  }
  var t2 = performance.now(); c.setData(true); zs.push(performance.now() - t2);
  return { bars: B.t.length, completed: med(xs), tick: med(ys), full: med(zs) };
})(%d)"""


def bench_page():
    print("page: live updates on one chart (headless Edge)")
    from test_live_feed import HAVE_BROWSER
    if not HAVE_BROWSER:
        print("  (no browser)")
        return
    from cdp import Browser
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_"))
    srv = server.make_server(0, workspace=tmp / "ws", alert_engine=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        with Browser(width=1300, height=800, timeout=120) as b:
            for bars in (3000, 100_000):
                b.goto(url + f"?win=bench{bars}&symbol=EURUSD&tf=M1")
                b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=120)
                b.eval("WS.idle()", timeout=60)
                b.eval("WS.setLayout('1')")
                b.eval("WS.idle()", timeout=60)
                b.eval("(function(){var c=WS.cells()[0]; c.cfg.inds=[{id:'EMA',params:{length:50},on:true,color:'#f7a21b'},"
                       "{id:'BB',params:{length:20,mult:2},on:true,color:'#2962ff'},{id:'RSI',params:{length:14},on:true,color:'#e91e63'}];"
                       "c.rebuildInds();})()")
                if bars > 3000:
                    b.eval("WS.cells()[0].page(-1, null, %d)" % (bars - 3000), timeout=120)
                    b.wait("WS.cells()[0].B.t.length >= %d" % (bars - 10), timeout=120)
                r = b.eval(PAGE_JS % 20, timeout=300)
                put(f"live: a bar completes, {r['bars']:,} bars, EMA+BB+RSI", r["completed"])
                put(f"live: the forming bar ticks, {r['bars']:,} bars", r["tick"])
                put(f"full rebuild (setData), {r['bars']:,} bars", r["full"])
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    which = args or ["server", "node", "page"]
    out = None
    if "--json" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--json") + 1])
        which = [a for a in which if a != str(out) and a != sys.argv[sys.argv.index("--json") + 1]]
    for w in which:
        {"server": bench_server, "node": bench_node, "page": bench_page, "timeframes": bench_timeframes}[w]()
    if out:
        out.write_text(json.dumps(OUT, indent=1), encoding="utf-8")
