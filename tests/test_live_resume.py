"""Round 4, live side (owner 2026-12-04): "if ftmo closes mid way while running the chartlab, can you support to pop
up for me to open up and run accordingly without any interruption?"

What it proves:

* ``TerminalWatch``: a terminal that closes after having been open brings ONE popup; Yes opens it (only if it is
  still closed), No does nothing; the popup goes by itself when the terminal comes back another way; a terminal that
  was never open brings none; a later close asks again. Fakes only: never a real box, never a real start.
* ``open_terminal`` starts nothing when the terminal runs; ``POST /api/terminal/open``: live mode only, JSON only,
  same origin only.
* the feed hands priceData's change counter and change log on, the times turned into UTC like every bar (summer and
  winter offsets).
* ALERTS on bars inserted BEHIND the engine's cursor (minutes a reopened terminal downloaded late): each alert fires
  once, marked LATE, on the bar an independent walk names; an alert made after the hole does not fire. Planted
  control: the same insertion without the change log is missed.
* the PAGE (headless Edge): the banner with its "Open FTMO terminal" button (the server's opener is a fake) and the
  "live again" toast; a chart reloads when its symbol's change counter moves. Planted control: the same file change
  without the counter leaves the chart stale.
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
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import (HAVE_BROWSER, HAVE_DATA, PAGE_TAIL, REAL, FakeSync, make_root, np, pd)  # noqa: E402

if pd is not None:
    from chartlab import adding, alerts, feeds, server, sources, terminal  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402


# ------------------------------------------------------------------------------------------------ the popup
@unittest.skipIf(pd is None, "needs pandas")
class TerminalWatchTest(unittest.TestCase):
    def make(self, answer=True, block=False, reopen_first=False):
        sync = SimpleNamespace(status={"terminal_open": None})
        gate, calls = threading.Event(), {"ask": 0, "dismiss": 0, "open": 0}

        def ask():
            calls["ask"] += 1
            if reopen_first:
                sync.status["terminal_open"] = True          # the owner opened it before clicking Yes
            if block and gate.wait(5):
                return False                                  # dismissed: as if No
            return answer

        def dismiss():
            calls["dismiss"] += 1
            gate.set()
            return True

        def opener():
            calls["open"] += 1
            return {"started": True}

        return sync, terminal.TerminalWatch(sync, ask=ask, dismiss=dismiss, opener=opener), calls

    @staticmethod
    def done(w):
        if w._asker is not None:
            w._asker.join(5)

    def test_a_terminal_never_open_brings_no_popup(self):
        sync, w, calls = self.make()
        sync.status["terminal_open"] = False
        for _ in range(5):
            w.poll()
        self.assertEqual(calls["ask"], 0)

    def test_a_close_asks_once_yes_opens_a_later_close_asks_again(self):
        sync, w, calls = self.make(answer=True)
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        for _ in range(5):
            w.poll()
            self.done(w)
        self.assertEqual((calls["ask"], calls["open"]), (1, 1))
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        self.done(w)
        self.assertEqual((calls["ask"], calls["open"]), (2, 2))

    def test_no_opens_nothing(self):
        sync, w, calls = self.make(answer=False)
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        self.done(w)
        self.assertEqual((calls["ask"], calls["open"]), (1, 0))

    def test_the_popup_goes_when_the_terminal_is_back_another_way(self):
        sync, w, calls = self.make(answer=True, block=True)
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        time.sleep(0.1)
        self.assertTrue(w.asking)
        sync.status["terminal_open"] = True                   # opened from the page meanwhile
        w.poll()
        self.done(w)
        self.assertEqual((calls["dismiss"], calls["open"]), (1, 0))
        self.assertFalse(w.asking)

    def test_yes_after_it_came_back_opens_nothing(self):
        sync, w, calls = self.make(answer=True, reopen_first=True)
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        self.done(w)
        self.assertEqual((calls["ask"], calls["open"]), (1, 0))


@unittest.skipIf(pd is None, "needs pandas")
class OpenTerminalTest(unittest.TestCase):
    def test_starts_only_when_closed(self):
        started = []
        r = terminal.open_terminal(REAL, start=started.append, running=lambda: True)
        self.assertFalse(r["started"])
        self.assertEqual(started, [])
        r = terminal.open_terminal(REAL, start=started.append, running=lambda: False)
        self.assertTrue(r["started"])
        self.assertEqual(started, [terminal.terminal_exe(REAL)])
        self.assertTrue(started[0].lower().endswith("terminal64.exe"))

    def test_api_terminal_open(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_term_"))
        calls = []
        try:
            live = server.make_server(0, feed=feeds.PriceDataFeed(REAL, live=FakeSync()), workspace=tmp / "a",
                                      alert_engine=False)
            plain = server.make_server(0, feed=feeds.PriceDataFeed(REAL), workspace=tmp / "b", alert_engine=False)
            live.hooks["open_terminal"] = lambda: calls.append(1) or {"started": True, "why": "fake"}
            plain.hooks["open_terminal"] = lambda: calls.append(2) or {"started": True, "why": "fake"}
            for s in (live, plain):               # priceData's requests and lock: a scratch folder (a real job
                s.hooks["additions"] = adding.Additions(REAL, data_root=tmp)    # running would answer 409)
            for s in (live, plain):
                threading.Thread(target=s.serve_forever, daemon=True).start()

            def post(srv, ctype="application/json", origin=None):
                port = srv.server_address[1]
                req = urllib.request.Request(f"http://127.0.0.1:{port}/api/terminal/open", data=b"{}", method="POST",
                                             headers={"Content-Type": ctype, **({"Origin": origin} if origin else {})})
                try:
                    with urllib.request.urlopen(req, timeout=10) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    with e:
                        return e.code, json.loads(e.read() or b"null")

            self.assertEqual(post(live), (200, {"started": True, "why": "fake"}))
            self.assertEqual(post(live, ctype="text/plain")[0], 415)
            self.assertEqual(post(live, origin="http://evil.example")[0], 403)
            self.assertEqual(post(plain)[0], 400)
            self.assertEqual(calls, [1])                          # only the one good request reached the opener
        finally:
            for s in (live, plain):
                s.shutdown()
                s.server_close()
            shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ the change log
class ChangeSync(FakeSync):
    """FakeSync + priceData's change counter and change log (server-clock epoch seconds)."""

    def __init__(self):
        super().__init__()
        self.revs, self.log, self.seq = {}, [], 0

    def rev(self, symbol):
        return self.revs.get(symbol.upper(), 0)

    def changes_after(self, seq):
        return self.seq, [dict(c) for c in self.log if c["seq"] > seq]


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean EURUSD")
class FeedChangeTest(unittest.TestCase):
    def test_counter_and_log_in_utc(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_chg_"))
        try:
            make_root(tmp, days=5, cut_hours=30)
            sync = ChangeSync()
            feed, plain = feeds.PriceDataFeed(tmp, live=sync), feeds.PriceDataFeed(tmp)
            sync.revs["EURUSD"] = 3
            srv_t = [pd.Timestamp("2026-07-01 12:00"), pd.Timestamp("2026-12-01 12:00")]   # summer, winter
            sync.seq = 7
            sync.log = [{"seq": 7, "symbol": "EURUSD", "kind": "insert", "times": [int(t.value // 10**9) for t in srv_t]}]
            self.assertEqual(feed.live_rev("EURUSD"), 3)
            self.assertIsNone(plain.live_rev("EURUSD"))
            seq, ch = feed.live_changes(0)
            want = [int(pd.Timestamp("2026-07-01 09:00").value // 10**9), int(pd.Timestamp("2026-12-01 10:00").value // 10**9)]
            self.assertEqual((seq, ch[0]["times"]), (7, want))
            utc = sources.ftmo_server_to_utc(pd.DatetimeIndex(srv_t))
            self.assertEqual(want, [int(x) for x in pd.DatetimeIndex(utc).asi8 // 10**9])
            self.assertEqual(feed.live_changes(7), (7, []))
            self.assertEqual(plain.live_changes(0), (0, []))
            self.assertEqual(feed.bars("EURUSD", "H1", limit=5)["rev"], 3)
            self.assertNotIn("rev", plain.bars("EURUSD", "H1", limit=5))
            self.assertEqual(feed.live_bars("EURUSD", "M5")["rev"], 3)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ late alerts
class HoleFeed:
    """60 flat M1 bars at 1.1 with a spike (minute 15) and a dip (minute 12) inside minutes 10-19, which the feed
    hides until ``filled`` - as the live layer's catch-up wrote past minutes the terminal had not downloaded."""

    def __init__(self, report=True):
        self.t0 = 1_764_000_000 // 60 * 60
        n = 60
        self.t = self.t0 + 60 * np.arange(n)
        self.o = np.full(n, 1.1)
        self.h, self.l, self.c = self.o + 1e-4, self.o - 1e-4, self.o.copy()
        self.h[15], self.c[15] = 1.1050, 1.1045
        self.l[12] = 1.0950
        self.hole = (self.t >= self.t0 + 600) & (self.t < self.t0 + 1200)
        self.filled, self.report, self.seq = False, report, 0
        self.live = object()

    def frame(self, sym, tf):
        m = np.ones(len(self.t), bool) if self.filled else ~self.hole
        return SimpleNamespace(t=self.t[m], o=self.o[m], h=self.h[m], l=self.l[m], c=self.c[m], v=np.ones(int(m.sum())))

    def forming(self, sym, tf):
        return None

    def live_status(self):
        return {"state": "live", "why": "test", "server_now": None}

    def live_changes(self, after):
        if not (self.filled and self.report):
            return self.seq, []
        log = [{"seq": 1, "symbol": "EURUSD", "kind": "insert", "times": [int(x) for x in self.t[self.hole]]}]
        return self.seq, [c for c in log if c["seq"] > after]

    def fill(self):
        self.filled, self.seq = True, 1


def first_hit(cond, lv, t, h, l, c, since):
    """Independent walk over the FULL series: the first bar at or after ``since`` meeting a level condition."""
    for i in range(len(t)):
        pc = c[i - 1] if i else None
        if t[i] < since:
            continue
        up, dn = pc is not None and pc < lv <= h[i], pc is not None and pc > lv >= l[i]
        if {"above": h[i] >= lv, "below": l[i] <= lv, "cross": up or dn}[cond]:
            return int(t[i])
    return None


@unittest.skipIf(pd is None, "needs pandas")
class InsertedAlertTest(unittest.TestCase):
    CASES = [("above", 1.1040, 0), ("below", 1.0960, 0), ("cross", 1.1040, 0), ("above", 1.2000, 0),
             ("above", 1.1040, 1800)]                         # the last made 30 minutes in: after the hole

    def run_case(self, report):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_hole_"))
        try:
            feed = HoleFeed(report=report)
            store = alerts.AlertStore(tmp)
            info = lambda s: {"symbol": "EURUSD", "timeframes": ["M1", "H1"], "digits": 5}   # noqa: E731
            ids = [store.create({"symbol": "EURUSD", "cond": c, "geom": {"kind": "level", "price": lv},
                                 "since": feed.t0 + off}, symbol_info=info)["id"] for c, lv, off in self.CASES]
            eng = alerts.AlertEngine(feed, store)
            self.assertEqual(eng.check(), [])                   # the hole hides every touch
            self.assertEqual(eng.check(), [])
            feed.fill()                                         # the repair inserts the stretch
            fired = eng.check()
            self.assertEqual(eng.check(), [])                   # once
            return feed, ids, fired
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_inserted_bars_fire_once_late_where_an_independent_walk_says(self):
        feed, ids, fired = self.run_case(report=True)
        got = {ev["alert"]: ev for ev in fired}
        for aid, (cond, lv, off) in zip(ids, self.CASES):
            want = first_hit(cond, lv, feed.t, feed.h, feed.l, feed.c, feed.t0 + off)
            if want is None or want < feed.t0 + off:
                self.assertNotIn(aid, got, (cond, lv, off))
            else:
                self.assertEqual(got[aid]["bar_t"], want, (cond, lv, off))
                self.assertTrue(got[aid]["late"])
                self.assertIn("LATE", got[aid]["text"])
        self.assertEqual(len(got), 3)                            # above, below, cross; not the far one, not the late-made one

    def test_planted_control_without_the_change_log_they_are_missed(self):
        feed, ids, fired = self.run_case(report=False)
        self.assertEqual(fired, [])


class ReviseFeed(HoleFeed):
    """The real run (2026-12-04): the minute the terminal closed in came back from the reopened terminal without its
    last seconds, and the live layer REVISED it a minute later. Bar 15 is written first with a high of 1.1003, then
    revised to its true high 1.1050 (reported as kind "revise" unless ``report`` is off)."""

    def __init__(self, report=True):
        super().__init__(report)
        self.hole[:] = False
        self.true_h15 = self.h[15]
        self.h[15], self.c[15] = 1.1003, 1.1001
        self.l[12] = self.o[12] - 1e-4

    def live_changes(self, after):
        if not (self.filled and self.report):
            return self.seq, []
        log = [{"seq": 1, "symbol": "EURUSD", "kind": "revise", "times": [int(self.t[15])]}]
        return self.seq, [c for c in log if c["seq"] > after]

    def fill(self):
        self.h[15], self.c[15] = self.true_h15, 1.1045
        self.filled, self.seq = True, 1


@unittest.skipIf(pd is None, "needs pandas")
class RevisedAlertTest(unittest.TestCase):
    # (cond, level, repeat): 1.1040 only the revised bar reaches; 1.1002 the first version already reached
    CASES = [("above", 1.1040, "once"), ("cross", 1.1040, "every"), ("above", 1.1002, "once"), ("above", 1.1002, "every")]

    def run_case(self, report):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_rev_"))
        try:
            feed = ReviseFeed(report=report)
            store = alerts.AlertStore(tmp)
            info = lambda s: {"symbol": "EURUSD", "timeframes": ["M1", "H1"], "digits": 5}   # noqa: E731
            ids = [store.create({"symbol": "EURUSD", "cond": c, "geom": {"kind": "level", "price": lv}, "repeat": r,
                                 "since": feed.t0}, symbol_info=info)["id"] for c, lv, r in self.CASES]
            eng = alerts.AlertEngine(feed, store)
            first = eng.check()
            self.assertEqual(eng.check(), [])
            feed.fill()                                          # the live layer revises bar 15
            fired = eng.check()
            self.assertEqual(eng.check(), [])                    # once
            return feed, ids, first, fired
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_revised_bar_fires_late_and_one_already_fired_on_does_not_fire_again(self):
        feed, ids, first, fired = self.run_case(report=True)
        t15 = int(feed.t[15])
        self.assertEqual(sorted((ev["alert"], ev["bar_t"]) for ev in first), sorted([(ids[2], t15), (ids[3], t15)]))
        self.assertEqual(sorted((ev["alert"], ev["bar_t"]) for ev in fired), sorted([(ids[0], t15), (ids[1], t15)]))
        self.assertTrue(all(ev["late"] and "LATE" in ev["text"] for ev in fired))

    def test_planted_control_without_the_change_log_the_revised_touch_is_missed(self):
        feed, ids, first, fired = self.run_case(report=False)
        self.assertEqual(len(first), 2)
        self.assertEqual(fired, [])


# ------------------------------------------------------------------------------------------------ the page
@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean EURUSD and Microsoft Edge")
class ResumePageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_resume_"))
        cls.full, cls.t0, cls.end = make_root(cls.tmp, days=12, cut_hours=30)
        cls.live_all = cls.full["M1"][cls.full["M1"].index > cls.t0]
        cls.cut = len(cls.live_all) - 240
        cls.write_live(cls.live_all.iloc[:cls.cut])
        cls.sync = ChangeSync()
        cls.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None, "terminal_open": True}
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.opened = []
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False)
        cls.srv.hooks["open_terminal"] = lambda: cls.opened.append(time.time()) or {"started": True, "why": "fake start"}
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1300, height=800, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def write_live(cls, df):
        import os
        path = cls.tmp / "data" / "live" / "EURUSD" / "EURUSD_M1.parquet"
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp)
        for _ in range(50):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(0.05)
        raise RuntimeError("live file busy")

    def page_vs_feed(self, n=120):
        fr = self.feed.frame("EURUSD", "M5")
        want = [[int(fr.t[i]), float(fr.o[i]), float(fr.h[i]), float(fr.l[i]), float(fr.c[i])]
                for i in range(max(0, len(fr.t) - n), len(fr.t))]
        return self.b.eval(PAGE_TAIL + "(%d)" % n)["bars"], want

    def open_page(self, win):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf=M5")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0", timeout=90)
        self.b.eval("WS.idle()", timeout=60)

    def test_banner_button_and_live_again(self):
        self.sync.f = None
        self.open_page("tbanner")
        self.assertEqual(self.b.eval("WS.debug().live.banner"), "")
        self.sync.status = {"state": "down", "why": "the FTMO terminal is closed", "integrity": "ok", "server_now": None,
                            "terminal_open": False}
        self.b.wait("document.getElementById('termBanner').textContent.indexOf('FTMO terminal is closed') >= 0", timeout=15)
        self.assertTrue(self.b.eval("!document.getElementById('termBanner').classList.contains('hide')"))
        self.b.eval("document.getElementById('tbOpen').click()")
        self.b.wait("document.getElementById('stMsg').textContent.indexOf('fake start') >= 0", timeout=10)
        self.assertEqual(len(self.opened), 1)
        self.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None, "terminal_open": True}
        self.b.wait("document.getElementById('termBanner').classList.contains('hide')", timeout=15)
        self.b.wait("document.getElementById('stMsg').textContent.indexOf('Live again') >= 0", timeout=5)
        self.assertEqual([e for e in self.b.errors if "status of 400" not in e], [])

    def test_chart_reloads_when_the_change_counter_moves(self):
        self.sync.f = None
        self.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None, "terminal_open": True}
        live = self.live_all.iloc[:self.cut]
        a = live.index[-100].floor("5min")
        holed = live[(live.index < a) | (live.index >= a + pd.Timedelta(minutes=10))]   # two M5 bins missing
        self.write_live(holed)
        self.open_page("treload")
        self.b.pump(2)
        got, want = self.page_vs_feed()
        self.assertEqual(got, want)                                # the page = the feed (with its hole)
        self.write_live(live)                                      # the repair fills the hole...
        self.b.pump(4)
        got, want = self.page_vs_feed()
        self.assertNotEqual(got, want)                             # planted control: no counter move = stale chart
        self.assertEqual(len(want) - len(got), 0)                  # (same tail length; the two bins are missing inside)
        self.assertEqual(sum(1 for r in want if r[0] not in {g[0] for g in got}), 2)
        self.sync.revs["EURUSD"] = self.sync.rev("EURUSD") + 1     # ...and the counter moves: the chart reloads
        end = time.time() + 15
        while time.time() < end:
            self.b.pump(0.5)
            got, want = self.page_vs_feed()
            if got == want:
                break
        self.assertEqual(got, want)
        self.assertEqual(self.b.eval("WS.debug().live.rev[0]"), self.sync.rev("EURUSD"))


if __name__ == "__main__":
    unittest.main()
