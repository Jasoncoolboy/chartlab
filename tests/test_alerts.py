"""Alerts (``alerts.py``) and the drawing revisions of the workstation server.

What it proves:

* the trigger rules, on hand-made bars (every condition, the previous-close rule, the zone rules);
* the ENGINE on real priceData M1 / H1 bars fires on exactly the bar an independent brute-force walk finds, reads no bar
  opening before ``since``, fires a close alert only on a COMPLETE bar, honours the cooldown and expiry, and follows
  a drawing it was made from (moved, then removed);
* the senders put the right message on the wire (a fake Telegram API, a fake webhook, a fake SMTP class): no real
  message is ever sent by the tests, and the stored secrets never come back to the page or into an error;
* a drawings save with a stale revision is refused with 409 and the other side's drawings.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import numpy as np
    import pandas as pd
except ImportError:  # pragma: no cover
    np = pd = None

ROOT = Path(__file__).resolve().parents[1]
REAL_PRICEDATA = Path(r"C:\personalCode\tradingProjects\priceData")
HAVE_DATA = pd is not None and (REAL_PRICEDATA / "data" / "clean" / "EURUSD" / "EURUSD_M1.parquet").exists()


def _load_package():
    existing = sys.modules.get("chartlab")
    if existing is not None and Path(existing.__file__).resolve().parent == ROOT:
        return existing
    spec = importlib.util.spec_from_file_location(
        "chartlab", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["chartlab"] = module
    spec.loader.exec_module(module)
    return module


if pd is not None:
    _load_package()
    from chartlab import alerts, feeds, server  # noqa: E402


def _utc(s: str) -> int:
    return int(pd.Timestamp(s).value // 1_000_000_000)


# ------------------------------------------------------------------------------------------------ fakes
class FakeEndpoint:
    """A local HTTP server that records every POST / GET and answers like the Telegram Bot API."""

    def __init__(self):
        self.calls = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _answer(self, body):
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.calls.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n)})
                self._answer({"ok": True, "result": {}})

            def do_GET(self):
                outer.calls.append({"path": self.path, "headers": dict(self.headers), "body": b""})
                self._answer({"ok": True, "result": [{"update_id": 1, "message": {"chat": {
                    "id": 4242, "type": "private", "first_name": "Owner"}}}]})

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.log = host, port, []

    def starttls(self, context=None):
        self.log.append("starttls")

    def login(self, user, password):
        self.log.append(("login", user, password))

    def send_message(self, msg):
        FakeSMTP.sent.append({"host": self.host, "port": self.port, "log": list(self.log), "to": msg["To"],
                              "subject": msg["Subject"], "body": msg.get_content()})

    def quit(self):
        pass


# ------------------------------------------------------------------------------------------------ rules
@unittest.skipUnless(np is not None, "numpy missing")
class TestRules(unittest.TestCase):
    T = [0, 60, 120, 180, 240]
    H = [1.095, 1.12, 1.13, 1.11, 1.09]
    L = [1.08, 1.10, 1.11, 1.065, 1.07]
    C = [1.09, 1.115, 1.12, 1.09, 1.08]

    def h(self, cond, geom, prev_c=1.085):
        return alerts.hits(cond, geom, self.T, self.H, self.L, self.C, -60, prev_c).tolist()

    def test_level_conditions(self):
        g = {"kind": "level", "price": 1.10}
        self.assertEqual(self.h("cross_up", g), [1], "prev close 1.09 < 1.10 <= high 1.12")
        self.assertEqual(self.h("cross_down", g), [3], "prev close 1.12 > 1.10 >= low 1.08")
        self.assertEqual(self.h("cross", g), [1, 3])
        self.assertEqual(self.h("above", g), [1, 2, 3])
        self.assertEqual(self.h("below", g), [0, 1, 3, 4])
        self.assertEqual(self.h("close_above", g), [1])
        self.assertEqual(self.h("close_below", g), [3])
        self.assertEqual(self.h("cross_up", g, prev_c=None), [1], "no previous close: the first bar cannot cross")

    def test_zone_conditions(self):
        z = {"kind": "zone", "low": 1.105, "high": 1.115}
        self.assertEqual(self.h("enter", z), [1, 3], "prev close outside and the bar reaches in")
        self.assertEqual(self.h("exit", z), [2], "prev close 1.115 inside, high 1.13 leaves")
        with self.assertRaises(alerts.AlertError):
            self.h("cross", z)

    def test_line_reads_its_value_at_each_bar(self):
        g = {"kind": "line", "t1": 0, "p1": 1.10, "t2": 240, "p2": 1.06}       # falls 0.01 a bar
        self.assertEqual(self.h("cross_down", g), [3], "bar 3: prev close 1.12 > line 1.08 at bar 2, low 1.065 <= 1.07")
        self.assertEqual(self.h("cross_down", {"kind": "level", "price": 1.07}), [3, 4],
                         "a flat 1.07: bar 4 (prev 1.09, low 1.07) crosses it too; the falling line was at 1.06 there")
        self.assertAlmostEqual(float(alerts.level_at(g, [120])[0]), 1.08)

    def test_geometry_from_drawings(self):
        self.assertEqual(alerts.geom_from_drawing({"kind": "horizontal-ray", "points": [{"time": 5, "price": 1.2}]}),
                         {"kind": "level", "price": 1.2})
        self.assertEqual(alerts.geom_from_drawing({"kind": "rectangle", "points": [{"time": 1, "price": 1.3},
                                                                                     {"time": 9, "price": 1.1}]}),
                         {"kind": "zone", "low": 1.1, "high": 1.3})
        self.assertEqual(alerts.geom_from_drawing({"kind": "ray", "points": [{"time": 1, "price": 1.0},
                                                                               {"time": 9, "price": 2.0}]})["kind"], "line")
        with self.assertRaises(alerts.AlertError):
            alerts.geom_from_drawing({"kind": "fib-retracement", "points": []})


# ------------------------------------------------------------------------------------------------ engine on real bars
def brute_first(fr, since, cond, g, complete_end=None, step=None):
    """The first bar opening at/after `since` meeting the condition: a plain loop, written apart from alerts.hits."""
    def lv(t):
        return g["price"] if g["kind"] == "level" else g["p1"] + (g["p2"] - g["p1"]) * (t - g["t1"]) / (g["t2"] - g["t1"])
    for i in range(len(fr.t)):
        t = int(fr.t[i])
        if t < since:
            continue
        if complete_end is not None and t + step > complete_end:
            return None
        if i == 0:
            continue
        pc, pt = float(fr.c[i - 1]), int(fr.t[i - 1])
        h, low, c = float(fr.h[i]), float(fr.l[i]), float(fr.c[i])
        if g["kind"] == "zone":
            out_prev, in_prev = pc < g["low"] or pc > g["high"], g["low"] <= pc <= g["high"]
            ok = (cond == "enter" and out_prev and h >= g["low"] and low <= g["high"]) or \
                 (cond == "exit" and in_prev and (h > g["high"] or low < g["low"]))
        elif cond == "cross_up":
            ok = pc < lv(pt) and h >= lv(t)
        elif cond == "cross_down":
            ok = pc > lv(pt) and low <= lv(t)
        elif cond == "cross":
            ok = (pc < lv(pt) and h >= lv(t)) or (pc > lv(pt) and low <= lv(t))
        elif cond == "close_above":
            ok = pc <= lv(pt) and c > lv(t)
        else:
            raise AssertionError(cond)
        if ok:
            return t
    return None


@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestEngineOnRealBars(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.srv = server.make_server(0, root=REAL_PRICEDATA, workspace=Path(cls.tmp.name) / "ws", alert_engine=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.feed, cls.store, cls.engine = cls.srv.feed, cls.srv.alert_store, cls.srv.alert_engine
        cls.m1 = cls.feed.frame("EURUSD", "M1")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def make(self, **body):
        body.setdefault("symbol", "EURUSD")
        st, j = self.call("POST", "/api/alerts", body)
        self.assertEqual(st, 200, j)
        return j["alert"]

    def fired(self, aid):
        return [e for e in self.store.events if e["alert"] == aid]

    def level_near(self, since, pips):
        i = int(np.searchsorted(self.m1.t, since))
        return round(float(self.m1.c[i - 1]) + pips * 0.0001, 5)

    def test_cross_up_down_and_zone_fire_on_the_brute_force_bar(self):
        checked = 0
        for since_s, pips in (("2025-03-10 08:00", 12), ("2025-11-03 00:00", -15), ("2026-06-15 13:30", 8),
                              ("2024-07-01 06:00", -20)):
            since = _utc(since_s)
            lv = self.level_near(since, pips)
            g = {"kind": "level", "price": lv}
            for cond in ("cross_up", "cross_down", "cross"):
                a = self.make(cond=cond, geom=g, since=since)
                self.engine.check()
                want = brute_first(self.m1, since, cond, g)
                got = [e["bar_t"] for e in self.fired(a["id"])]
                self.assertEqual(got[:1], [want] if want is not None else [], f"{cond} {lv} since {since_s}")
                if want is not None:
                    self.assertEqual(self.store.get(a["id"])["status"], "triggered")
                    checked += 1
            z = {"kind": "zone", "low": min(lv, lv - 0.0006), "high": lv}
            a = self.make(cond="enter", geom=z, since=since)
            self.engine.check()
            want = brute_first(self.m1, since, "enter", z)
            self.assertEqual([e["bar_t"] for e in self.fired(a["id"])][:1], [want] if want else [])
            checked += want is not None
        self.assertGreater(checked, 8)

    def test_no_bar_before_since_is_read(self):
        since = _utc("2025-09-17 12:00")
        i = int(np.searchsorted(self.m1.t, since))
        below = round(float(self.m1.l[i - 30:i + 1].min()) - 0.0050, 5)
        a = self.make(cond="above", geom={"kind": "level", "price": below}, since=since)   # true on every bar
        self.engine.check()
        self.assertEqual([e["bar_t"] for e in self.fired(a["id"])], [int(self.m1.t[i])], "the first bar at/after since")

    def test_line_alert_matches_the_brute_force(self):
        since = _utc("2026-02-02 09:00")
        i = int(np.searchsorted(self.m1.t, since))
        c0 = float(self.m1.c[i - 1])
        g = {"kind": "line", "t1": since - 7200, "p1": round(c0 + 0.0030, 5), "t2": since, "p2": round(c0 + 0.0020, 5)}
        a = self.make(cond="cross_up", geom=g, since=since)
        self.engine.check()
        want = brute_first(self.m1, since, "cross_up", g)
        self.assertIsNotNone(want)
        self.assertEqual([e["bar_t"] for e in self.fired(a["id"])][:1], [want])

    def test_close_alert_waits_for_a_complete_bar(self):
        h1 = self.feed.frame("EURUSD", "H1")
        since = _utc("2025-05-12 07:00")
        k = int(np.searchsorted(h1.t, since))
        g = {"kind": "level", "price": round(float(h1.c[k - 1]) + 0.0015, 5)}
        a = self.make(cond="close_above", geom=g, since=since, tf="H1")
        self.engine.check()
        want = brute_first(h1, since, "close_above", g)
        self.assertEqual([e["bar_t"] for e in self.fired(a["id"])][:1], [want] if want else [])
        # completeness: the last H1 bar counts only once the M1 data reaches its end
        last = int(h1.t[-1])
        data_end = int(self.m1.t[-1]) + 60
        self.assertEqual(int(np.searchsorted(h1.t, data_end - 3600, side="right")) == len(h1.t), last + 3600 <= data_end)

    def test_repeat_every_respects_the_cooldown_and_expiry(self):
        since = _utc("2025-12-01 00:00")
        i = int(np.searchsorted(self.m1.t, since))
        lv = round(float(self.m1.c[i]), 5)
        a = self.make(cond="cross", geom={"kind": "level", "price": lv}, since=since, repeat="every", cooldown_min=240)
        self.engine.check()
        ts = [e["bar_t"] for e in self.fired(a["id"])]
        self.assertGreater(len(ts), 3)
        self.assertTrue(all(b - a_ >= 240 * 60 for a_, b in zip(ts, ts[1:])), "4 h apart at least")
        self.assertEqual(self.store.get(a["id"])["status"], "active")
        st, j = self.call("POST", "/api/alerts", {"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level",
                                                  "price": 1.1}, "expires": 1})
        self.assertEqual(st, 400)
        b = self.make(cond="cross", geom={"kind": "level", "price": 1.1}, expires=int(alerts._now()) + 3600)
        self.engine.check(now=b["expires"] + 1)
        self.assertEqual(self.store.get(b["id"])["status"], "expired")

    def test_alert_follows_its_drawing_and_drawing_revisions(self):
        since = _utc("2025-10-06 10:00")
        lv = self.level_near(since, 10)
        st, j = self.call("GET", "/api/drawings/GBPUSD")
        rev0 = j["rev"]
        d = {"id": "hl1", "kind": "horizontal-line", "points": [{"time": since, "price": lv}], "name": "my level"}
        st, j = self.call("PUT", "/api/drawings/GBPUSD", {"drawings": [d], "base": rev0})
        self.assertEqual(st, 200)
        rev1 = j["rev"]
        self.assertNotEqual(rev1, rev0)
        st, j = self.call("PUT", "/api/drawings/GBPUSD", {"drawings": [], "base": rev0})      # stale: refused
        self.assertEqual(st, 409)
        self.assertTrue(j["conflict"])
        self.assertEqual((j["rev"], j["drawings"]), (rev1, [d]), "409 hands back theirs")
        a = self.make(symbol="GBPUSD", cond="cross_up", drawing_id="hl1", since=since)
        self.assertEqual((a["geom"], a["label"]), ({"kind": "level", "price": lv}, "my level"))
        d2 = dict(d, points=[{"time": since, "price": lv + 0.001}])
        st, j = self.call("PUT", "/api/drawings/GBPUSD", {"drawings": [d2], "base": rev1})
        self.assertEqual(st, 200)
        self.assertAlmostEqual(self.store.get(a["id"])["geom"]["price"], lv + 0.001)
        st, j = self.call("PUT", "/api/drawings/GBPUSD", {"drawings": []})                     # no base: legacy save
        self.assertEqual(st, 200)
        self.assertTrue(self.store.get(a["id"])["drawing_missing"])
        st, j = self.call("POST", "/api/alerts", {"symbol": "GBPUSD", "drawing_id": "nope"})
        self.assertEqual(st, 400)

    def test_events_endpoint_and_bad_requests(self):
        st, j = self.call("GET", "/api/alerts/events?since=0")
        self.assertEqual(st, 200)
        seq = j["seq"]
        for bad in ({"symbol": "NOPE", "geom": {"kind": "level", "price": 1}},
                    {"symbol": "EURUSD", "cond": "enter", "geom": {"kind": "level", "price": 1.1}},
                    {"symbol": "EURUSD", "cond": "close_above", "tf": "X9", "geom": {"kind": "level", "price": 1.1}},
                    {"symbol": "EURUSD", "geom": {"kind": "zone", "low": 2, "high": 1}}):
            st, j = self.call("POST", "/api/alerts", bad)
            if bad["geom"].get("kind") == "zone":
                self.assertEqual(st, 400, "a zone takes enter / exit only")
            else:
                self.assertEqual(st, 400, bad)
        # v0.13.0: a bar-close alert takes any timeframe the symbol has (W1 and MN too)
        st, j = self.call("POST", "/api/alerts", {"symbol": "EURUSD", "cond": "close_above", "tf": "W1",
                                                  "geom": {"kind": "level", "price": 1.1}})
        self.assertEqual((st, j["alert"]["tf"]), (200, "W1"))
        a = self.make(cond="cross", geom={"kind": "level", "price": 1.1})
        st, j = self.call("PUT", f"/api/alerts/{a['id']}", {"status": "paused"})
        self.assertEqual(j["alert"]["status"], "paused")
        st, j = self.call("DELETE", f"/api/alerts/{a['id']}")
        self.assertEqual(st, 200)
        st, j = self.call("GET", f"/api/alerts/events?since={seq}")
        self.assertTrue(all(e["seq"] > seq for e in j["events"]))


# ------------------------------------------------------------------------------------------------ senders
@unittest.skipUnless(HAVE_DATA, "priceData folder not present")
class TestSenders(unittest.TestCase):
    def setUp(self):
        self.fake = FakeEndpoint()
        self.tmp = tempfile.TemporaryDirectory()
        self.srv = server.make_server(0, root=REAL_PRICEDATA, workspace=Path(self.tmp.name) / "ws", alert_engine=False)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.store = self.srv.alert_store

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.fake.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_telegram_config_is_masked_and_a_fired_alert_reaches_the_bot(self):
        token = "123456:SECRET-TOKEN-abcdefgh"
        # the text path: chart pictures off (round 6; the picture path is tests/test_round6_pictures.py)
        st, j = self.call("PUT", "/api/alerts/config", {"telegram": {"enabled": True, "token": token, "chat_id": "4242",
                                                                     "api_base": self.fake.url},
                                                        "pictures": {"telegram": False, "email": False}})
        self.assertEqual(j["pictures"], {"telegram": False, "email": False})
        self.assertEqual(st, 200)
        self.assertNotIn(token, json.dumps(j), "the token never goes back to the page")
        self.assertTrue(j["telegram"]["token_set"])
        st, j = self.call("PUT", "/api/alerts/config", {"telegram": {"token": ""}})           # "" keeps it
        self.assertTrue(j["telegram"]["token_set"])
        st, j = self.call("POST", "/api/alerts/chats", {})
        self.assertEqual(j["chats"], [{"id": 4242, "name": "Owner", "type": "private"}])
        st, j = self.call("POST", "/api/alerts/test", {"channel": "telegram"})
        self.assertEqual((st, j["result"]), (200, "sent"))
        sent = json.loads(self.fake.calls[-1]["body"])
        self.assertEqual(self.fake.calls[-1]["path"], f"/bot{token}/sendMessage")
        self.assertEqual(sent["chat_id"], "4242")
        self.assertIn("test message", sent["text"])
        # a fired alert goes out with its bar time
        since = _utc("2025-03-10 08:00")
        m1 = self.srv.feed.frame("EURUSD", "M1")
        i = int(np.searchsorted(m1.t, since))
        st, j = self.call("POST", "/api/alerts", {"symbol": "EURUSD", "cond": "above", "since": since,
                                                  "geom": {"kind": "level", "price": round(float(m1.l[i]) - 0.01, 5)},
                                                  "channels": ["app", "telegram"], "message": "check the H4 zone"})
        ev = self.srv.alert_engine.check()
        self.assertEqual(len(ev), 1)
        out = self.srv.alert_engine.deliver(ev[0])
        self.assertEqual(out["sent"], {"app": "shown in the page", "telegram": "sent"})
        text = json.loads(self.fake.calls[-1]["body"])["text"]
        self.assertIn("EURUSD at or above", text)
        self.assertIn("check the H4 zone", text)
        self.assertIn(alerts.fmt_time(int(m1.t[i]), "MYT"), text)
        log = (Path(self.tmp.name) / "ws" / "alerts" / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(token, log)

    def test_errors_never_carry_the_token(self):
        token = "999:ANOTHER-SECRET-zzzzzz"
        cfg = {"enabled": True, "token": token, "chat_id": "1", "api_base": "http://127.0.0.1:9"}   # nothing listens
        with self.assertRaises(alerts.SendError) as cm:
            alerts.send_telegram(cfg, "x")
        self.assertNotIn(token, str(cm.exception))

    def test_webhook_formats(self):
        for fmt, check in (("discord", lambda b, h: json.loads(b) == {"content": "hello"}),
                           ("slack", lambda b, h: json.loads(b) == {"text": "hello"}),
                           ("ntfy", lambda b, h: b == b"hello" and h.get("Title") == "ChartLab alert"),
                           ("json", lambda b, h: json.loads(b)["alert"] == {"k": 1} and json.loads(b)["text"] == "hello")):
            self.assertEqual(alerts.send_webhook({"url": self.fake.url + "/hook", "format": fmt}, "hello", {"k": 1}), "sent")
            c = self.fake.calls[-1]
            self.assertTrue(check(c["body"], c["headers"]), fmt)
        with self.assertRaises(alerts.SendError):
            alerts.send_webhook({"url": "file:///etc/passwd"}, "x", {})

    def test_email_uses_starttls_and_login(self):
        orig = alerts.smtplib.SMTP
        alerts.smtplib.SMTP = FakeSMTP
        try:
            FakeSMTP.sent.clear()
            r = alerts.send_email({"host": "smtp.example.test", "port": 587, "security": "starttls", "user": "me",
                                   "password": "pw", "to": "me@example.test"}, "Subj", "Body text")
        finally:
            alerts.smtplib.SMTP = orig
        self.assertEqual(r, "sent")
        m = FakeSMTP.sent[0]
        self.assertEqual((m["host"], m["port"], m["log"], m["to"], m["subject"]),
                         ("smtp.example.test", 587, ["starttls", ("login", "me", "pw")], "me@example.test", "Subj"))
        self.assertIn("Body text", m["body"])


if __name__ == "__main__":
    unittest.main()
