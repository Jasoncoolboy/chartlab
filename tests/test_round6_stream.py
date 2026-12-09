"""Round 6 Phase 2 (v0.16.0): the push stream (``stream.py``, ``GET /api/stream``, ``assets/workstation/stream.js``).

What is proven (docs/ROUND6_PLAN.md section 4), on a temp priceData root holding the last days of real EURUSD whose
live layer the test grows minute by minute (``test_live_feed.make_root``), with a fake live layer that ends a "pass"
after each change, as priceData's ``LiveSync.wait_pass`` (2026-12-09) does:
* **Same bars both ways.** A chart fed by the stream's messages (applied as the page applies them) ends bar for bar
  equal to a chart fed by polling ``/api/live``, and both equal the feed's bars + its forming bar, at every step:
  minutes completing one by one and in bursts, across bins, the forming bar moving; M1, M5, H1, D1. PLANTED control:
  a hub that drops one bar of a burst fails the same check (polling stays right).
* Reconnect and a new server (hub) every third step: no bar lost, none doubled.
* A revised bar (``rev``) is passed on; the status when it changes; alert events at once (the store's listener) and
  each once; quotes only when they change; distances every 2 s while asked; a ping when nothing else went.
* A window that stops reading loses only its own stream (queue full); the others get theirs at the same speed.
* Wake-up: within milliseconds of a pass with ``wait_pass``; within 200 ms without it (an older priceData).
* HTTP: Server-Sent Events, ``hello`` first; refused without live mode (409), bad charts by name (400), another
  origin (403); closing the server ends every stream.
* The page (headless browser): a live chart on the stream equals the feed at every step, with no ``/api/live``
  requests while it is healthy; stream and polling pages show identical bars; the planted drop is caught on the page;
  the stream cut -> polling, and back; pushed alerts; the time from a pass to the paint and the requests per minute,
  before / after (printed for docs/ROUND6_PLAN.md section 8).
"""
from __future__ import annotations

import http.client
import json
import shutil
import statistics
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import test_live_feed as LF  # noqa: E402  (make_root, FakeSync, the page helpers, the package loader)

try:
    import numpy as np  # noqa: F401
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None

if pd is not None:
    LF._load_package()
    from chartlab import alerts, feeds, server, stream  # noqa: E402


class PassSync(LF.FakeSync):
    """The fake live layer with priceData's ``wait_pass`` (the test ends a pass after each change) and ``rev``."""

    def __init__(self, hooked=True):
        super().__init__()
        self.passes, self.cv, self.revs = 0, threading.Condition(), {}
        if not hooked:
            self.wait_pass = None

    def end_pass(self):
        with self.cv:
            self.passes += 1
            self.cv.notify_all()

    def wait_pass(self, after=None, timeout=1.0):  # noqa: F811 - replaced by None for an older priceData
        with self.cv:
            n0 = self.passes if after is None else after
            self.cv.wait_for(lambda: self.passes > n0, timeout=timeout)
            return self.passes

    def rev(self, symbol):
        return self.revs.get(symbol, 0)


class Chart:
    """The page's live chart in Python: app.js ``lastDone`` / ``liveApply`` (complete bars appended after the last one
    held, the forming bar replaced in place), and the stream's rule (a message over a gap is not applied)."""

    def __init__(self, fr, n=300):
        k = max(0, len(fr.t) - n)
        self.b = {x: [int(v) if x == "t" else float(v) for v in getattr(fr, x)[k:]] for x in ("t", "o", "h", "l", "c")}
        self.form = None

    def last_done(self):
        n = len(self.b["t"])
        if self.form is not None and n and self.b["t"][-1] == self.form:
            return self.b["t"][-2] if n > 1 else None
        return self.b["t"][-1] if n else None

    def apply(self, j):
        if self.form is not None and self.b["t"] and self.b["t"][-1] == self.form:
            for x in self.b:
                self.b[x].pop()
        last = self.b["t"][-1] if self.b["t"] else -1
        for i, t in enumerate(j.get("t") or []):
            if t <= last:
                continue
            for x in self.b:
                self.b[x].append(j[x][i])
            last = t
        f, self.form = j.get("forming"), None
        if f and f["t"] > last and not j.get("more"):
            for x in self.b:
                self.b[x].append(f[x])
            self.form = f["t"]

    def take(self, j) -> bool:
        """The page's stream rule: False (the chart then polls) when it lacks the bar the message continues from."""
        ld = self.last_done()
        if j.get("after") is None or ld is None or ld < j["after"]:
            return False
        self.apply(j)
        return True

    def rows(self, n=150):
        k = len(self.b["t"])
        return [tuple(self.b[x][i] for x in ("t", "o", "h", "l", "c")) for i in range(max(0, k - n), k)]


