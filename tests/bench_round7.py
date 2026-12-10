"""Round 7 timings on this PC (docs/ROUND7_PLAN.md section 2): a timeframe switch, click to bars on the chart, in
headless Edge on the REAL priceData root, read-only, a scratch workspace and a free port (never the owner's).

    python tests/bench_round7.py tf [--live] [--burst 3] [--layout 4] [--sym XAUUSD]

``--live``: a stub live layer (no terminal, writes nothing) that passes once a second, so the push stream and the
live tails run; ``--burst N`` drops the feed's live-extension cache every N seconds, as each new closed minute does
for every live symbol. Prints each switch (ms on screen, the requests it made) and the server's own timings and
stalls (``/api/info`` ``timing``).
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))
from chartlab import feeds, pricedata, server  # noqa: E402
from cdp import Browser  # noqa: E402


class StubLive:
    def __init__(self, root):
        self.root = Path(root)
        self.status = {"state": "live", "why": "stub", "integrity": "ok", "server_now": None, "terminal_open": True}
        self.term = SimpleNamespace(info={"login": 1, "server": "stub"})
        self.n = 0
        self._last = {}
        threading.Thread(target=self._passes, daemon=True).start()

    def _passes(self):
        while True:
            time.sleep(1.0)
            self.n += 1

    def wait_pass(self, after=None, timeout=1.0):
        t0 = time.monotonic()
        while self.n == after and time.monotonic() - t0 < timeout:
            time.sleep(0.02)
        return self.n

    def _m1_last(self, symbol):
        if symbol not in self._last:
            lm = pricedata.live_module(self.root)
            lv = lm.load_live(self.root, symbol)
            if len(lv):
                r = lv.iloc[-1]
                self._last[symbol] = (lv.index[-1], float(r["Close"] if "Close" in lv.columns else r.iloc[3]))
            else:
                df = pd.read_parquet(pricedata.parquet_path(symbol, "M1", self.root))
                self._last[symbol] = (df.index[-1], float(df.iloc[-1, 3]))
        return self._last[symbol]

    def forming_bar(self, symbol):
        t, c = self._m1_last(symbol)
        nt = int((t + pd.Timedelta(minutes=1)).value // 10**9)
        c2 = c * (1 + 0.0001 * ((self.n % 7) - 3) / 10)
        return {"time": nt, "open": c, "high": max(c, c2), "low": min(c, c2), "close": c2, "volume": 5,
                "prev_time": int(t.value // 10**9), "prev_close": c}

    def tick(self, symbol):
        f = self.forming_bar(symbol)
        return {"time": f["time"] + 30, "bid": f["close"], "ask": f["close"] * 1.00002}

    def rev(self, symbol):
        return 0

    def changes_after(self, seq=0):
        return 0, []

    def set_symbols(self, syms):
        pass

    def stop(self):
        pass


JS = r"""
(async function(tf){
  var c = WS.cells()[WS.state().active], t0 = performance.now();
  performance.clearResourceTimings();
  WS.desk().pickTF(tf);
  await new Promise(function(res){ (function w(){ if (c.cfg.tf === tf && c.busy <= 0 && c.B.t.length) res(); else setTimeout(w, 5); })(); });
  var shown = performance.now() - t0;
  await new Promise(function(r){ setTimeout(r, 1500); });
  var res = performance.getEntriesByType('resource').filter(function(e){ return e.name.indexOf('/api/bars') > 0 || e.name.indexOf('/api/notes') > 0 || e.name.indexOf('/api/live') > 0; })
    .map(function(e){ return e.name.replace(/^.*\/api\//, '').slice(0, 30) + '@' + Math.round(e.startTime - t0) + '+' + Math.round(e.duration); });
  return { tf: tf, shown: Math.round(shown), res: res, stream: WS.stream() ? WS.stream().debug().ok : null };
})(%s)
"""
SEQ = ["H1", "H4", "D1", "M5", "M15", "M30", "H1", "M15", "H4", "M5", "H1", "M15"]


def main():
    if len(sys.argv) < 2 or sys.argv[1] != "tf":
        print(__doc__)
        return
    burst = float(sys.argv[sys.argv.index("--burst") + 1]) if "--burst" in sys.argv else 0
    layout = sys.argv[sys.argv.index("--layout") + 1] if "--layout" in sys.argv else "1"
    root = pricedata.DEFAULT_ROOT
    live = StubLive(root) if "--live" in sys.argv else None
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_tflive_"))
    fd = feeds.PriceDataFeed(root, live=live, cache_dir=tmp / "ws" / "cache" / "frames")
    srv = server.make_server(0, feed=fd, workspace=tmp / "ws", alert_engine=False)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    stop = threading.Event()
    steps = []

    def bursts():
        while not stop.wait(burst):
            with fd._lock:
                fd._ext.clear()
    if burst:
        threading.Thread(target=bursts, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/?win=tfl&symbol=" + (sys.argv[sys.argv.index("--sym") + 1] if "--sym" in sys.argv else "EURUSD") + "&tf=W1"
    try:
        with Browser(width=1500, height=850, timeout=120) as b:
            b.goto(url)
            b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=120)
            b.eval("WS.idle()", timeout=60)
            if layout != "1":
                b.eval("WS.setLayout(%s)" % json.dumps(layout))
                b.eval("WS.idle()", timeout=120)
            time.sleep(4)
            print("stream", b.eval("WS.stream() ? JSON.stringify(WS.stream().debug().ok) : 'none'"))
            shown = []
            for tf in SEQ:
                r = b.eval(JS % json.dumps(tf), timeout=60)
                shown.append(r["shown"])
                print(f"{r['tf']:4s} shown {r['shown']:6d} ms  stream {r['stream']}  " + "  ".join(r["res"]))
            print("median shown", sorted(shown)[len(shown) // 2], "max", max(shown))
            info = json.loads(b.eval("fetch('/api/info').then(function(r){return r.text();})", timeout=10))
            print("stream info", json.dumps(info.get("stream"))[:400])
            t = info.get("timing") or {}
            for p, v in sorted((t.get("paths") or {}).items()):
                print(f"  server {p:28s} n {v['n']:4d}  median {v['median_ms']:7.1f} ms  max {v['max_ms']:7.1f} ms")
            print("  stalls", json.dumps(t.get("stalls")))
    finally:
        stop.set()
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
