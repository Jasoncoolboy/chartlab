"""Round 5 speed benchmark (docs/ROUND5_PLAN.md §3.2, §10): the same measurements before and after Phase 2.

    python tests/bench_round5.py [server] [node] [page] [timeframes] [watch] [add] [alerts] [setups] [--json out.json]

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


def bench_watch():
    """Round 5 Phase 4: the watchlist and the live set. The live layer's sync step with 33 / 13 / 2 symbols (priceData's
    own fake terminal: the ratio is the point, a real terminal's calls cost differently), adding and removing a symbol
    while it runs, the watchlist store, the catalogue at FTMO's size and the quotes of a list."""
    print("watchlist and live set (Phase 4)")
    import importlib.util
    import pandas as pd
    from chartlab import watchlists as WLM
    real = Path(r"C:\personalCode\tradingProjects\priceData")
    spec = importlib.util.spec_from_file_location("pricedata_test_live", real / "tests" / "test_live.py")
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    L = T.L
    L.SETTLE_S = 0
    every = list(L.SYMBOLS)
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_wl_"))
    try:
        truth = {s: T.truth_series(s, start="2026-11-28") for s in every}
        root = T.make_root(tmp, truth)
        core = [r["symbol"] for r in WLM.default_doc(every)["lists"][0]["rows"] if "symbol" in r]
        for name, syms in (("33 (all, as before)", every), ("13 (the default list)", core), ("2", core[:2])):
            fake = T.FakeMT5({**truth, **{L.broker_symbol(s): truth[s] for s in every}}, T.T0 + pd.Timedelta(seconds=90))
            clock = T.Clock()
            term = L.Terminal(mt5=fake, processes=lambda: [(1, L.TERMINAL)], kill=lambda pid: None)
            sync = L.LiveSync(root, syms, terminal=term, monotonic=clock)
            for _ in range(3):                                     # attach, probe, settle
                fake.now += pd.Timedelta(seconds=1); clock.t += 1; sync.step()

            def one():
                fake.now += pd.Timedelta(seconds=1); clock.t += 1; sync.step()
            put(f"live sync step, {name} symbols", med(one, 30))
            if name.startswith("13"):
                def add():
                    sync.set_symbols(core + ["EURJPY"])
                    sync.set_symbols(core)
                put("set_symbols: add one (open, probe 1,440 min) + remove it", med(add, 5))
            sync.stop()
            for f in (root / "data" / "live").glob("*/*_M1.parquet"):
                f.unlink()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_wl2_"))
    try:
        st = WLM.WatchlistStore(tmp, lambda: every)
        doc = WLM.default_doc(every)
        rev = st.put(doc, None)[1]
        put("watchlist store get (cached) / the keeper's read", med(lambda: st.get(), 200))
        put("watchlist store put (validate + atomic write)", med(lambda: st.put(doc, None), 20))
        cat = {"written": "x", "terminal": {}, "count": 1200,
               "symbols": [{"name": f"S{i:04d}", "description": "a stock CFD", "folder": "Stocks\\US", "group": "Stocks",
                            "digits": 2, "pricedata": None} for i in range(1167)]
               + [{"name": s, "description": s, "folder": "Forex", "group": "Forex", "digits": 5, "pricedata": s}
                  for s in every]}
        held = [{"symbol": s, "digits": 5} for s in every]
        put("catalog_view, 1,200 FTMO symbols", med(lambda: WLM.catalog_view(cat, held, core), 20))
        k = WLM.LiveSetKeeper(type("Sync", (), {"symbols": core, "set_symbols": lambda self, x: None})(),
                              lambda: WLM.symbols_of(st.get()[0]), lambda: every)
        put("keeper.apply, nothing to change (every 2 s)", med(k.apply, 200))
        fd = feeds.PriceDataFeed()
        fd.quotes(every)
        put("quotes(), the 13 of the default list, warm", med(lambda: fd.quotes(core), 20))
        put("quotes(), all 33 (the old watchlist), warm", med(lambda: fd.quotes(every), 20))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_alerts():
    """Round 5 Phase 6: the alert engine on priceData's real bars. One pass of the engine with a desk's worth of alerts and
    nothing new (what runs every 15 s, every second live); a catch-up pass that fires thousands (a server started after a
    gap: one config read and one log append per pass); the page's distance call; the log, paged and searched."""
    print("alerts (Phase 6)")
    from chartlab import alerts as AL
    fd = feeds.PriceDataFeed()
    m1 = fd.frame("EURUSD", "M1")
    last, t_end = float(m1.c[-1]), int(m1.t[-1])
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_al_"))
    try:
        st = AL.AlertStore(tmp / "alerts")
        core = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "XAUUSD"]
        eng = AL.AlertEngine(fd, st, lists=lambda name: core)
        info = fd.symbol_info
        def add(body):
            st.create(body, symbol_info=info)
        for k in range(100):                                       # price levels and zones, judged on M1
            add({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level", "price": round(last + 0.0050 + k * 1e-4, 5)}})
        for k in range(20):
            add({"symbol": "EURUSD", "cond": "enter", "geom": {"kind": "zone", "low": round(last + 0.02 + k * 1e-3, 5),
                                                                 "high": round(last + 0.0205 + k * 1e-3, 5)}})
        for tf in ("M15", "H1", "H4", "D1"):                        # indicator crosses at the close
            for a, b in ((9, 21), (20, 50), (50, 200)):
                add({"symbol": "EURUSD", "tf": tf, "cond": "cross", "geom": {"kind": "indicator",
                     "a": {"src": "ind", "id": "EMA", "params": {"length": a}}, "b": {"src": "ind", "id": "EMA", "params": {"length": b}}}})
            add({"symbol": "EURUSD", "tf": tf, "cond": "cross_up", "geom": {"kind": "indicator",
                 "a": {"src": "ind", "id": "RSI", "params": {"length": 14}}, "b": {"src": "value", "value": 70}}})
        for tf in ("D1", "W1", "MN"):                               # previous-period levels
            for lv in ("high", "low"):
                add({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "period", "tf": tf, "level": lv}})
        add({"symbol": "EURUSD", "cond": "move_up", "geom": {"kind": "move", "amount": 40, "unit": "pips", "minutes": 30}})
        add({"scope": {"list": "core"}, "cond": "cross", "repeat": "period", "geom": {"kind": "period", "tf": "D1", "level": "high"}})
        add({"scope": {"list": "core"}, "tf": "H1", "cond": "cross", "geom": {"kind": "indicator",
             "a": {"src": "ind", "id": "EMA", "params": {"length": 9}}, "b": {"src": "ind", "id": "EMA", "params": {"length": 21}}}})
        add({"cond": "time", "geom": {"kind": "time", "daily": "08:00", "tz": "Europe/London", "days": [0, 1, 2, 3, 4]}})
        n = len(st.alerts)
        now = t_end + 30
        t0 = time.perf_counter()
        eng.check(now)
        put(f"first pass, {n} alerts (cold: frames + indicators)", round((time.perf_counter() - t0) * 1000, 1))
        put(f"steady pass, {n} alerts, nothing new (every 15 s / 1 s live)", med(lambda: eng.check(now), 10))
        put("  distance snapshot (the page asks every 2 s live)", med(eng.snapshot, 20))
        # catch-up: 300 level alerts armed 2,000 M1 bars back, each re-arming on every cross
        st2 = AL.AlertStore(tmp / "alerts2")
        eng2 = AL.AlertEngine(fd, st2)
        since = int(m1.t[-2000])
        lo, hi = float(m1.l[-2000:].min()), float(m1.h[-2000:].max())
        for k in range(300):
            st2.create({"symbol": "EURUSD", "cond": "cross", "since": since, "repeat": "every", "cooldown_min": 1,
                        "geom": {"kind": "level", "price": round(lo + (hi - lo) * (k + 0.5) / 300, 5)}}, symbol_info=info)
        t0 = time.perf_counter()
        fired = eng2.check(now)
        put(f"catch-up pass: 300 alerts x 2,000 M1 bars -> {len(fired):,} fires", round((time.perf_counter() - t0) * 1000, 1))
        put("  log lines written", sum(1 for f in st2.folder.glob("events*.jsonl") for _ in open(f, encoding="utf-8")), "")
        put("  read_log: newest 100", med(lambda: st2.read_log(limit=100), 10))
        put("  read_log: search \"crossing\", failed only", med(lambda: st2.read_log(limit=100, q="crossing", failed=True), 10))
        put("  read_log: page from the middle", med(lambda: st2.read_log(before=len(fired) // 2, limit=100), 10))
        a = st.alerts[0]
        put("store edit (validate + atomic write)", med(lambda: st.update(a["id"], {"label": "x"}, symbol_info=info), 20))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bench_add():
    """Round 5 Phase 5: adding a symbol through priceData. What runs while ChartLab is open: the page's look at the
    requests (every 3 s while one is active, every 5 s while the terminal is closed), the popup's busy check (every
    poll of the terminal watch), the symbol list's stamp check, the registry's membership check and the package
    look-up (now under a lock); priceData's side: the registry refresh and the lock read the live layer makes while
    paused. The catalogue view at FTMO's size with the name map and the requests (Phase 4: 3.2 ms without them)."""
    print("adding a symbol (Phase 5)")
    from chartlab import adding, watchlists as WLM
    from test_round5_add import CATALOG
    real = pricedata.DEFAULT_ROOT
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_add_"))
    try:
        shutil.copytree(real / "price_data", tmp / "price_data", ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / "data" / "live").mkdir(parents=True)
        (tmp / "data" / "live" / "catalog.json").write_text(json.dumps(CATALOG), encoding="utf-8")
        mod = pricedata.additions_module(tmp)
        for name in ("EURSEK", "US100.cash"):
            mod.request_add(tmp, name, catalog=CATALOG)
        adds = adding.Additions(tmp, ttl=1.0)
        put("Additions.summary, fresh (2 requests, the lock, the MT5 process list)", med(lambda: adds.summary(fresh=True), 50))
        put("Additions.summary, cached (1 s)", med(lambda: adds.summary(), 200))
        put("busy_text (the popup's check), cached summary", med(lambda: adds.busy_text(), 200))
        jobs = pricedata.jobs_module(tmp)
        with jobs.job_lock(tmp, "add_symbol", "adding EURSEK", wait_s=0):
            put("jobs.current_job (the paused live layer's look, every few s)", med(lambda: jobs.current_job(tmp), 200))
            put("busy_text during a job, fresh", med(lambda: adds.busy_text(adds.summary(fresh=True)), 50))
        held = [{"symbol": s, "digits": 5} for s in pricedata.SYMBOLS]
        cat = {"written": "x", "terminal": {}, "count": 1200,
               "symbols": [{"name": f"S{i:04d}", "description": "a stock CFD", "folder": "Stocks\\US", "group": "Stocks",
                            "digits": 2, "pricedata": None} for i in range(1167)]
               + [{"name": pricedata.broker_names().get(s, s), "description": s, "folder": "Forex", "group": "Forex",
                   "digits": 5, "pricedata": s} for s in pricedata.SYMBOLS]}
        brokers, states = pricedata.broker_names(), adds.states()
        put("catalog_view, 1,200 FTMO symbols, with the name map and the requests",
            med(lambda: WLM.catalog_view(cat, held, None, brokers=brokers, adding=states), 20))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    reg = pricedata.registry_module()
    put("registry.refresh, nothing changed (one stat)", med(reg.refresh, 500))
    put("'EURSEK' in pricedata.SYMBOLS (the registry, refreshed)", med(lambda: "EURSEK" in pricedata.SYMBOLS, 500))
    put("pricedata.package(), loaded (the fast path)", med(lambda: pricedata.package(), 2000))
    fd = feeds.PriceDataFeed()
    t0 = time.perf_counter()
    fd.symbols()
    put("feed.symbols(), first (geometry from COST_MODELS / the registry)", round((time.perf_counter() - t0) * 1000, 3))
    put("feed.symbols(), again (the manifest's stamp unchanged)", med(fd.symbols, 200))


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


def bench_setups():
    """Round 5 Phase 7: the setups inbox. Publishing 5,000 rows (every check, then the atomic write), with UTC epochs
    and with FTMO server-time strings (what FTMO systems write: before the scalar path of 2026-12-09 this took 10.9 s);
    the listing of 201 files cold (each file read once) and cached (a poll: one stat per file); a 5,000-row file
    through the server, both clocks; the page in headless Edge: the 5,000-row list painted (200 rows at a time),
    filtered, the next page and a mark set."""
    print("setups (Phase 7)")
    import pandas as pd
    from chartlab import setups_io, sources
    fd = feeds.PriceDataFeed()
    fr = fd.frame("EURUSD", "M15")
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench_su_"))
    rows = []
    for i in range(5000):
        k = len(fr.t) - 6000 + i
        e, side = float(fr.c[k]), ("long" if i % 2 else "short")
        sg = 1 if side == "long" else -1
        rows.append({"id": f"b{i:05d}", "dir": side, "entry_time": int(fr.t[k]) + 60, "entry_price": round(e, 5),
                     "stop": round(e - sg * 0.002, 5), "target": round(e + sg * 0.004, 5),
                     "exit_time": int(fr.t[k + 3]), "exit_price": round(e + sg * 0.004 * (i % 3 - 1), 5),
                     "net": [2.0, -1.0, 0.0][i % 3], "net_unit": "R", "label": f"bench {i}"})
    kw = dict(clock="utc", symbol="EURUSD", timeframe="M15", workspace=tmp)
    srv_wall = sources.utc_to_ftmo_server(pd.to_datetime([r[k] for r in rows for k in ("entry_time", "exit_time")],
                                                          unit="s")).strftime("%Y-%m-%d %H:%M:%S")
    rows_ftmo = [dict(r, entry_time=srv_wall[2 * i], exit_time=srv_wall[2 * i + 1]) for i, r in enumerate(rows)]
    srv = None
    try:
        put("publish 5,000 rows (checks + atomic write)",
            med(lambda: setups_io.publish("bench", "big", rows, date="2026-12-09", **kw), 3))
        put("publish 5,000 rows, FTMO server-time strings (clock ftmo)",
            med(lambda: setups_io.publish("bench", "bigftmo", rows_ftmo, date="2026-12-09",
                                          **dict(kw, clock="ftmo")), 3))
        for i in range(200):
            setups_io.publish(f"sys{i % 4}", f"study{i:03d}", rows[i:i + 50], date=f"2026-11-{1 + i % 28:02d}", **kw)
        put("inbox listing, 201 files, cold (every file read)", med(lambda: setups_io.Inbox(tmp).listing(), 3))
        box = setups_io.Inbox(tmp)
        box.listing()
        put("inbox listing, 201 files, a poll (cached, one stat each)", med(box.listing, 9))
        srv = server.make_server(0, workspace=tmp, alert_engine=False, feed=fd)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}/"

        def get(path):
            with urllib.request.urlopen(base + path, timeout=60) as r:
                return r.read()
        put("GET /api/setups (201 files, cached)", med(lambda: get("api/setups"), 9))
        put("GET one 5,000-row file (parse + JSON)", med(lambda: get("api/setups/bench/2026-12-09_big"), 5))
        put("GET one 5,000-row FTMO-clock file (parse + JSON)", med(lambda: get("api/setups/bench/2026-12-09_bigftmo"), 5))
        a = json.loads(get("api/setups/bench/2026-12-09_big"))["setups"]
        b = json.loads(get("api/setups/bench/2026-12-09_bigftmo"))["setups"]
        assert [(x["entry_time"], x["exit_time"]) for x in a] == [(x["entry_time"], x["exit_time"]) for x in b], \
            "the FTMO strings must reach the page as the same UTC instants"
        from test_live_feed import HAVE_BROWSER
        if not HAVE_BROWSER:
            print("  (no browser)")
            return
        from cdp import Browser
        with Browser(width=1500, height=900, timeout=120) as b:
            b.goto(base + "?win=benchsu&symbol=EURUSD&tf=M15&setups=bench/2026-12-09_big")
            b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.setupsUi()", timeout=120)
            b.wait("WS.setups().list.length === 5000", timeout=60)
            b.eval("WS.idle()", timeout=60)
            r = b.eval(SETUPS_JS, timeout=120)
            for k, v in r.items():
                put(f"page: {k}", v, "rows" if k.startswith("rows") else "ms")
    finally:
        if srv:
            srv.shutdown()
            srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


SETUPS_JS = """(function(){
  function sel(id, v){ var e=document.getElementById(id); e.value=v; e.dispatchEvent(new Event('change', {bubbles:true})); }
  function time(fn, n){ var xs=[]; for (var i=0;i<n;i++){ var t0=performance.now(); fn(); document.getElementById('setList').offsetHeight; xs.push(performance.now()-t0); }
    xs.sort(function(a,b){return a-b;}); return Math.round(xs[xs.length>>1]*1000)/1000; }
  var out = {};
  document.querySelector('#side .tab[data-side=setups]').click();
  out['the 5,000-row list painted (the first 200 rows drawn)'] = time(function(){ sel('setSide','long'); sel('setSide',''); }, 5);
  out['filter: one side (2,500 of 5,000)'] = time(function(){ sel('setSide','long'); }, 5);
  sel('setSide','');
  out['filter: a result (1,667 of 5,000)'] = time(function(){ sel('setRes','win'); }, 5);
  sel('setRes','');
  out['rows in the DOM after a full paint'] = document.querySelectorAll('#setList .su').length;
  out['the next 200 rows appended (scrolled to the end)'] = time(function(){ var m=document.getElementById('setMore'); if (m) m.click(); }, 5);
  out['rows in the DOM after 5 more pages'] = document.querySelectorAll('#setList .su').length;
  var a = document.querySelector("#setList .su[data-k='3'] .mk a[data-m='good']");
  out['a mark set (the row redrawn; the save runs after)'] = time(function(){ a = document.querySelector("#setList .su[data-k='3'] .mk a[data-m='good']"); a.click(); }, 4);
  return out;
})()"""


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
        {"server": bench_server, "node": bench_node, "page": bench_page, "timeframes": bench_timeframes,
         "watch": bench_watch, "add": bench_add, "alerts": bench_alerts, "setups": bench_setups}[w]()
    if out:
        out.write_text(json.dumps(OUT, indent=1), encoding="utf-8")