def want_rows(feed, tf, n=150):
    fr = feed.frame("EURUSD", tf)
    rows = [(int(fr.t[i]), float(fr.o[i]), float(fr.h[i]), float(fr.l[i]), float(fr.c[i]))
            for i in range(max(0, len(fr.t) - n), len(fr.t))]
    f = feed.forming("EURUSD", tf)
    if f:
        rows = (rows + [(f["t"], f["o"], f["h"], f["l"], f["c"])])[-n:]
    return rows


def drain(s):
    out = []
    while not s.q.empty():
        out.append(s.q.get_nowait())
    return out


def lossy_feed(feed):
    """PLANTED defect: the feed as the hub sees it, with the second bar of every burst of 3 or more left out."""
    real = feed.live_bars

    class F:
        def __getattr__(self, name):
            return getattr(feed, name)

        def live_bars(self, sym, tf, after=None, limit=500):
            j = real(sym, tf, after=after, limit=limit)
            if len(j.get("t") or []) >= 3:
                for x in ("t", "o", "h", "l", "c", "v"):
                    j[x] = j[x][:1] + j[x][2:]
            return j
    return F()


class LiveRoot:
    """A temp priceData root (real EURUSD, the last 12 days, the live part held back and handed in by the test)."""
    hold = 600

    @classmethod
    def make(cls, prefix):
        cls.tmp = Path(tempfile.mkdtemp(prefix=prefix))
        cls.full, cls.t0, cls.end = LF.make_root(cls.tmp, days=12, cut_hours=40)
        cls.live_all = cls.full["M1"][cls.full["M1"].index > cls.t0]
        cls.cut = len(cls.live_all) - cls.hold

    write_live = classmethod(LF.LivePageTest.write_live.__func__)
    set_forming = LF.LivePageTest.set_forming

    def go(self, k, high_add=0.0, end_pass=True):
        """The live layer at k live minutes (+ the minute forming after them), then a pass ends."""
        k = min(k, len(self.live_all))
        self.write_live(k)
        if k < len(self.live_all):
            self.set_forming(k, high_add=high_add)
        else:
            self.sync.f = None
        if end_pass:
            self.sync.end_pass()
        return k

    def plan(self):
        """(minutes written, forming high add): minutes complete one by one and in bursts, the forming bar moves."""
        k, out = self.cut, []
        for d, ha in ((0, 0.0), (0, 2e-4), (1, 0.0), (1, 1e-4), (5, 0.0), (17, 0.0), (1, 0.0), (61, 0.0), (3, 3e-4),
                      (240, 0.0), (2, 0.0)):
            k = min(k + d, len(self.live_all))
            out.append((k, ha))
        return out


