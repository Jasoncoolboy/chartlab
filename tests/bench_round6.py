"""Round 6 timings on this PC (docs/ROUND6_PLAN.md section 8). Real priceData bars, a scratch folder, a local fake
Telegram endpoint: nothing is sent anywhere.

    python tests/bench_round6.py pictures
"""
from __future__ import annotations

import json
import shutil
import statistics
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_round6_pictures import PinnedFeed, _utc, _load_package  # noqa: E402

_load_package()
import test_round6_pictures as T  # noqa: E402
from chartlab import alerts, pictures  # noqa: E402


def ms(x: float) -> str:
    return f"{1000 * x:,.0f} ms"


class Quiet(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        raw = b'{"ok": true, "result": {}}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def bench_pictures() -> None:
    T.setUpModule()
    feed = PinnedFeed(_utc("2026-12-01 00:00"))
    tmp = Path(tempfile.mkdtemp(prefix="chartlab_bench6_"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        eng = alerts.AlertEngine(feed, alerts.AlertStore(tmp / "a"))
        m1 = feed.frame("EURUSD", "M1")
        rows = []
        # recipe + spec
        lvl = {"tf": "M1", "geom": {"kind": "level", "price": float(m1.c[-500])}, "cond": "cross", "chart_tf": "M15"}
        rsi = {"tf": "H1", "cond": "cross_up", "geom": alerts.check_geom(
            {"kind": "indicator", "a": {"src": "ind", "id": "RSI", "params": {"length": 14}, "key": "RSI"},
             "b": {"src": "value", "value": 70}})}
        h1 = feed.frame("EURUSD", "H1")
        for name, a, bt, btf in (("level, M15", lvl, int(m1.t[-500]), "M1"), ("RSI 14 vs 70, H1", rsi, int(h1.t[-50]), "H1")):
            rec = eng._pic_recipe(a, "EURUSD", bt, btf, close=1.1, name="bench", digits=5)
            eng.picture_spec(rec)                                  # warm the frames
            t = []
            for _ in range(20):
                t0 = time.perf_counter()
                eng.picture_spec(rec)
                t.append(time.perf_counter() - t0)
            rows.append((f"the picture's spec ({name}), median of 20", ms(statistics.median(t))))
        # render: the first picture (browser start) and the next ones in the same session
        rec = eng._pic_recipe(lvl, "EURUSD", int(m1.t[-500]), "M1", close=1.1, name="bench", digits=5)
        spec = eng.picture_spec(rec)
        firsts, nexts = [], []
        for run in range(3):
            with pictures.Renderer(tmp / "p") as rd:
                t0 = time.perf_counter()
                rd.render(f"f{run}", spec)
                firsts.append(time.perf_counter() - t0)
                for k in range(4):
                    t0 = time.perf_counter()
                    rd.render(f"n{run}_{k}", spec)
                    nexts.append(time.perf_counter() - t0)
        size = (tmp / "p" / "f0.png").stat().st_size
        rows.append(("the first picture of a pass (the browser starts), median of 3", ms(statistics.median(firsts))))
        rows.append(("each next picture in the same pass, median of 12", ms(statistics.median(nexts))))
        rows.append(("PNG size (1000 x 560)", f"{size / 1000:.0f} kB"))
        # the sender: one Telegram message with and without its picture
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        res = {}
        for pics in (False, True):
            t = []
            for k in range(5):
                eng2 = alerts.AlertEngine(feed, alerts.AlertStore(tmp / f"s{pics}{k}"))
                eng2.store.set_config({"telegram": {"enabled": True, "token": "1:x", "chat_id": "1", "api_base": url},
                                       "pictures": {"telegram": pics}})
                r = eng2._pic_recipe(lvl, "EURUSD", int(m1.t[-500 - k]), "M1", close=1.1, name="b", digits=5)
                ev = eng2.store.add_event({"alert": "a", "symbol": "EURUSD", "name": "b", "tf": "M1", "bar_t": 0,
                                           "text": "ChartLab alert: b", "channels": ["telegram"], "detected": 0,
                                           "sent": {}, "pic": r})
                eng2._dispatch_all([ev])
                t0 = time.perf_counter()
                eng2.pump()
                t.append(time.perf_counter() - t0)
                assert eng2.store.logged(ev["seq"])["sent"]["telegram"] == ("sent + picture" if pics else "sent")
            res[pics] = statistics.median(t)
        rows.append(("the sender, one Telegram message, text only (local fake), median of 5", ms(res[False])))
        rows.append(("the sender, one Telegram message + its picture (made and sent), median of 5", ms(res[True])))
        w = max(len(r[0]) for r in rows)
        print("| measured on this PC (`python tests/bench_round6.py pictures`) | time |")
        print("|---|---|")
        for a, b in rows:
            print(f"| {a.ljust(w)} | {b} |")
        print(json.dumps({"status": pictures.status()}))
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "pictures"
    {"pictures": bench_pictures}[what]()
