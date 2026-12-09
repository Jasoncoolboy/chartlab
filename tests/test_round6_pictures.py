"""Round 6 Phase 1 (v0.15.0): a chart picture with each Telegram / e-mail alert (``pictures.py``, ``alerts.py``).

What is proven here (docs/ROUND6_PLAN.md section 3):
* **No bar after the fire is drawn.** ``pictures.cut_bars`` gives the same bars on the full data as on the data CUT at the
  fire (only bars complete by then): 300 random fire minutes on synthetic M1 (M1 / M15 / H1, intrabar too), and the
  engine's whole picture spec on priceData's real bars at random minutes, at H1 closes and around FTMO server midnights
  (where a previous-day level changes). A PLANTED leak (the fired bin taken whole from the finished frame) must be
  caught by the same comparison, or the test has no power.
* Prices keep the instrument's digits (a 5-digit pair and gold), unrounded.
* Telegram: one picture with the message as its caption; a long message first, then the picture; a digest's album; a
  REFUSED picture (4xx) still lets the text go; a 5xx is tried again later. E-mail: the PNG attached. The webhook stays
  text. Every channel points at a local fake endpoint: no real message is sent.
* The engine: the picture is made once (retries, the Log's re-send and the other channel reuse it); no browser or
  pictures switched off = text only, as before; a picture that fails never stops the text; the check pass never waits
  for a picture (control: the planted slow picture does slow the sender).
* The page: the Channels panel shows the browser, saves the switches, sends a test picture; a new alert stores the
  chart's timeframe (``chart_tf``), the picture's timeframe.
"""
from __future__ import annotations

import importlib.util
import json
import os
import random
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from email import message_from_bytes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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


if np is not None:
    _load_package()
    from chartlab import alerts, browser, feeds, pictures, server  # noqa: E402

HAVE_BROWSER = np is not None and browser.find_browser()[0] is not None
_REAL_CUT = pictures.cut_bars if np is not None else None       # the leaky control wraps the real one
PNG = b"\x89PNG\r\n\x1a\n"