# ================================================================================================ the hub
@unittest.skipUnless(LF.HAVE_DATA, "needs priceData's clean EURUSD")
class HubTest(LiveRoot, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.make("chartlab_stream_hub_")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.write_live(self.cut)
        self.sync = PassSync()
        self.feed = feeds.PriceDataFeed(self.tmp, live=self.sync)
        self.dirs = []

    def tearDown(self):
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)

    def store(self):
        d = tempfile.mkdtemp(prefix="chartlab_stream_store_")
        self.dirs.append(d)
        return alerts.AlertStore(Path(d))

    def run_both(self, tf, hub_feed=None):
        """Per step: (stream chart right, polling chart right, the stream chart had to poll)."""
        hub = stream.LiveHub(hub_feed or self.feed, autostart=False)
        a, b = Chart(self.feed.frame("EURUSD", tf)), Chart(self.feed.frame("EURUSD", tf))
        s = hub.open([{"id": f"EURUSD:{tf}", "symbol": "EURUSD", "tf": tf, "after": a.last_done()}])
        out = []
        for k, ha in self.plan():
            self.go(k, ha, end_pass=False)
            hub.step()
            polled = False
            for kind, j in drain(s):
                if kind == "bars" and not a.take(j):
                    a.apply(self.feed.live_bars("EURUSD", tf, after=a.last_done()))      # the page's own poll
                    polled = True
            b.apply(self.feed.live_bars("EURUSD", tf, after=b.last_done()))
            want = want_rows(self.feed, tf)
            out.append((a.rows() == want, b.rows() == want, polled))
        hub.stop()
        return out

    def test_stream_equals_polling_equals_the_feed(self):
        for tf in ("M1", "M5", "H1", "D1"):
            with self.subTest(tf=tf):
                self.setUp()
                res = self.run_both(tf)
                self.assertEqual([r[:2] for r in res], [(True, True)] * len(res))
                self.assertEqual([r[2] for r in res], [False] * len(res), "the stream alone kept the chart right")

    def test_planted_dropped_bar_is_caught(self):
        res = self.run_both("M5", hub_feed=lossy_feed(self.feed))
        self.assertTrue(any(not s_ok for s_ok, _, _ in res), "the stream chart must go wrong (power of the test)")
        self.assertTrue(all(p_ok for _, p_ok, _ in res), "polling stays right")

    def test_reconnect_and_new_server_lose_and_double_nothing(self):
        tf = "M5"
        a = Chart(self.feed.frame("EURUSD", tf))
        hub, s = stream.LiveHub(self.feed, autostart=False), None
        for i, (k, ha) in enumerate(self.plan()):
            if i % 3 == 0:
                if s is not None:
                    hub.close(s)
                    if i % 2:
                        hub.stop()
                        hub = stream.LiveHub(self.feed, autostart=False)      # a server restart
                s = hub.open([{"id": "EURUSD:M5", "symbol": "EURUSD", "tf": tf, "after": a.last_done()}])
            self.go(k, ha, end_pass=False)
            hub.step()
            for kind, j in drain(s):
                if kind == "bars":
                    self.assertTrue(a.take(j), "a message over a gap")
            self.assertEqual(a.rows(), want_rows(self.feed, tf), f"at {k} minutes")
            self.assertEqual(len(a.b["t"]), len(set(a.b["t"])), "a bar doubled")
        hub.stop()

    def test_messages_rev_status_events_quotes_distance(self):
        st = self.store()
        eng = alerts.AlertEngine(self.feed, st)
        hub = stream.LiveHub(self.feed, st, eng, autostart=False)
        s = hub.open([{"id": "EURUSD:H1", "symbol": "EURUSD", "tf": "H1", "after": None}], seq=0,
                     quotes=["EURUSD", "NOPE"], distance=True)
        kinds = lambda: [k for k, _ in drain(s)]                              # noqa: E731
        self.go(self.cut + 1, end_pass=False)
        hub.step(now=1000.0)
        self.assertEqual(kinds(), ["hello", "status", "bars", "quotes", "distance"])
        hub.step(now=1000.5)
        self.assertEqual(kinds(), [], "nothing changed: nothing sent")
        self.sync.revs["EURUSD"] = 5                                          # bars changed behind the end
        hub.step(now=1001.0)
        got = drain(s)
        self.assertEqual([(k, j["rev"]) for k, j in got], [("bars", 5)])
        self.sync.status = {**self.sync.status, "state": "down", "why": "terminal closed"}
        self.go(self.cut + 2, high_add=1e-4, end_pass=False)                  # a new minute and a moved quote
        hub.step(now=1001.5)
        got = dict(drain(s))
        self.assertEqual(got["status"]["status"]["state"], "down")
        self.assertEqual(list(got["quotes"]["quotes"]), ["EURUSD"], "only held symbols, only when they change")
        self.assertNotIn("distance", got, "every 2 s at most")
        hub.step(now=1002.1)
        self.assertEqual(kinds(), [], "the distances did not change: not sent")
        st.add_event({"alert": "x", "symbol": "EURUSD", "name": "n", "text": "t", "channels": ["app"], "sent": {}})
        st.add_event({"alert": "y", "symbol": "EURUSD", "name": "m", "text": "t", "channels": ["app"], "sent": {}})
        hub.step(now=1002.2)
        got = drain(s)
        self.assertEqual([(k, [e["seq"] for e in j["events"]], j["seq"]) for k, j in got], [("events", [1, 2], 2)])
        hub.step(now=1002.3)
        self.assertEqual(kinds(), [], "each event once")
        t = hub.open([], seq=99)                                              # a page from before a restart
        self.assertEqual(drain(t)[0][1]["seq"], 2)
        hub.step(now=1002.4)
        self.assertEqual([e["seq"] for _, j in drain(t) if _ == "events" for e in j["events"]], [],
                         "a seq past the store's is taken as the store's (nothing replayed)")
        hub.stop()

    def test_a_stalled_window_loses_only_its_own_stream(self):
        hub = stream.LiveHub(self.feed, autostart=False)
        stalled = hub.open([{"id": "EURUSD:M1", "symbol": "EURUSD", "tf": "M1", "after": None}])
        fine = hub.open([{"id": "EURUSD:M1", "symbol": "EURUSD", "tf": "M1", "after": None}])
        self.go(self.cut, end_pass=False)
        times = []
        for i in range(stream.QUEUE_MAX + 20):
            self.sync.f = {**self.sync.f, "close": self.sync.f["close"] + 1e-6}     # a new tick: one message each
            t0 = time.perf_counter()
            hub.step()
            times.append(time.perf_counter() - t0)
            drain(fine)                                                         # this window reads, the other not
        self.assertTrue(stalled.dead.is_set())
        self.assertEqual(stalled.why, "the window stopped reading")
        self.assertFalse(fine.dead.is_set())
        self.assertNotIn(stalled.id, hub.streams)
        self.assertLess(statistics.median(times[-20:]), max(0.05, 3 * statistics.median(times[:20])),
                        "the hub is not slowed by the dead stream")
        hub.stop()

    def wake_ms(self, hooked, n=12):
        self.sync = PassSync(hooked=hooked)
        self.feed = feeds.PriceDataFeed(self.tmp, live=self.sync)
        hub = stream.LiveHub(self.feed)
        s = hub.open([{"id": "EURUSD:M1", "symbol": "EURUSD", "tf": "M1", "after": None}])
        self.go(self.cut, end_pass=False)
        time.sleep(0.5)
        drain(s)
        out = []
        for i in range(n):
            self.sync.f = {**self.sync.f, "close": self.sync.f["close"] + 1e-5, "high": self.sync.f["high"] + 1e-5}
            t0 = time.perf_counter()
            self.sync.end_pass()
            while time.perf_counter() - t0 < 2:
                try:
                    kind, j = s.q.get(timeout=0.002)
                except Exception:                                           # noqa: BLE001 - queue.Empty
                    continue
                if kind == "bars":
                    out.append((time.perf_counter() - t0) * 1000)
                    break
            time.sleep(0.05 + 0.031 * (i % 5))
        hub.stop()
        return out

    def test_wake_up_after_a_pass_and_without_the_hook(self):
        hooked = self.wake_ms(True)
        older = self.wake_ms(False)
        self.assertEqual((len(hooked), len(older)), (12, 12), "every change reached the stream")
        self.assertLess(statistics.median(hooked), 30, f"woken by the pass: {hooked}")
        self.assertLess(max(older), 260, f"an older priceData: within 200 ms: {older}")
        self.assertGreater(statistics.median(older), statistics.median(hooked), "control: the hook is what is fast")
        print(f"\n  stream wake-up after a pass: median {statistics.median(hooked):.1f} ms with wait_pass, "
              f"{statistics.median(older):.1f} ms without (200 ms look)")

    def test_charts_are_checked(self):
        self.assertEqual(stream.parse_charts("eurusd:H1:100, EURUSD:H1:5,GBPUSD:M5:"),
                         [{"id": "EURUSD:H1", "symbol": "EURUSD", "tf": "H1", "after": 100},
                          {"id": "GBPUSD:M5", "symbol": "GBPUSD", "tf": "M5", "after": None}])
        for bad in ("EURUSD", "EURUSD:H1:x", ":H1", ",".join(["A:H1"] * 65)):
            with self.assertRaises(stream.StreamError):
                stream.parse_charts(bad)
        hub = stream.LiveHub(self.feed, autostart=False)
        with self.assertRaises(Exception):
            hub.open([{"id": "XXXYYY:H1", "symbol": "XXXYYY", "tf": "H1", "after": None}])
        hub.stop()


# ================================================================================================ priceData's real layer
def _pricedata_live_tests():
    """priceData's own live-layer test helpers (its fake terminal), under a name that cannot clash."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("pricedata_test_live_r6", LF.REAL / "tests" / "test_live.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


HAVE_WAIT = LF.HAVE_DATA and "def wait_pass" in (LF.REAL / "price_data" / "live.py").read_text(encoding="utf-8")


@unittest.skipUnless(HAVE_WAIT, "needs priceData with LiveSync.wait_pass (priceData PR #9)")
class RealLiveSyncTest(unittest.TestCase):
    """The hub woken by priceData's REAL LiveSync (its fake terminal): each pass reaches the stream at once."""

    def test_each_real_pass_reaches_the_stream(self):
        T = _pricedata_live_tests()
        L = T.L
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_r6_real_"))
        old = L.SETTLE_S
        L.SETTLE_S = 0
        try:
            truth = {x: T.truth_series(x) for x in T.SYMS}
            root = T.make_root(tmp, truth)
            fake = T.FakeMT5(truth, T.T0 + pd.Timedelta(seconds=90))
            clock = T.Clock()
            term = L.Terminal(mt5=fake, processes=lambda: [(1, L.TERMINAL)], kill=lambda pid: None)
            sync = L.LiveSync(root, ["EURUSD"], terminal=term, monotonic=clock)

            class StubFeed:                                    # only what a stream without charts reads
                live = sync

                def live_status(self):
                    return dict(sync.status)

            hub = stream.LiveHub(StubFeed())
            self.assertTrue(hub.hooked)
            s = hub.open([])
            time.sleep(0.3)
            drain(s)
            lags = []
            for i in range(10):
                fake.now += pd.Timedelta(seconds=20)
                clock.t += 20
                t0 = time.perf_counter()
                sync.step()                                    # a real pass: server_now moves
                want = str(sync.status["server_now"])
                got = None
                while time.perf_counter() - t0 < 2 and got != want:
                    try:
                        kind, j = s.q.get(timeout=0.005)
                    except Exception:                          # noqa: BLE001 - queue.Empty
                        continue
                    if kind == "status":
                        got = str(j["status"].get("server_now"))
                self.assertEqual(got, want, f"pass {i}")
                lags.append((time.perf_counter() - t0) * 1000)
            self.assertGreaterEqual(hub.wakeups["pass"], 8, hub.wakeups)
            self.assertLess(statistics.median(lags), 100, lags)
            hub.stop()
            sync.stop()
            print(f"\n  priceData's real LiveSync: a pass to the stream, median {statistics.median(lags):.1f} ms "
                  f"(the pass itself included)")
        finally:
            L.SETTLE_S = old
            shutil.rmtree(tmp, ignore_errors=True)