def _utc(s: str) -> int:
    return int(pd.Timestamp(s).value // 1_000_000_000)


def png_size(data: bytes) -> tuple:
    assert data[:8] == PNG, "not a PNG"
    return struct.unpack(">II", data[16:24])


# ================================================================================================ synthetic bars
def synth_m1(minutes: int = 4 * 1440, start: int = 1_767_225_600, seed: int = 7):
    """A random-walk M1 frame with weekend-like holes (a quiet 2-hour gap each day)."""
    rng = np.random.default_rng(seed)
    t = start + 60 * np.arange(minutes, dtype=np.int64)
    keep = ((t // 60) % 1440) // 60 != 22                         # no bars 22:00-22:59 UTC (a daily break)
    t = t[keep]
    c = 1.1 + np.cumsum(rng.normal(0, 0.0002, len(t)))
    o = np.concatenate([[c[0]], c[:-1]])
    h = np.maximum(o, c) + rng.uniform(0, 0.0003, len(t))
    lo = np.minimum(o, c) - rng.uniform(0, 0.0003, len(t))
    v = rng.integers(1, 50, len(t)).astype(np.float64)
    return SimpleNamespace(t=t, o=o, h=h, l=lo, c=c, v=v)


def agg(m1, sec: int, end: int | None = None):
    """The ``sec`` bins of an M1 frame, COMPLETE ones only (a bin counts once its end is <= ``end``)."""
    end = int(m1.t[-1]) + 60 if end is None else int(end)
    b = m1.t // sec * sec
    u, first = np.unique(b, return_index=True)
    last = np.append(first[1:], len(b)) - 1
    hi, lo, vol = (np.maximum.reduceat(m1.h, first), np.minimum.reduceat(m1.l, first), np.add.reduceat(m1.v, first))
    ok = u + sec <= end                                   # every bin over its own rows first, then the complete ones
    return SimpleNamespace(t=u[ok], o=m1.o[first][ok], h=hi[ok], l=lo[ok], c=m1.c[last][ok], v=vol[ok])


def cut_m1(m1, end: int):
    k = int(np.searchsorted(m1.t, int(end), side="left"))           # minutes complete by `end` (t + 60 <= end)
    while k > 0 and int(m1.t[k - 1]) + 60 > end:
        k -= 1
    return SimpleNamespace(**{x: getattr(m1, x)[:k] for x in ("t", "o", "h", "l", "c", "v")})


def leaky_cut_bars(tf_frame, m1_frame, *, upto, part, bin_open, n=pictures.PIC_BARS if np is not None else 120, warm=0):
    """PLANTED LEAK: the fired bin taken WHOLE from the finished frame (its minutes after the fire included)."""
    rows = _REAL_CUT(tf_frame, m1_frame, upto=upto, part=part, bin_open=bin_open, n=n, warm=warm)
    if rows["fired"] is not None:
        i = int(np.searchsorted(tf_frame.t, rows["t"][rows["fired"]]))
        if i < len(tf_frame.t) and int(tf_frame.t[i]) == rows["t"][rows["fired"]]:
            for k in ("o", "h", "l", "c"):
                rows[k][rows["fired"]] = float(getattr(tf_frame, k)[i])
    return rows


def _bars_equal(a: dict, b: dict) -> bool:
    return all(list(a[k]) == list(b[k]) for k in ("t", "o", "h", "l", "c")) and a["fired"] == b["fired"]


@unittest.skipIf(np is None, "needs numpy")
class TestCutBars(unittest.TestCase):
    """``cut_bars`` on the full data equals ``cut_bars`` on the data as it stood at the fire."""

    @classmethod
    def setUpClass(cls):
        cls.m1 = synth_m1()

    def cases(self, n=300, seed=11):
        rng = random.Random(seed)
        t = self.m1.t
        for _ in range(n):
            sec = rng.choice([60, 900, 3600])
            i = rng.randrange(200, len(t) - 200)
            intrabar = rng.random() < 0.4
            if intrabar:                     # a touch inside the M1 bar at t[i]: what had traded by then
                k = rng.randint(1, 3)
                part = {"t": int(t[i]), "o": float(self.m1.o[i]), "h": float(self.m1.h[i]) - 0.0001 * k,
                        "l": float(self.m1.l[i]) + 0.0001 * k, "c": float(self.m1.c[i]) + 0.00003}
                upto = int(t[i])
            else:
                part, upto = None, int(t[i]) + 60
            yield sec, upto, part

    def run_cut(self, fn, sec, upto, part):
        full_tf = agg(self.m1, sec)
        bo = lambda x: int(x) // sec * sec                                       # noqa: E731
        a = fn(full_tf, self.m1, upto=upto, part=part, bin_open=bo, n=120)
        cut = cut_m1(self.m1, upto)
        b = fn(agg(cut, sec, end=upto), cut, upto=upto, part=part, bin_open=bo, n=120)
        return a, b

    def test_bars_end_at_the_fire_and_equal_the_cut_data(self):
        n = 0
        for sec, upto, part in self.cases():
            a, b = self.run_cut(pictures.cut_bars, sec, upto, part)
            self.assertTrue(_bars_equal(a, b), f"tf {sec} s, upto {upto}, part {bool(part)}")
            self.assertLess(a["t"][-1], upto if part is None else upto + 1)
            self.assertEqual(a["fired"], len(a["t"]) - 1)
            self.assertLessEqual(len(a["t"]), 120)
            n += 1
        self.assertEqual(n, 300)

    def test_planted_leak_is_caught(self):
        """The same comparison catches a builder that reads the finished fired bin (power of the test above)."""
        caught = sum(not _bars_equal(*self.run_cut(leaky_cut_bars, sec, upto, part))
                     for sec, upto, part in self.cases() if sec > 60 or part)
        self.assertGreater(caught, 100, "the planted leak must be visible in most cases")

    def test_the_fired_bar_is_m1_up_to_the_fire(self):
        sec, t = 900, self.m1.t
        i = int(np.searchsorted(t, int(t[3000]) // sec * sec + 7 * 60))      # 7 minutes into an M15 bin
        upto, bo = int(t[i]) + 60, int(t[i]) // sec * sec
        rows = pictures.cut_bars(agg(self.m1, sec), self.m1, upto=upto, part=None, bin_open=lambda x: x // sec * sec)
        j0 = int(np.searchsorted(t, bo))
        self.assertEqual(rows["t"][-1], bo)
        self.assertEqual(rows["o"][-1], float(self.m1.o[j0]))
        self.assertEqual(rows["h"][-1], float(self.m1.h[j0:i + 1].max()))
        self.assertEqual(rows["l"][-1], float(self.m1.l[j0:i + 1].min()))
        self.assertEqual(rows["c"][-1], float(self.m1.c[i]))
        # intrabar: the forming minute's own values so far, not the finished M1 bar's
        part = {"t": int(t[i]), "o": 1.0, "h": 2.0, "l": 0.5, "c": 1.5}
        rows = pictures.cut_bars(agg(self.m1, sec), self.m1, upto=int(t[i]), part=part,
                                 bin_open=lambda x: x // sec * sec)
        self.assertEqual((rows["h"][-1], rows["l"][-1], rows["c"][-1]), (2.0, 0.5, 1.5))

    def test_counts_and_warm_up(self):
        sec, upto = 3600, int(self.m1.t[-100]) + 60
        rows = pictures.cut_bars(agg(self.m1, sec), self.m1, upto=upto, part=None, bin_open=lambda x: x // sec * sec,
                                 n=50, warm=20)
        self.assertEqual(len(rows["t"]), 70)
        self.assertEqual(rows["fired"], 69)
        before = pictures.cut_bars(agg(self.m1, sec), self.m1, upto=int(self.m1.t[0]), part=None,
                                   bin_open=lambda x: x // sec * sec)
        self.assertEqual((before["t"], before["fired"]), ([], None), "a fire before the first bar draws nothing")


# ================================================================================================ real data
FEED = None
FULL = {}


def setUpModule():
    global FEED
    if HAVE_DATA:
        FEED = feeds.PriceDataFeed(REAL_PRICEDATA)


def full(sym, tf):
    fr = FULL.get((sym, tf))
    if fr is None:
        fr = FULL[(sym, tf)] = FEED.frame(sym, tf)
    return fr


class CutFeed:
    """priceData frames cut at UTC ``end``: only the bars COMPLETE by then - the data as it stood at ``end``."""
    complete_frames = True
    live = None
    name = "cut"

    def __init__(self, end):
        self.end, self._c = int(end), {}

    def frame(self, sym, tf):
        hit = self._c.get((sym, tf))
        if hit is None:
            fr = full(sym, tf)
            hi = int(np.searchsorted(fr.t, self.end, side="left"))
            while hi > 0 and self.bar_end(sym, tf, int(fr.t[hi - 1])) > self.end:
                hi -= 1
            hit = self._c[(sym, tf)] = SimpleNamespace(t=fr.t[:hi], o=fr.o[:hi], h=fr.h[:hi], l=fr.l[:hi],
                                                       c=fr.c[:hi], v=fr.v[:hi])
        return hit

    def bar_end(self, sym, tf, t):
        return FEED.bar_end(sym, tf, t)

    def bin_open(self, sym, tf, t):
        return FEED.bin_open(sym, tf, t)

    def symbols(self):
        return FEED.symbols()

    def symbol_info(self, sym):
        return FEED.symbol_info(sym)


class PinnedFeed(CutFeed):
    """The real data pinned at a fixed end (a refresh while the tests run changes nothing)."""


_DIRS: list = []


def tearDownModule():
    for d in _DIRS:
        shutil.rmtree(d, ignore_errors=True)


def _engine(feed, folder=None):
    if folder is None:
        folder = tempfile.mkdtemp(prefix="chartlab_r6pic_")
        _DIRS.append(folder)
    return alerts.AlertEngine(feed, alerts.AlertStore(Path(folder)))


def _spec_view(spec: dict) -> dict:
    tf = spec["defaultTimeframe"]
    bars = {k: spec["timeframes"][tf][k] for k in ("time", "open", "high", "low", "close")}
    lines = {i["name"]: i.get("values") for i in (spec.get("indicators") or {}).get(tf, [])}
    return {"bars": bars, "lines": lines, "zones": spec["overlay"]["zones"]}


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class TestPictureSpecNoLookAhead(unittest.TestCase):
    """The engine's whole picture spec (bars + marks) is the same on the full data and on the data cut at the fire."""

    END = None

    @classmethod
    def setUpClass(cls):
        cls.END = _utc("2026-12-01 00:00")
        cls.full = PinnedFeed(cls.END)

    def compare(self, a: dict, sym: str, bar_t: int, bar_tf: str, *, intrabar=False, digits=5) -> tuple:
        e_full = _engine(self.full)
        a = {**a, "geom": alerts.check_geom(a["geom"])}
        m1 = self.full.frame(sym, "M1")
        j = int(np.searchsorted(m1.t, bar_t))
        rec = e_full._pic_recipe(a, sym, bar_t, bar_tf, intrabar=intrabar, close=float(m1.c[j]),
                                 high=float(m1.h[j]), low=float(m1.l[j]), name="cut", digits=digits)
        s_full = e_full.picture_spec(rec)
        cut_at = rec["upto"]
        e_cut = _engine(CutFeed(cut_at))
        s_cut = e_cut.picture_spec(rec)
        return _spec_view(s_full), _spec_view(s_cut), rec, s_full

    def fires(self):
        rng = random.Random(5)
        m1 = self.full.frame("EURUSD", "M1")
        lo = int(np.searchsorted(m1.t, _utc("2026-06-01")))
        mins = [int(m1.t[rng.randrange(lo, len(m1.t) - 10)]) for _ in range(12)]
        h1 = self.full.frame("EURUSD", "H1")
        h1s = [int(h1.t[rng.randrange(len(h1.t) - 3000, len(h1.t) - 5)]) for _ in range(8)]
        gm = self.full.frame("XAUUSD", "M1")
        mid = []                                                     # around FTMO server midnights (D1 changes)
        for d in range(6):
            day = FEED.bin_open("XAUUSD", "D1", _utc("2026-11-10 12:00") + d * 86400)
            k = int(np.searchsorted(gm.t, day))
            mid += [int(gm.t[k]), int(gm.t[k - 1])]
        return mins, h1s, mid

    def test_the_picture_equals_the_cut_data(self):
        mins, h1s, mid = self.fires()
        rsi = {"kind": "indicator", "a": {"src": "ind", "id": "RSI", "params": {"length": 14}, "key": "RSI"},
               "b": {"src": "value", "value": 60.0}}
        ema = {"kind": "indicator", "a": {"src": "ind", "id": "EMA", "params": {"length": 9}, "key": "EMA"},
               "b": {"src": "ind", "id": "EMA", "params": {"length": 21}, "key": "EMA"}}
        n = 0
        for t in mins:
            for intrabar in (False, True):
                a = {"tf": "M1", "geom": {"kind": "level", "price": 1.1}, "cond": "cross", "chart_tf": "M15"}
                f, c, rec, _ = self.compare(a, "EURUSD", t, "M1", intrabar=intrabar)
                self.assertEqual(f, c, f"level EURUSD M15 at {t} intrabar {intrabar}")
                self.assertLess(f["bars"]["time"][-1], rec["upto"] if not intrabar else rec["upto"] + 1)
                n += 1
        for t in h1s:
            for g in (rsi, ema):
                a = {"tf": "H1", "geom": g, "cond": "cross_up"}
                f, c, rec, _ = self.compare(a, "EURUSD", t, "H1")
                self.assertEqual(f, c, f"indicator H1 at {t}")
                self.assertTrue(f["lines"], "the indicator lines are drawn")
                n += 1
        for t in mid:
            a = {"tf": "M1", "geom": {"kind": "period", "tf": "D1", "level": "high"}, "cond": "cross", "chart_tf": "H1"}
            f, c, rec, _ = self.compare(a, "XAUUSD", t, "M1", digits=2)
            self.assertEqual(f, c, f"period D1 high XAUUSD at {t}")
            n += 1
        self.assertEqual(n, 12 * 2 + 8 * 2 + 12)

    def test_planted_leak_is_caught_on_real_data(self):
        mins, h1s, _ = self.fires()
        caught = 0
        with mock.patch.object(pictures, "cut_bars", leaky_cut_bars):
            for t in h1s[:4] + mins[:6]:
                tf = "H1" if t in h1s else "M1"
                a = ({"tf": "M1", "geom": {"kind": "level", "price": 1.1}, "cond": "cross", "chart_tf": "H4"}
                     if tf == "M1" else {"tf": "H1", "geom": {"kind": "level", "price": 1.1}, "cond": "close_above"})
                f, c, _, _ = self.compare(a, "EURUSD", t, tf)
                caught += f != c
        self.assertGreater(caught, 3, "the leaky builder must be caught (else the cut test has no power)")

    def test_prices_keep_their_digits(self):
        for sym, d in (("EURUSD", 5), ("XAUUSD", 2)):
            m1 = self.full.frame(sym, "M1")
            t = int(m1.t[-5000])
            a = {"tf": "M1", "geom": {"kind": "level", "price": float(m1.c[-5000])}, "cond": "cross", "chart_tf": "M5"}
            _, _, rec, spec = self.compare(a, sym, t, "M1", digits=d)
            self.assertEqual(spec["precision"], d)
            m5 = self.full.frame(sym, "M5")
            blk = spec["timeframes"]["M5"]
            k = int(np.searchsorted(m5.t, blk["time"][0]))
            self.assertEqual(blk["close"][:-1], [float(x) for x in m5.c[k:k + len(blk["close"]) - 1]],
                             "the closes, unrounded")
            self.assertIn(f"{float(m1.c[-5000]):.{d}f}", json.dumps(spec["overlay"]["zones"]))


# ================================================================================================ the senders
class Endpoint:
    """A local HTTP endpoint (Telegram's API shape) that records every POST. ``codes`` {path suffix: [status, ...]}
    answers the next calls on that path with those statuses (else 200)."""

    def __init__(self):
        self.calls, self.codes = [], {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.calls.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(n)})
                code = 200
                for suffix, lst in outer.codes.items():
                    if self.path.endswith(suffix) and lst:
                        code = lst.pop(0)
                raw = b'{"ok": true, "result": {}}' if code == 200 else b'{"ok": false, "description": "no"}'
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def methods(self):
        return [c["path"].rsplit("/", 1)[1] for c in self.calls]

    def form(self, call) -> dict:
        """A multipart call's parts: {name: bytes}."""
        ctype = call["headers"].get("Content-Type")
        msg = message_from_bytes(f"Content-Type: {ctype}\r\n\r\n".encode() + call["body"])
        return {p.get_param("name", header="content-disposition"): p.get_payload(decode=True) for p in msg.get_payload()}

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None, context=None):
        pass

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


def _pngs(folder: Path, n: int) -> list:
    out = []
    for i in range(n):
        p = Path(folder) / f"p{i}.png"
        p.write_bytes(PNG + b"\x00\x00\x00\rIHDR" + struct.pack(">II", 10, 10) + bytes(20) + bytes([i]))
        out.append(p)
    return out


@unittest.skipIf(np is None, "needs numpy")
class TestSenders(unittest.TestCase):
    def setUp(self):
        self.fake = Endpoint()
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r6send_"))
        self.cfg = {"token": "123:TEST-TOKEN-xyz", "chat_id": "42", "api_base": self.fake.url}

    def tearDown(self):
        self.fake.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_one_picture_carries_the_message_as_its_caption(self):
        p = _pngs(self.tmp, 1)
        r = alerts.send_telegram(self.cfg, "EURUSD touched 1.08716", pictures=p, captions=["cap"])
        self.assertEqual(r, "sent + picture")
        self.assertEqual(self.fake.methods(), ["sendPhoto"])
        f = self.fake.form(self.fake.calls[0])
        self.assertEqual((f["chat_id"], f["caption"]), (b"42", b"EURUSD touched 1.08716"))
        self.assertEqual(f["photo"], p[0].read_bytes())

    def test_a_long_message_goes_first_then_the_picture(self):
        p = _pngs(self.tmp, 1)
        r = alerts.send_telegram(self.cfg, "x" * 1500, pictures=p, captions=["the caption"])
        self.assertEqual((r, self.fake.methods()), ("sent + picture", ["sendMessage", "sendPhoto"]))
        self.assertEqual(self.fake.form(self.fake.calls[1])["caption"], b"the caption")

    def test_a_digest_album(self):
        p = _pngs(self.tmp, 3)
        r = alerts.send_telegram(self.cfg, "ChartLab: 3 alerts", pictures=p, captions=["a", "b", "c"])
        self.assertEqual((r, self.fake.methods()), ("sent + 3 pictures", ["sendMessage", "sendMediaGroup"]))
        f = self.fake.form(self.fake.calls[1])
        media = json.loads(f["media"])
        self.assertEqual([m["media"] for m in media], ["attach://p0", "attach://p1", "attach://p2"])
        self.assertEqual([m["caption"] for m in media], ["a", "b", "c"])
        self.assertEqual([f[f"p{i}"] for i in range(3)], [x.read_bytes() for x in p])
        many = _pngs(self.tmp, 12)
        alerts.send_telegram(self.cfg, "12", pictures=many)
        self.assertEqual(len(json.loads(self.fake.form(self.fake.calls[-1])["media"])), 10, "an album holds 10")

    def test_a_refused_picture_lets_the_text_go(self):
        p = _pngs(self.tmp, 1)
        self.fake.codes = {"/sendPhoto": [400]}
        r = alerts.send_telegram(self.cfg, "short", pictures=p)
        self.assertTrue(r.startswith("sent; picture refused: Telegram HTTP 400"), r)
        self.assertEqual(self.fake.methods(), ["sendPhoto", "sendMessage"])
        self.assertNotIn("TEST-TOKEN", r, "the token never shows")
        self.fake.calls.clear()
        self.fake.codes = {"/sendMediaGroup": [413]}
        r = alerts.send_telegram(self.cfg, "digest", pictures=_pngs(self.tmp, 2))
        self.assertTrue(r.startswith("sent; 2 pictures failed"), r)
        self.assertEqual(self.fake.methods(), ["sendMessage", "sendMediaGroup"], "the text went once, no raise")

    def test_a_server_error_is_tried_again_later(self):
        self.fake.codes = {"/sendPhoto": [502]}
        with self.assertRaises(alerts.SendError):
            alerts.send_telegram(self.cfg, "short", pictures=_pngs(self.tmp, 1))
        self.assertEqual(self.fake.methods(), ["sendPhoto"], "no text alone: the whole message goes again")

    def test_email_attaches_the_pictures(self):
        p = _pngs(self.tmp, 2)
        FakeSMTP.sent.clear()
        with mock.patch.object(alerts.smtplib, "SMTP", FakeSMTP):
            r = alerts.send_email({"host": "smtp.example.test", "port": 587, "to": "me@example.test"}, "Subj", "Body",
                                  pictures=p)
        self.assertEqual(r, "sent + 2 pictures")
        msg = FakeSMTP.sent[0]
        att = [x for x in msg.iter_attachments()]
        self.assertEqual([x.get_content_type() for x in att], ["image/png", "image/png"])
        self.assertEqual([x.get_content() for x in att], [x.read_bytes() for x in p])
        self.assertIn("Body", msg.get_body(("plain",)).get_content())

    def test_the_webhook_stays_text(self):
        r = alerts.send("webhook", {"url": self.fake.url + "/hook"}, "s", "hello", {"k": 1}, pictures=_pngs(self.tmp, 1))
        self.assertEqual(r, "sent")
        self.assertEqual(json.loads(self.fake.calls[0]["body"])["text"], "hello")


# ================================================================================================ the engine
@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and a browser")
class TestEngineDelivery(unittest.TestCase):
    """The engine's outbox with pictures (real bars pinned at 2026-12-01, a headless browser, a local fake Telegram)."""

    def setUp(self):
        pictures.reset_status()
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r6eng_"))
        self.fake = Endpoint()
        self.feed = PinnedFeed(_utc("2026-12-01 00:00"))
        self.eng = _engine(self.feed, self.tmp)
        self.eng.store.set_config({"telegram": {"enabled": True, "token": "123:TEST-TOKEN-xyz", "chat_id": "1",
                                                "api_base": self.fake.url}})

    def tearDown(self):
        self.fake.close()
        pictures.reset_status()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fire(self, n=1, sym="EURUSD", chans=("app", "telegram")):
        m1 = self.feed.frame(sym, "M1")
        evs = []
        for k in range(n):
            j = len(m1.t) - 500 - 37 * k
            a = {"tf": "M1", "geom": {"kind": "level", "price": float(m1.c[j])}, "cond": "cross", "chart_tf": "M15",
                 "channels": list(chans)}
            rec = self.eng._pic_recipe(a, sym, int(m1.t[j]), "M1", close=float(m1.c[j]), name=f"t{k}", digits=5)
            evs.append(self.eng.store.add_event({"alert": f"a{k}", "symbol": sym, "name": f"t{k}", "tf": "M1",
                                                 "bar_t": int(m1.t[j]), "text": f"ChartLab alert: t{k}",
                                                 "channels": list(chans), "detected": 0, "sent": {}, "pic": rec}))
        self.eng._dispatch_all(evs)
        return evs

    def sent(self, seq):
        return self.eng.store.logged(seq)["sent"]

    def test_a_fired_alert_goes_with_its_picture(self):
        ev = self.fire()[0]
        self.assertEqual(self.eng.pump(), 1)
        self.assertEqual(self.fake.methods(), ["sendPhoto"])
        pic = pictures.picture_path(self.tmp / "pictures", ev["seq"])
        self.assertEqual(png_size(pic.read_bytes()), (pictures.PIC_W, pictures.PIC_H))
        self.assertEqual(self.fake.form(self.fake.calls[0])["photo"], pic.read_bytes())
        self.assertEqual(self.sent(ev["seq"])["telegram"], "sent + picture")

    def test_a_retry_and_the_resend_reuse_the_picture(self):
        ev = self.fire()[0]
        self.fake.codes = {"/sendPhoto": [500]}
        self.eng.pump()
        self.assertIn("retry 1/", self.sent(ev["seq"])["telegram"])
        self.assertEqual(self.eng.pictures_made, 1)
        self.eng.pump(now=time.time() + 60)
        self.assertEqual(self.sent(ev["seq"])["telegram"], "sent + picture")
        self.eng.resend(ev["seq"])
        self.assertEqual(self.eng.pictures_made, 1, "made once: the retry and the re-send reuse it")
        self.assertEqual(self.fake.methods(), ["sendPhoto", "sendPhoto", "sendPhoto"])

    def test_no_browser_or_switched_off_means_text_only(self):
        with mock.patch.dict(os.environ, {"CHARTLAB_BROWSER": "off"}):
            pictures.reset_status()
            ev = self.fire()[0]
            self.eng.pump()
            self.assertEqual((self.fake.methods(), self.sent(ev["seq"])["telegram"]), (["sendMessage"], "sent"))
            self.assertIn("turned off", self.eng.status()["pictures"]["why"])
        pictures.reset_status()
        self.fake.calls.clear()
        self.eng.store.set_config({"pictures": {"telegram": False}})
        ev = self.fire()[0]
        self.eng.pump()
        self.assertEqual((self.fake.methods(), self.sent(ev["seq"])["telegram"]), (["sendMessage"], "sent"))
        self.assertEqual(self.eng.pictures_made, 0)

    def test_a_digest_carries_an_album(self):
        evs = self.fire(3)
        self.eng.pump()
        self.assertEqual(self.fake.methods(), ["sendMessage", "sendMediaGroup"])
        self.assertEqual({self.sent(e["seq"])["telegram"] for e in evs}, {"sent + 3 pictures (digest of 3)"})

    def test_a_failed_picture_never_stops_the_text(self):
        ev = self.fire()[0]
        with self.eng._out_lock:
            self.eng._outbox[0]["pic"] = {**self.eng._outbox[0]["pic"], "upto": _utc("2015-01-01")}   # no bars then
        self.eng.pump()
        self.assertEqual(self.fake.methods(), ["sendMessage"])
        self.assertTrue(self.sent(ev["seq"])["telegram"].startswith("sent; picture failed: no EURUSD M15 bars"),
                        self.sent(ev["seq"])["telegram"])

    def test_the_check_pass_never_waits_for_a_picture(self):
        real = pictures.Renderer.render

        def slow(rd, seq, spec):
            time.sleep(2.0)
            return real(rd, seq, spec)

        with mock.patch.object(pictures.Renderer, "render", slow):
            t0 = time.perf_counter()
            self.fire()                                           # what the check pass does: log + queue
            queued = time.perf_counter() - t0
            t1 = time.perf_counter()
            self.eng.pump()                                       # the sender thread's work
            sent = time.perf_counter() - t1
        self.assertLess(queued, 0.5, "the check pass only queues")
        self.assertGreater(sent, 2.0, "control: the planted slow picture does slow the sender")

    def test_the_test_message_with_a_picture(self):
        self.eng.store.set_config({"telegram": {"enabled": True}})
        self.assertEqual(self.eng.send_test("telegram", picture=True), "sent + picture")
        self.assertEqual(self.fake.methods(), ["sendPhoto"])
        with self.assertRaises(alerts.AlertError):
            self.eng.send_test("webhook", picture=True)

    def test_old_pictures_are_cleaned(self):
        folder = self.tmp / "pictures"
        folder.mkdir(parents=True, exist_ok=True)
        old, new = folder / "1.png", folder / "2.png"
        old.write_bytes(PNG)
        new.write_bytes(PNG)
        os.utime(old, (time.time() - 31 * 86400,) * 2)
        self.assertEqual(pictures.clean_old(folder), 1)
        self.assertEqual((old.exists(), new.exists()), (False, True))


@unittest.skipIf(np is None, "needs numpy")
class TestChartTimeframe(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(prefix="chartlab_r6tf_")
        _DIRS.append(d)
        self.st = alerts.AlertStore(Path(d))
        self.info = lambda s: {"symbol": "EURUSD", "digits": 5, "pip": 0.0001,
                               "timeframes": ["M1", "M5", "M15", "H1", "H4", "D1"]}

    def test_chart_tf_is_stored_and_checked(self):
        a = self.st.create({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level", "price": 1.1},
                            "chart_tf": "m60"}, symbol_info=self.info)
        self.assertEqual(a["chart_tf"], "H1")
        with self.assertRaises(alerts.AlertError):
            self.st.create({"symbol": "EURUSD", "cond": "cross", "geom": {"kind": "level", "price": 1.1},
                            "chart_tf": "X9"}, symbol_info=self.info)

    def test_the_pictures_timeframe(self):
        eng = alerts.AlertEngine(SimpleNamespace(live=None), self.st)
        rec = lambda a: eng._pic_recipe(a, "EURUSD", 1_800_000_000, a["tf"], close=1.1)       # noqa: E731
        g = {"kind": "level", "price": 1.1}
        self.assertEqual(rec({"tf": "M1", "geom": g, "cond": "cross", "chart_tf": "H4"})["tf"], "H4")
        self.assertEqual(rec({"tf": "M1", "geom": g, "cond": "cross"})["tf"], "M15", "Q1: older alerts use M15")
        bar = eng._pic_recipe({"tf": "H1", "geom": g, "cond": "close_above"}, "EURUSD", 1_800_000_000 // 3600 * 3600,
                              "H1", close=1.1)
        self.assertEqual(bar["tf"], "H1")


# ================================================================================================ the page
@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and a browser")
class PicturesPageTest(unittest.TestCase):
    """Headless browser on priceData's bars, a temp workspace, a free port (never the owner's), the engine thread off;
    Telegram to a local fake endpoint only."""

    @classmethod
    def setUpClass(cls):
        pictures.reset_status()
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_r6page_"))
        cls.fake = Endpoint()
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False,
                                     feed=feeds.PriceDataFeed(REAL_PRICEDATA))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.srv.alert_store.set_config({"telegram": {"enabled": True, "token": "123:TEST-TOKEN-xyz", "chat_id": "1",
                                                     "api_base": cls.fake.url}})
        cls.b = browser.Browser(width=1500, height=900, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.fake.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def js(self, expr, timeout=None):
        return self.b.eval(expr, timeout=timeout)

    def test_channels_panel_and_chart_tf(self):
        self.b.goto(self.url + "?win=r6pic&symbol=EURUSD&tf=H1")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.alerts()", timeout=90)
        self.js("WS.idle()", timeout=60)
        # the Channels panel: the browser found, the switches saved, a test picture sent
        self.js("WS.alerts().channels()")
        self.b.wait("document.getElementById('pSt')", timeout=20)
        self.assertTrue(self.js("document.getElementById('pSt').textContent").startswith("on: "),
                        self.js("document.getElementById('pSt').textContent"))
        self.js("document.getElementById('pEm').checked = false")
        self.js("document.getElementById('cSave').click()")
        self.b.wait("document.getElementById('cMsg').textContent === 'saved'", timeout=20)
        self.assertEqual(self.srv.alert_store.config()["pictures"], {"telegram": True, "email": False})
        self.js("document.getElementById('tTestP').click()")
        self.b.wait("/telegram: /.test(document.getElementById('cMsg').textContent)", timeout=60)
        self.assertEqual(self.js("document.getElementById('cMsg').textContent"), "telegram: sent + picture")
        self.assertEqual(self.fake.methods()[-1], "sendPhoto")
        self.js("document.getElementById('mClose').click()")
        # a new price alert stores the chart's timeframe
        price = self.js("WS.cells()[0].B.c[WS.cells()[0].B.c.length - 1]")
        self.js(f"WS.alerts().dialog({{symbol: 'EURUSD', price: {price}}})")
        self.b.wait("document.getElementById('aGo') && document.getElementById('aPrice')", timeout=20)
        self.js("document.getElementById('aGo').click()")
        self.b.wait("WS.debug().alerts.length === 1", timeout=20)
        self.assertEqual(self.srv.alert_store.alerts[0]["chart_tf"], "H1")
        self.assertEqual([e for e in self.b.errors if e.startswith("exception")], [], "page errors")


if __name__ == "__main__":
    unittest.main()