# ================================================================================================ HTTP
@unittest.skipUnless(LF.HAVE_DATA, "needs priceData's clean EURUSD")
class StreamHttpTest(LiveRoot, unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.make("chartlab_stream_http_")
        cls.write_live(cls.cut)
        cls.sync = PassSync()
        cls.srv = server.make_server(0, feed=feeds.PriceDataFeed(cls.tmp, live=cls.sync), workspace=cls.tmp / "ws",
                                     alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def connect(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}", **(headers or {})})
        return c, c.getresponse()

    def events(self, r, n, timeout=10):
        out, cur, t_end = [], {}, time.time() + timeout
        while len(out) < n and time.time() < t_end:
            raw = r.fp.readline()
            if not raw:                                   # the server closed the stream
                break
            line = raw.decode("utf-8").rstrip("\r\n")
            if line.startswith("event: "):
                cur["event"] = line[7:]
            elif line.startswith("data: "):
                cur["data"] = json.loads(line[6:])
            elif line == "" and cur:
                out.append(cur)
                cur = {}
        return out

    def test_server_sent_events(self):
        c, r = self.connect("/api/stream?charts=EURUSD:M5:")
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "text/event-stream; charset=utf-8"))
        self.assertIsNone(r.getheader("Content-Length"))
        ev = self.events(r, 3)
        self.assertEqual([e["event"] for e in ev], ["hello", "status", "bars"])
        self.assertTrue(ev[0]["data"]["hooked"])
        self.go(self.cut + 3)
        ev = self.events(r, 1)
        self.assertEqual(ev[0]["event"], "bars")
        self.assertEqual(ev[0]["data"]["id"], "EURUSD:M5")
        with mock.patch.object(stream, "PING_S", 0.3):
            c2, r2 = self.connect("/api/stream?charts=")
            kinds = [e["event"] for e in self.events(r2, 3)]
            self.assertEqual(kinds[0], "hello")
            self.assertIn("ping", kinds)
            c2.close()
        c.close()
        ci, ri = self.connect("/api/info")
        info = json.loads(ri.read())
        ci.close()
        self.assertTrue(info["stream"]["available"])
        self.assertGreaterEqual(info["stream"]["passes"], 1)

    def test_refusals(self):
        for path, hdr, code, text in (
                ("/api/stream?charts=EURUSD", {}, 400, "SYMBOL:TF"),
                ("/api/stream?charts=NOPE:H1:", {}, 400, "NOPE"),
                ("/api/stream?charts=", {"Origin": "http://evil.example"}, 403, "cross-origin")):
            c, r = self.connect(path, hdr)
            self.assertEqual(r.status, code, path)
            self.assertIn(text, json.loads(r.read())["error"])
            c.close()
        srv = server.make_server(0, feed=feeds.PriceDataFeed(self.tmp), workspace=self.tmp / "ws2", alert_engine=False)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            c.request("GET", "/api/stream?charts=EURUSD:H1:", headers={"Host": f"127.0.0.1:{srv.server_address[1]}"})
            r = c.getresponse()
            self.assertEqual(r.status, 409, "no live mode: no stream")
            c.close()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_closing_the_server_ends_every_stream(self):
        srv = server.make_server(0, feed=feeds.PriceDataFeed(self.tmp, live=self.sync), workspace=self.tmp / "ws3",
                                 alert_engine=False)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        conns = []
        for _ in range(3):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", "/api/stream?charts=EURUSD:H1:", headers={"Host": f"127.0.0.1:{port}"})
            r = c.getresponse()
            self.events(r, 1)
            conns.append((c, r))
        self.assertEqual(srv.hub.info()["streams"], 3)
        t0 = time.perf_counter()
        srv.shutdown()
        srv.server_close()
        for c, r in conns:
            rest = self.events(r, 5, timeout=5)
            self.assertEqual(rest[-1]["event"], "close")
            c.close()
        self.assertLess(time.perf_counter() - t0, 6)
        self.assertEqual(srv.hub.info()["streams"], 0)
        self.assertFalse(srv.hub._thread.is_alive() or srv.hub._waiter.is_alive(), "the hub's threads ended")


# ================================================================================================ the page
@unittest.skipUnless(LF.HAVE_DATA and LF.HAVE_BROWSER, "needs priceData's clean EURUSD and a browser")
class StreamPageTest(LiveRoot, unittest.TestCase):
    """Headless browser on the temp root; a free port and a temp workspace (never the owner's); engine thread off."""
    hold = 300

    @classmethod
    def setUpClass(cls):
        cls.make("chartlab_stream_page_")
        cls.write_live(cls.cut)
        cls.sync = PassSync()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = LF.Browser(width=1300, height=800, timeout=90).__enter__()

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
        self.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None}
        self.go(self.cut, end_pass=True)
        self.b.errors.clear()

    def open(self, win, tf, streamed=True):
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf={tf}" + ("" if streamed else "&stream=0"))
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("WS.idle()", timeout=60)
        if streamed:
            self.b.wait("WS.debug().live.stream && WS.debug().live.stream.ok", timeout=20)
        else:
            self.assertIsNone(self.b.eval("WS.debug().live.stream"))

    def walk(self, tf, n=80):
        """The plan's steps; the page's bars at each, after it equals the feed."""
        seen = []
        for k, ha in self.plan():
            self.go(k, ha)
            seen.append(self.wait_equal(tf, n)["bars"])
        return seen

    def count(self, path):
        return self.srv.requests.snapshot().get(path, 0)

    def page_errors(self):
        return [e for e in self.b.errors if not ("status of 400" in e and "symbol=EURUSD" not in e)]

    def test_stream_page_equals_the_feed_and_polling_page(self):
        tf = "M5"
        self.open("s_on", tf)
        live0 = self.count("/api/live")
        on = self.walk(tf)
        live_used = self.count("/api/live") - live0
        st = self.b.eval("WS.debug().live.stream")
        self.assertGreater(st["stats"]["applied"], 0)
        self.assertLessEqual(live_used, 2, f"the stream served the chart ({live_used} /api/live calls)")
        self.setUp()
        self.open("s_off", tf, streamed=False)
        off = self.walk(tf)
        self.assertEqual(on, off, "stream and polling pages show identical bars at every step")
        self.assertEqual(self.page_errors(), [])

    def test_planted_dropped_bar_is_caught_on_the_page(self):
        tf = "M5"
        real = self.srv.hub.feed
        self.srv.hub.feed = lossy_feed(real)
        try:
            self.open("s_lossy", tf)
            caught = False
            for k, ha in self.plan():
                self.go(k, ha)
                try:
                    self.wait_equal(tf, 80, timeout=3.0)
                except AssertionError:
                    caught = True
                    break
            self.assertTrue(caught, "a stream that drops a bar must leave the page wrong (power of the page test)")
        finally:
            self.srv.hub.feed = real

    def test_fallback_to_polling_and_back(self):
        tf = "H1"
        self.open("s_fall", tf)
        self.b.eval("WS.stream().times(1500, 4000)")
        refuse = mock.patch.object(self.srv.hub, "open", side_effect=stream.StreamError("refused (test)"))
        refuse.start()
        try:
            self.b.eval("WS.stream().cut()")
            self.b.wait("WS.debug().live.stream.off", timeout=20)
            self.assertFalse(self.b.eval("WS.debug().live.stream.ok"))
            live0 = self.count("/api/live")
            for k, ha in self.plan()[:5]:
                self.go(k, ha)
                self.wait_equal(tf, 60)                       # polling keeps the chart right
            self.assertGreater(self.count("/api/live") - live0, 2, "the page polled while the stream was down")
        finally:
            refuse.stop()
        self.b.wait("WS.debug().live.stream.ok", timeout=20)       # tried again: back on the stream
        for k, ha in self.plan()[5:]:
            self.go(k, ha)
            self.wait_equal(tf, 60)
        self.assertEqual(self.page_errors(), [])

    def test_alerts_are_pushed(self):
        self.open("s_alert", "H1")
        self.b.wait("WS.debug().alertSeq !== null && WS.debug().live.stream.ok && "
                    "WS.debug().live.stream.key.indexOf('|a|') > 0", timeout=20)     # reopened with the sequence
        ev0 = self.count("/api/alerts/events")
        ms = []
        for i in range(5):                     # the time it reaches the page, taken IN the page (a 1 ms look)
            seq0 = self.b.eval("WS.debug().alertSeq")
            self.b.eval("window.__got = 0; (function look() { if (WS.debug().alertSeq > %d) { window.__got = Date.now(); "
                        "return; } setTimeout(look, 1); })()" % seq0)
            t0 = time.time()
            self.srv.alert_store.add_event({"alert": "x", "symbol": "EURUSD", "name": f"pushed {i}", "tf": "M1",
                                            "bar_t": 0, "text": "ChartLab alert: pushed", "channels": ["app"],
                                            "detected": 0, "sent": {"app": "shown"}})
            self.b.wait("window.__got > 0", timeout=10)
            ms.append(self.b.eval("window.__got") - t0 * 1000)
            time.sleep(0.3)
        self.assertEqual(self.count("/api/alerts/events") - ev0, 0, "no poll: the stream brought them")
        self.assertEqual(self.b.eval("WS.debug().alertSeq"), seq0 + 1)
        self.assertLess(statistics.median(ms), 150)
        print(f"\n  a fired alert on the page (stream): median {statistics.median(ms):.0f} ms after it was logged "
              f"({', '.join(f'{x:.0f}' for x in ms)})")

    def test_before_and_after(self):
        """Requests per minute per window and the time from a pass to the paint, polling vs stream (printed)."""
        tf = "M1"                                              # the forming bar's high is the terminal's own
        res = {}
        for mode in ("polling", "stream"):
            self.setUp()
            self.open("ba_" + mode, tf, streamed=mode == "stream")
            time.sleep(2.0)
            r0, t0 = self.srv.requests.snapshot(), time.time()
            time.sleep(10.0)                                   # idle: nothing changes
            r1 = self.srv.requests.snapshot()
            idle = sum(r1.values()) - sum(r0.values())
            per_min = idle * 60 / (time.time() - t0)
            paths = {k: r1[k] - r0.get(k, 0) for k in r1 if r1[k] != r0.get(k, 0)}
            lags = []
            for i in range(10):
                self.set_forming(self.cut, high_add=1e-5 * (i + 1))
                hi = round(float(self.live_all["Close"].iat[self.cut - 1]) + 4e-5 + 1e-5 * (i + 1), 5)
                t1 = time.perf_counter()
                self.sync.end_pass()
                self.b.wait(f"Math.abs(WS.cells()[0].B.h[WS.cells()[0].B.h.length - 1] - {hi}) < 1e-9 || "
                            f"WS.cells()[0].B.h[WS.cells()[0].B.h.length - 1] > {hi}", timeout=5, every=0.01)
                lags.append((time.perf_counter() - t1) * 1000)
                time.sleep(0.137 * (i % 4))
            res[mode] = (per_min, statistics.median(lags), max(lags))
            print(f"\n  {mode}: requests in 10 s idle: {paths}")
        print("\n  | live window, 1 chart (M1) | polling | stream |")
        print("  |---|---|---|")
        print(f"  | requests per minute, nothing changing | {res['polling'][0]:.0f} | {res['stream'][0]:.0f} |")
        print(f"  | a pass to the chart (median / max of 10) | {res['polling'][1]:.0f} / {res['polling'][2]:.0f} ms "
              f"| {res['stream'][1]:.0f} / {res['stream'][2]:.0f} ms |")
        self.assertLess(res["stream"][0], res["polling"][0] / 5, "far fewer requests")
        self.assertLess(res["stream"][1], res["polling"][1], "sooner on the chart")


if __name__ == "__main__":
    unittest.main()
