"""Round 5, Phase 7 (owner request 12; docs/ROUND5_PLAN.md §4.6, docs/SETUPS_GUIDE.md): where a system puts its setups.

* ``setups_io.publish``: the file at ``<workspace>/setups/<system>/<MYT day>_<study>.json`` with its meta. The rows get
  the page's own checks before anything is written, on the very text that is written. A bad row, clock, timeframe,
  name or date is refused by name, with nothing written. numpy / pandas values are handled. The write is atomic: a
  failure keeps the old file and leaves no temp file, and a reader polling during 40 re-publishes only ever reads a
  whole file.
* Data integrity: FTMO server times in the rows reach the page as the UTC an independent reference gives (New York time
  + 7 h with zoneinfo, not ``sources.py``), across both 2026 DST switches; a time with its own zone is absolute.
* The inbox (``setups_io.Inbox`` and the server): grouped by system / study / date, rows per symbol, the old flat files
  still listed, review / temp / dot files skipped, a damaged file listed with its error. The stamp moves only when a
  file changes; a second poll reads no file; names that would leave the inbox are refused (400).
* The review beside the file: saved with a revision; a stale write gets 409 and the saved review; it survives a re-run
  of the study; bad marks / notes are refused.
* The CLI twin ``python run.py publish-setups``: a refused row exits non-zero and names the row.
* The page in headless Edge:
  - grouped by system and study; a file published while the page is open appears without a reload;
  - the symbol chips and every filter equal Python's own count;
  - ↑ / ↓ and ] step through what is shown, and the chart follows (symbol, timeframe, the entry in view);
  - marks and a note are saved beside the file and shown again after a reload and after the system re-publishes the
    file (which reloads in place, the current setup kept); a mark made in another window meanwhile is merged
    (409 -> both kept).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from chartlab import setups, setups_io  # noqa: E402

REAL_PRICEDATA = Path(r"C:\personalCode\tradingProjects\priceData")
HAVE_DATA = (REAL_PRICEDATA / "data" / "clean" / "EURUSD" / "EURUSD_M15.parquet").exists()
try:
    from cdp import Browser, edge_path  # noqa: E402
    HAVE_BROWSER = edge_path() is not None
except ImportError:  # pragma: no cover
    HAVE_BROWSER = False
NOW = dt.datetime(2026, 12, 8, 17, 50, tzinfo=dt.timezone.utc)          # 2026-12-09 01:50 in Malaysia
NY = ZoneInfo("America/New_York")


def ref_utc(server_wall: str) -> int:
    """The reference clock: FTMO server time = New York time + 7 h (independent of sources.py)."""
    w = dt.datetime.fromisoformat(server_wall) - dt.timedelta(hours=7)
    return int(w.replace(tzinfo=NY).timestamp())


def rows_basic():
    return [
        {"id": "eg-1", "dir": "long", "entry_time": "2026-11-20 10:15", "entry_price": 1.085, "stop": 1.083,
         "target": 1.089, "exit_time": "2026-11-20 14:00", "exit_price": 1.089, "net": 2, "net_unit": "R",
         "zone": {"start": "2026-11-19 08:00", "end": "2026-11-20 10:00", "low": 1.0835, "high": 1.0845}},
        {"id": "eg-2", "dir": "short", "symbol": "GBPUSD", "entry_time": "2026-11-21 09:00", "entry_price": 1.27,
         "stop": 1.272, "target": 1.266, "label": "EF retest"},
    ]


def tree(root: Path) -> list:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_su_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pub(self, rows, **kw):
        args = dict(clock="ftmo", symbol="EURUSD", timeframe="M15", workspace=self.tmp, now=NOW)
        args.update(kw)
        return setups_io.publish(kw.pop("system", "engulfingCore"), kw.pop("study", "s8e"), rows,
                                 **{k: v for k, v in args.items() if k not in ("system", "study")})

    def test_file_meta_and_the_page_reads_the_same_setups(self):
        p = setups_io.publish("engulfingCore", "s8e", rows_basic(), clock="ftmo", symbol="eurusd", timeframe="m15",
                              meta={"commit": "abc1234", "data_end": "2026-12-08 23:59", "notes": "book D"},
                              workspace=self.tmp, now=NOW)
        self.assertEqual(p, self.tmp / "setups" / "engulfingCore" / "2026-12-09_s8e.json")   # the Malaysian day
        doc = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(doc["meta"], {"commit": "abc1234", "data_end": "2026-12-08 23:59", "notes": "book D",
                                       "system": "engulfingCore", "study": "s8e",
                                       "generated_at": "2026-12-08T17:50:00Z"})
        self.assertEqual((doc["clock"], doc["symbol"], doc["timeframe"]), ("ftmo", "EURUSD", "M15"))
        self.assertEqual(doc["rows"], rows_basic())
        # the page's view (the server's parse) = the rules applied to the rows as handed in
        want = setups.setups_from_rows(rows_basic(), "M15", clock="ftmo", symbol="EURUSD", kind="setup")
        from chartlab import server
        got = server.parse_setups(doc, name="engulfingCore/2026-12-09_s8e")["setups"]
        self.assertEqual([server._setup_json(s) for s in want], got)
        self.assertEqual(tree(self.tmp), ["setups/engulfingCore/2026-12-09_s8e.json"])

    def test_refusals_name_the_row_and_write_nothing(self):
        bad_stop = rows_basic() + [{"id": "eg-3", "dir": "long", "entry_time": "2026-11-22 10:00", "entry_price": 1.08,
                                    "stop": 1.09}]
        cases = [
            (dict(rows=bad_stop), "row 2 (id 'eg-3'): a long stop must be on the losing side"),
            (dict(rows=rows_basic() + [dict(rows_basic()[0])]), "row 2 (id 'eg-1'): duplicate setup id 'eg-1'"),
            (dict(rows=[{"dir": "long", "entry_price": 1.0}]), "row 0: missing required 'entry_time'"),
            (dict(rows=[{"dir": "up", "entry_time": "2026-11-20 10:00", "entry_price": 1.0}]), "row 0: 'dir'"),
            (dict(rows=rows_basic(), clock=None), "clock"),
            (dict(rows=rows_basic(), clock="est"), "clock"),
            (dict(rows=rows_basic(), timeframe="M7x"), "not a timeframe"),
            (dict(rows=rows_basic(), system="../evil"), "bad system"),
            (dict(rows=rows_basic(), system="a/b"), "bad system"),
            (dict(rows=rows_basic(), system=""), "bad system"),
            (dict(rows=rows_basic(), system="CON"), "bad system"),          # a Windows device name
            (dict(rows=rows_basic(), system="nul.x"), "bad system"),
            (dict(rows=rows_basic(), study="s8e."), "bad study"),           # Windows would drop the dot
            (dict(rows=rows_basic(), study="s8e.review"), "bad study"),
            (dict(rows=rows_basic(), date="2026-13-01"), "bad date"),
            (dict(rows=[{"dir": "long", "entry_time": "2026-11-20 10:00", "entry_price": 1.0}], symbol=""), "no symbol"),
            (dict(rows={"not": "a list"}), "rows must be a list"),
            (dict(rows=rows_basic(), meta={"system": "other"}), "meta.system"),
        ]
        for kw, want in cases:
            with self.subTest(want=want):
                rows = kw.pop("rows")
                with self.assertRaises(setups_io.PublishError) as cm:
                    self.pub(rows, **kw)
                self.assertIn(want, str(cm.exception))
                self.assertEqual(tree(self.tmp), [], "nothing written")

    def test_numpy_and_pandas_values(self):
        rows = [{"id": "np-1", "dir": "long", "entry_time": pd.Timestamp("2026-11-20 10:15"),       # bare: FTMO time
                 "entry_price": np.float64(1.085), "stop": np.float64(1.083), "net": np.int64(-1), "net_unit": "R",
                 "exit_time": np.datetime64("2026-11-20T12:00"), "exit_price": float("nan")},
                {"id": "np-open", "dir": "long", "entry_time": pd.Timestamp("2026-11-20 11:00"), "entry_price": 1.085,
                 "exit_time": pd.NaT, "exit_price": np.nan, "net": pd.NA, "reason": None},     # an open trade
                {"id": "np-open2", "dir": "long", "entry_time": "2026-11-20 11:15", "entry_price": 1.085,
                 "exit_time": np.datetime64("NaT")},
                {"id": "np-2", "dir": "short", "entry_time": pd.Timestamp("2026-11-20 08:15", tz="UTC"),   # absolute
                 "entry_price": 1.0855, "stop": 1.0875}]
        p = self.pub(rows)
        doc = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(doc["rows"][0]["entry_time"], "2026-11-20T10:15:00")
        self.assertEqual(doc["rows"][0]["exit_time"], "2026-11-20T12:00:00")     # not integer nanoseconds
        self.assertIsNone(doc["rows"][0]["exit_price"])                           # NaN -> null
        self.assertEqual(doc["rows"][0]["net"], -1)
        self.assertEqual((doc["rows"][1]["exit_time"], doc["rows"][1]["exit_price"], doc["rows"][1]["net"]),
                         (None, None, None), "NaT / NaN / pd.NA -> null, not the text 'NaT'")
        self.assertIsNone(doc["rows"][2]["exit_time"])
        got = {s.id: s for s in setups.setups_from_rows(doc["rows"], "M15", clock="ftmo", symbol="EURUSD")}
        self.assertEqual(got["np-1"].entry_time, ref_utc("2026-11-20 10:15"))
        self.assertEqual(got["np-1"].exit_time, ref_utc("2026-11-20 12:00"))
        self.assertEqual(got["np-2"].entry_time, int(pd.Timestamp("2026-11-20 08:15", tz="UTC").timestamp()))
        self.assertIsNone(got["np-open"].exit_time)

    def test_atomic_write(self):
        p = self.pub(rows_basic())
        before = p.read_bytes()
        with mock.patch("chartlab.setups_io.os.replace", side_effect=OSError("disk refused (test)")):
            with self.assertRaises(OSError):
                self.pub(rows_basic()[:1])
        self.assertEqual(p.read_bytes(), before, "the old file is intact")
        self.assertEqual(tree(self.tmp), ["setups/engulfingCore/2026-12-09_s8e.json"], "no temp file left")
        # a reader polling while the study is re-published 40 times only ever reads a whole file
        big = [dict(rows_basic()[0], id=f"eg-{i}") for i in range(400)]
        seen, errors, stop = set(), [], threading.Event()

        def reader():
            while not stop.is_set():
                try:
                    seen.add(len(json.loads(p.read_text(encoding="utf-8"))["rows"]))
                except PermissionError:          # Windows: the rename can make an open fail for an instant
                    pass
                except Exception as exc:          # noqa: BLE001 - a half-written file would land here
                    errors.append(repr(exc))
        t = threading.Thread(target=reader)
        t.start()
        try:
            for k in range(40):
                for _ in range(3):
                    try:
                        self.pub(big if k % 2 else rows_basic())
                        break
                    except PermissionError:      # the reader had it open at the rename: try again
                        time.sleep(0.01)
        finally:
            stop.set()
            t.join()
        self.assertEqual(errors, [])
        self.assertTrue(seen <= {2, 400} and seen, seen)

    def test_two_writers_of_one_study(self):
        """Two threads publishing one study at once (a system's parallel jobs): every publish lands whole and no temp
        file is left. Until 2026-12-09 both used one temp name (the pid only), so one writer could move or truncate
        the other's half-written file."""
        sets = {n: [dict(rows_basic()[0], id=f"{tag}-{i}") for i in range(n)] for n, tag in ((300, "a"), (200, "b"))}
        errors, done = [], []

        def writer(rows):
            for _ in range(25):
                for _attempt in range(5):
                    try:
                        self.pub(rows)
                        done.append(len(rows))
                        break
                    except PermissionError:      # the other writer's rename held the target for an instant
                        time.sleep(0.01)
                    except Exception as exc:      # noqa: BLE001 - a lost or moved temp file lands here
                        errors.append(repr(exc))
                        break
        ts = [threading.Thread(target=writer, args=(r,)) for r in sets.values()]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(sorted(set(done)), [200, 300])
        self.assertEqual(len(done), 50, "every publish landed (a PermissionError is tried again)")
        doc = json.loads((self.tmp / "setups" / "engulfingCore" / "2026-12-09_s8e.json").read_text(encoding="utf-8"))
        self.assertIn(len(doc["rows"]), sets)
        self.assertEqual([r["id"] for r in doc["rows"]], [r["id"] for r in sets[len(doc["rows"])]], "one whole set")
        self.assertEqual(tree(self.tmp), ["setups/engulfingCore/2026-12-09_s8e.json"], "no temp file left")


class ClockIntegrityTest(unittest.TestCase):
    """Bare FTMO times across both 2026 DST switches (2nd Sunday of March, 1st Sunday of November) against the reference;
    a time with its own zone is absolute."""

    def test_ftmo_times_reach_the_page_as_the_reference_utc(self):
        walls = ["2026-03-06 12:00", "2026-03-09 12:00", "2026-03-30 09:30", "2026-10-30 12:00", "2026-11-02 12:00",
                 "2026-11-27 23:15", "2026-07-01 00:05"]
        rows = [{"id": f"c{i}", "dir": "long", "entry_time": w, "entry_price": 1.0, "stop": 0.99}
                for i, w in enumerate(walls)]
        rows += [{"id": "z", "dir": "long", "entry_time": "2026-11-02T10:00:00Z", "entry_price": 1.0},
                 {"id": "myt", "dir": "long", "entry_time": "2026-11-02T18:00:00+08:00", "entry_price": 1.0}]
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_su_clock_"))
        try:
            p = setups_io.publish("t", "clock", rows, clock="ftmo", symbol="EURUSD", timeframe="H1", workspace=tmp,
                                  now=NOW)
            from chartlab import server
            got = {s["id"]: s["entry_time"] for s in
                   server.parse_setups(json.loads(p.read_text(encoding="utf-8")), name="t/x")["setups"]}
            for i, w in enumerate(walls):
                self.assertEqual(got[f"c{i}"], ref_utc(w), w)
            offsets = {w: (dt.datetime.fromisoformat(w) - dt.datetime.fromtimestamp(got[f"c{i}"], dt.timezone.utc)
                           .replace(tzinfo=None)).total_seconds() / 3600 for i, w in enumerate(walls)}
            self.assertEqual(offsets["2026-03-06 12:00"], 2)     # before US DST: server = UTC+2
            self.assertEqual(offsets["2026-03-09 12:00"], 3)     # after: UTC+3 (the EU rule would still say +2)
            self.assertEqual(offsets["2026-11-02 12:00"], 2)
            self.assertEqual(got["z"], int(dt.datetime(2026, 11, 2, 10, tzinfo=dt.timezone.utc).timestamp()))
            self.assertEqual(got["myt"], got["z"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_su_inbox_"))
        self.box = setups_io.Inbox(self.tmp)
        kw = dict(clock="ftmo", symbol="EURUSD", timeframe="M15", workspace=self.tmp)
        setups_io.publish("engulfingCore", "s8e", rows_basic(), date="2026-12-07", **kw)
        setups_io.publish("engulfingCore", "s9", rows_basic()[:1], date="2026-12-09", **kw)
        setups_io.publish("msnr", "m84", rows_basic(), date="2026-12-01", **kw)
        inbox = self.tmp / "setups"
        (inbox / "legacy.json").write_text(json.dumps({"clock": "utc", "symbol": "XAUUSD", "timeframe": "H1",
                                                       "rows": []}), encoding="utf-8")
        (inbox / "msnr" / "broken.json").write_text("{not json", encoding="utf-8")
        (inbox / "msnr" / "2026-12-01_m84.review.json").write_text("{}", encoding="utf-8")
        (inbox / "msnr" / ".hidden.json").write_text("{}", encoding="utf-8")
        (inbox / "msnr" / ".2026-12-01_m84.json.123.tmp").write_text("{", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_grouping_order_and_what_is_skipped(self):
        L = self.box.listing()
        self.assertEqual(L["files"], ["engulfingCore/2026-12-09_s9", "engulfingCore/2026-12-07_s8e",
                                      "msnr/2026-12-01_m84", "msnr/broken", "legacy"])
        by = {it["name"]: it for it in L["items"]}
        it = by["engulfingCore/2026-12-07_s8e"]
        self.assertEqual((it["system"], it["study"], it["date"], it["count"], it["symbols"], it["timeframe"],
                          it["clock"]), ("engulfingCore", "s8e", "2026-12-07", 2, {"EURUSD": 1, "GBPUSD": 1}, "M15",
                                         "ftmo"))
        self.assertEqual((by["legacy"]["system"], by["legacy"]["study"], by["legacy"]["date"]), ("", "legacy", ""))
        self.assertIn("not JSON", by["msnr/broken"]["error"])
        self.assertEqual(by["msnr/2026-12-01_m84"]["meta"]["study"], "m84")

    def test_stamp_and_cache(self):
        a = self.box.listing()["stamp"]
        calls = []
        real = setups_io.Inbox._summary
        with mock.patch.object(setups_io.Inbox, "_summary", staticmethod(lambda p: calls.append(p) or real(p))):
            self.assertEqual(self.box.listing()["stamp"], a, "nothing changed")
            self.assertEqual(calls, [], "a second poll reads no file")
            time.sleep(0.02)
            setups_io.publish("engulfingCore", "s8e", rows_basic()[:1], clock="ftmo", symbol="EURUSD",
                              timeframe="M15", date="2026-12-07", workspace=self.tmp)
            b = self.box.listing()["stamp"]
            self.assertNotEqual(b, a, "a rewritten file moves the stamp")
            self.assertEqual([p.name for p in calls], ["2026-12-07_s8e.json"], "only the rewritten file is read")
        (self.tmp / "setups" / "legacy.json").unlink()
        c = self.box.listing()
        self.assertNotEqual(c["stamp"], b, "a removed file moves the stamp")
        self.assertNotIn("legacy", c["files"])

    def test_names_that_leave_the_inbox_are_refused(self):
        for bad in ("../x", "..", "a/b/c", "%2e%2e", "x.review", "", "/x", "msnr/../../x", "msnr\\..\\x", "CON",
                    "msnr/nul", "x."):
            with self.subTest(bad=bad), self.assertRaises(setups_io.PublishError):
                self.box.resolve(bad)
        self.assertEqual(self.box.resolve("msnr/2026-12-01_m84"), self.tmp / "setups" / "msnr" / "2026-12-01_m84.json")

    def test_review_revision_conflict_and_a_rerun_keeps_it(self):
        name = "engulfingCore/2026-12-07_s8e"
        self.assertEqual(self.box.review(name)["rev"], 0)
        ok, r1 = self.box.put_review(name, {"marks": {"eg-1": "good"}, "notes": {"eg-2": "late entry"}, "base": 0})
        self.assertTrue(ok)
        self.assertEqual((r1["rev"], r1["marks"], r1["notes"]), (1, {"eg-1": "good"}, {"eg-2": "late entry"}))
        ok, theirs = self.box.put_review(name, {"marks": {"eg-1": "bad"}, "notes": {}, "base": 0})
        self.assertFalse(ok, "a stale base is refused")
        self.assertEqual(theirs["marks"], {"eg-1": "good"})
        self.assertTrue((self.tmp / "setups" / "engulfingCore" / "2026-12-07_s8e.review.json").exists())
        setups_io.publish("engulfingCore", "s8e", rows_basic(), clock="ftmo", symbol="EURUSD", timeframe="M15",
                          date="2026-12-07", workspace=self.tmp)                     # the system runs the study again
        self.assertEqual(self.box.review(name)["marks"], {"eg-1": "good"}, "a re-run keeps the review")
        for body in ({"marks": {"eg-1": "great"}}, {"notes": {"eg-1": "x" * 2001}}, {"marks": {"../x": "good"}},
                     {"marks": ["eg-1"]}, {"marks": {}, "base": "x"}):
            with self.subTest(body=body), self.assertRaises(setups_io.PublishError):
                self.box.put_review(name, body)
        with self.assertRaises(FileNotFoundError):
            self.box.put_review("engulfingCore/2026-12-31_none", {"marks": {}})


class CliTest(unittest.TestCase):
    def test_publish_setups_cli(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_su_cli_"))
        try:
            rf = tmp / "rows.json"
            rf.write_text(json.dumps({"clock": "ftmo", "symbol": "EURUSD", "timeframe": "M15", "rows": rows_basic(),
                                      "meta": {"notes": "from the file", "system": "engulfingCore", "study": "old",
                                               "generated_at": "2026-01-01T00:00:00Z"}}), encoding="utf-8")
            run = [sys.executable, str(ROOT / "run.py"), "publish-setups", "--system", "msnr", "--study", "m84",
                   "--rows", str(rf), "--commit", "deadbee", "--date", "2026-12-09", "--workspace", str(tmp / "ws")]
            out = subprocess.run(run, capture_output=True, text=True, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            doc = json.loads((tmp / "ws" / "setups" / "msnr" / "2026-12-09_m84.json").read_text(encoding="utf-8"))
            self.assertEqual((doc["meta"]["commit"], doc["meta"]["notes"], doc["clock"]), ("deadbee", "from the file",
                                                                                            "ftmo"))
            self.assertEqual((doc["meta"]["system"], doc["meta"]["study"]), ("msnr", "m84"), "the flags name the run")
            self.assertNotEqual(doc["meta"]["generated_at"], "2026-01-01T00:00:00Z")
            bad = rows_basic() + [{"id": "x-9", "dir": "short", "entry_time": "2026-11-22 10:00", "entry_price": 1.08,
                                   "target": 1.09}]
            rf.write_text(json.dumps(bad), encoding="utf-8")
            out = subprocess.run(run[:-6] + ["--clock", "utc", "--symbol", "EURUSD", "--timeframe", "M15",
                                             "--date", "2026-12-10", "--workspace", str(tmp / "ws")],
                                 capture_output=True, text=True, timeout=120)
            self.assertNotEqual(out.returncode, 0)
            self.assertIn("row 2 (id 'x-9'): a short target must be on the winning side", out.stderr)
            self.assertFalse((tmp / "ws" / "setups" / "msnr" / "2026-12-10_m84.json").exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ================================================================================================ the server
@unittest.skipUnless(HAVE_DATA, "needs priceData's clean data")
class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from chartlab import feeds, server
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_su_srv_"))
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False,
                                     feed=feeds.PriceDataFeed(REAL_PRICEDATA))
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        setups_io.publish("engulfingCore", "s8e", rows_basic(), clock="ftmo", symbol="EURUSD", timeframe="M15",
                          date="2026-12-07", workspace=cls.tmp / "ws", meta={"commit": "abc1234"})

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, path, method="GET", body=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_listing_file_review_and_refusals(self):
        st, L = self.call("/api/setups")
        self.assertEqual((st, L["files"]), (200, ["engulfingCore/2026-12-07_s8e"]))
        st, f = self.call("/api/setups/engulfingCore/2026-12-07_s8e")
        self.assertEqual(st, 200)
        self.assertEqual((f["system"], f["study"], f["date"], f["meta"]["commit"], f["count"], f["review"]["rev"]),
                         ("engulfingCore", "s8e", "2026-12-07", "abc1234", 2, 0))
        self.assertEqual(f["setups"][0]["entry_time"], ref_utc("2026-11-20 10:15"))
        for bad in ("/api/setups/..%2Fsecret", "/api/setups/engulfingCore/x/y", "/api/setups/x.review",
                    "/api/setups/%2e%2e", "/api/setup-review?name=..%2Fx"):
            with self.subTest(bad=bad):
                self.assertEqual(self.call(bad)[0], 400)
        self.assertEqual(self.call("/api/setups/engulfingCore/2026-12-31_none")[0], 404)
        name = "/api/setup-review?name=engulfingCore/2026-12-07_s8e"
        st, r = self.call(name, "PUT", {"marks": {"eg-1": "good"}, "notes": {}, "base": 0})
        self.assertEqual((st, r["rev"]), (200, 1))
        st, r = self.call(name, "PUT", {"marks": {"eg-1": "bad"}, "notes": {}, "base": 0})
        self.assertEqual((st, r["conflict"], r["marks"]), (409, True, {"eg-1": "good"}))
        self.assertEqual(self.call(name, "PUT", {"marks": {"eg-1": "great"}, "base": 1})[0], 400)
        self.assertEqual(self.call("/api/setup-review?name=engulfingCore/2026-12-31_none", "PUT", {"marks": {}})[0], 404)
        self.assertEqual(self.call("/api/setups/engulfingCore/2026-12-07_s8e")[1]["review"]["marks"], {"eg-1": "good"})


# ================================================================================================ the page
def real_rows(feed, symbol, tf, n, seed, span=400):
    """``n`` setups on real bars among the last ``span`` (in UTC epoch seconds): entry at a bar's close, stop / target
    20 / 40 pips away, an exit 4 bars later with its net in R (an invented result, only for the filters)."""
    fr = feed.frame(symbol, tf)
    rng = np.random.default_rng(seed)
    pip = 0.01 if symbol.endswith("JPY") else 0.0001
    out = []
    for i, k in enumerate(sorted(rng.choice(np.arange(len(fr.t) - span, len(fr.t) - 10), n, replace=False))):
        side = "long" if rng.random() < 0.5 else "short"
        e = float(fr.c[k])
        sgn = 1 if side == "long" else -1
        net = [2.0, -1.0, 0.0][i % 3]
        out.append({"id": f"{symbol.lower()}-{i:02d}", "dir": side, "symbol": symbol, "entry_time": int(fr.t[k]) + 60,
                    "entry_price": round(e, 5), "stop": round(e - sgn * 20 * pip, 5),
                    "target": round(e + sgn * 40 * pip, 5), "exit_time": int(fr.t[k + 4]),
                    "exit_price": round(e + sgn * net * 20 * pip, 5), "net": net, "net_unit": "R",
                    "label": f"{side} {i}"})
    return out


@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and Microsoft Edge")
class SetupsPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from chartlab import feeds, server
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_su_page_"))
        cls.ws = cls.tmp / "ws"
        cls.feed = feeds.PriceDataFeed(REAL_PRICEDATA)
        cls.srv = server.make_server(0, workspace=cls.ws, alert_engine=False, feed=cls.feed)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.rows = real_rows(cls.feed, "EURUSD", "M15", 8, 1) + real_rows(cls.feed, "GBPUSD", "M15", 6, 2)
        cls.pub("engulfingCore", "s8e", cls.rows)
        cls.pub("msnr", "m84", real_rows(cls.feed, "EURUSD", "H1", 3, 3), tf="H1")
        cls.b = Browser(width=1500, height=900, timeout=90).__enter__()

    @classmethod
    def pub(cls, system, study, rows, tf="M15"):
        return setups_io.publish(system, study, rows, clock="utc", symbol="EURUSD", timeframe=tf,
                                 date="2026-12-08", workspace=cls.ws, meta={"data_end": "2026-12-08 15:00"})

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    NAME = "engulfingCore/2026-12-08_s8e"

    def js(self, expr, timeout=None):
        return self.b.eval(expr, timeout=timeout)

    def open_page(self, query=""):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win=su{self._testMethodName[-4:]}&symbol=EURUSD&tf=H1" + query)
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.setupsUi()", timeout=90)
        self.b.eval("WS.idle()", timeout=60)
        self.js("document.querySelector('#side .tab[data-side=setups]').click()")
        self.b.wait("WS.setupsUi().items.length >= 2", timeout=20)

    def set(self, el_id, value):
        self.js(f"(function(){{var e=document.getElementById({json.dumps(el_id)}); e.value={json.dumps(value)};"
                f"e.dispatchEvent(new Event('change', {{bubbles:true}}));}})()")

    def click(self, sel):
        r = self.js(f"(function(){{var r=document.querySelector({json.dumps(sel)}).getBoundingClientRect();"
                    f"return {{x:r.left+r.width/2,y:r.top+r.height/2}};}})()")
        self.b.mouse("mousePressed", r["x"], r["y"], button="left", clickCount=1)
        self.b.mouse("mouseReleased", r["x"], r["y"], button="left", clickCount=1)
        self.b.pump(0.2)

    def ui(self):
        return self.js("WS.setupsUi()")

    def wait_saved(self):
        self.b.wait("!WS.setupsUi().saving && WS.setupsUi().ops === 0", timeout=20)

    def review_on_disk(self):
        p = self.ws / "setups" / "engulfingCore" / "2026-12-08_s8e.review.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def py_view(self, sym="", side="", res="", day_from="", day_to=""):
        def myt_day(t):
            return (dt.datetime.fromtimestamp(t, dt.timezone.utc) + dt.timedelta(hours=8)).date().isoformat()

        def result(r):
            return "win" if r["net"] > 0 else "loss" if r["net"] < 0 else "flat"
        return [r["id"] for r in self.rows if (not sym or r["symbol"] == sym) and (not side or r["dir"] == side)
                and (not res or result(r) == res) and (not day_from or myt_day(r["entry_time"]) >= day_from)
                and (not day_to or myt_day(r["entry_time"]) <= day_to)]

    def shown_ids(self):
        return self.js("(function(){var s=WS.setups(); return s.view.map(function(k){return s.list[k].id;});})()")

    def test_s1_grouped_live_filters_and_keys(self):
        self.open_page()
        opts = self.js("Array.prototype.map.call(document.querySelectorAll('#setSys option'), function(o){return o.textContent;})")
        self.assertEqual(opts, ["every system (2)", "engulfingCore (1)", "msnr (1)"])
        # published while the page is open: it appears without a reload
        p = self.pub("engulfingCore", "s9", self.rows[:3])
        try:
            self.b.wait("WS.setupsUi().items.length === 3", timeout=10)
        finally:
            p.unlink()
        self.b.wait("WS.setupsUi().items.length === 2", timeout=10)
        self.set("setSys", "engulfingCore")
        self.click(f"#setStudies .sust[data-n='{self.NAME}']")
        self.b.wait(f"WS.setups().name === '{self.NAME}' && WS.setups().list.length === {len(self.rows)}", timeout=20)
        self.assertEqual(self.shown_ids(), self.py_view())
        chips = self.js("Array.prototype.map.call(document.querySelectorAll('#setSyms .chip'), function(a){return a.textContent;})")
        self.assertEqual(chips, [f"all {len(self.rows)}", "EURUSD 8", "GBPUSD 6"])
        self.click("#setSyms .chip[data-s='GBPUSD']")
        self.assertEqual(self.shown_ids(), self.py_view(sym="GBPUSD"))
        self.set("setSide", "long")
        self.assertEqual(self.shown_ids(), self.py_view(sym="GBPUSD", side="long"))
        self.set("setSide", "")
        self.set("setRes", "win")
        self.assertEqual(self.shown_ids(), self.py_view(sym="GBPUSD", res="win"))
        self.set("setRes", "")
        self.click("#setSyms .chip[data-s='']")
        days = sorted({(dt.datetime.fromtimestamp(r["entry_time"], dt.timezone.utc) + dt.timedelta(hours=8)).date()
                       .isoformat() for r in self.rows})
        mid = days[len(days) // 2]
        self.set("setFrom", mid)
        self.assertEqual(self.shown_ids(), self.py_view(day_from=mid))
        self.set("setTo", mid)
        self.assertEqual(self.shown_ids(), self.py_view(day_from=mid, day_to=mid))
        self.set("setFrom", "")
        self.set("setTo", "")
        self.assertEqual(self.js(f"document.getElementById('setCount').textContent"),
                         f"{len(self.rows)} shown of {len(self.rows)}")
        # ↓ ↓ ↑ with the list focused, then ]: the chart follows each one
        self.click("#setList .su")
        view = self.shown_ids()
        for key, want in (("ArrowDown", 1), ("ArrowDown", 2), ("ArrowUp", 1), ("]", 2)):
            if key == "]":
                self.b.key("]", "BracketRight", text="]")
            else:
                self.b.key(key, key)
            self.b.wait(f"WS.setups().cur === {want}", timeout=10)
            self.b.eval("WS.idle()", timeout=60)
            s = self.rows[[r["id"] for r in self.rows].index(view[want])]
            c = self.js("WS.debug().cells[0]")
            self.assertEqual((c["symbol"], c["tf"]), (s["symbol"], "M15"), key)
            self.assertTrue(c["visible"]["from"] <= s["entry_time"] <= c["visible"]["to"], (key, c["visible"], s))
        self.assertEqual(self.b.errors, [], "page errors")

    def test_s2_marks_notes_survive_reload_rerun_and_another_window(self):
        self.open_page(f"&setups={self.NAME}&setup={self.rows[0]['id']}")
        self.b.wait(f"WS.setups().name === '{self.NAME}' && WS.setups().cur === 0", timeout=20)
        a, b = self.rows[0]["id"], self.rows[1]["id"]
        self.click(f"#setList .su[data-k='0'] .mk a[data-m='good']")
        self.click(f"#setList .su[data-k='1'] .mk a[data-m='bad']")
        self.click("#setList .su[data-k='0'] .t")
        self.js("(function(){var t=document.getElementById('setNoteText'); t.focus(); t.value='entry one bar late';"
                "t.dispatchEvent(new Event('input', {bubbles:true}));})()")
        self.b.pump(0.9)
        self.wait_saved()
        rv = self.review_on_disk()
        self.assertEqual((rv["marks"], rv["notes"]), ({a: "good", b: "bad"}, {a: "entry one bar late"}))
        self.set("setMark", "good")
        self.assertEqual(self.shown_ids(), [a])
        self.set("setMark", "")
        # a reload shows them again
        self.open_page(f"&setups={self.NAME}&setup={b}")
        self.b.wait(f"WS.setups().cur === 1", timeout=20)
        self.assertEqual(self.ui()["review"]["marks"], {a: "good", b: "bad"})
        self.assertEqual(self.js("document.getElementById('setNoteText').value"), "")          # b has no note
        self.assertIn("on", self.js(f"document.querySelector(\"#setList .su[data-k='0'] .mk a[data-m='good']\").className"))
        # the system re-runs the study (a label changed): the file reloads in place, the current setup and marks kept
        rows2 = [dict(r, label=r["label"] + " v2") for r in self.rows]
        mtime0 = self.ui()["mtime"]
        time.sleep(0.05)
        self.pub("engulfingCore", "s8e", rows2)
        self.b.wait(f"WS.setupsUi().mtime !== {json.dumps(mtime0)} && WS.setups().list[0].label.slice(-2) === 'v2'",
                    timeout=15)
        self.assertEqual(self.js("WS.setups().cur"), 1)
        self.assertEqual(self.ui()["review"]["marks"], {a: "good", b: "bad"})
        self.assertEqual(self.js("WS.cells()[0].setup.label"), rows2[1]["label"], "the chart redrawn from the new file")
        # another window marks a setup meanwhile; this page's next mark gets 409, merges, and both are kept
        rev = self.review_on_disk()["rev"]
        c = self.rows[2]["id"]
        ok, _ = self.srv_inbox().put_review(self.NAME, {"marks": {a: "good", b: "bad", c: "maybe"},
                                                       "notes": {a: "entry one bar late"}, "base": rev})
        self.assertTrue(ok)
        d = self.rows[3]["id"]
        self.click(f"#setList .su[data-k='3'] .mk a[data-m='good']")
        self.wait_saved()
        self.b.wait(f"WS.setupsUi().review.rev >= {rev + 2}", timeout=20)
        rv = self.review_on_disk()
        self.assertEqual(rv["marks"], {a: "good", b: "bad", c: "maybe", d: "good"})
        self.assertEqual(rv["notes"], {a: "entry one bar late"})
        expected = [e for e in self.b.errors if "status of 409" in e and "/api/setup-review" in e]
        self.assertEqual(len(expected), 1, "exactly the one stale write this test caused")
        self.assertEqual([e for e in self.b.errors if e not in expected], [], "page errors")

    def srv_inbox(self):
        return setups_io.Inbox(self.ws)

    def test_s5_a_damaged_rewrite_is_read_once_a_passing_failure_again(self):
        rows = real_rows(self.feed, "EURUSD", "M15", 5, 7)
        p = self.pub("engulfingCore", "dmg", rows)
        name = "engulfingCore/2026-12-08_dmg"
        try:
            self.open_page(f"&setups={name}")
            self.b.wait(f"WS.setups().name === '{name}' && WS.setups().list.length === 5", timeout=30)
            self.js("""(function(){ window.__gets = 0; var f = window.fetch;
              window.fetch = function (u, o) {
                if (String(u).indexOf('/api/setups/engulfingCore/2026-12-08_dmg') >= 0) window.__gets++;
                return f.apply(this, arguments);
              }; })()""")
            time.sleep(0.05)
            p.write_text("{damaged", encoding="utf-8")            # a system writing by hand, killed mid-write
            self.b.wait("window.__gets >= 1", timeout=10)
            # past the 15 s slow retry (which before this fix re-read a damaged file, with a message, every 15 s)
            self.b.pump(19.0)
            self.assertEqual(self.js("window.__gets"), 1, "a damaged version (400) is read once, not again")
            self.assertIn("not JSON", self.js("document.getElementById('setInfo').textContent"))
            self.assertEqual(self.js("WS.setups().list.length"), 5, "the last good version stays on the page")
            # a failure that may pass (planted: one 503) on the next proper version is tried once more, slowly
            self.js("""(function(){ window.__fail = 1; var f = window.fetch;
              window.fetch = function (u, o) {
                if (String(u).indexOf('/api/setups/engulfingCore/2026-12-08_dmg') >= 0 && window.__fail > 0) {
                  window.__fail--; window.__gets++;
                  return Promise.resolve(new Response(JSON.stringify({error: 'planted: server busy'}),
                    {status: 503, headers: {'Content-Type': 'application/json'}}));
                }
                return f.apply(this, arguments);
              }; })()""")
            self.pub("engulfingCore", "dmg", rows[:3])              # the system publishes properly again
            self.b.wait("window.__gets >= 2", timeout=10)
            self.b.pump(0.3)
            self.assertIn("planted: server busy", self.js("document.getElementById('setInfo').textContent"))
            self.assertEqual(self.js("WS.setups().list.length"), 5)
            self.b.wait("WS.setups().list.length === 3", timeout=30)  # 15 s later, then the next poll
            self.assertEqual(self.js("window.__gets"), 3, "the 503 once, then one good read")
            self.assertEqual([e for e in self.b.errors if "status of 400" not in e], [], "page errors")
        finally:
            p.unlink(missing_ok=True)

    def test_s3_a_long_list_draws_in_pages_and_an_idle_page_reads_nothing(self):
        big = real_rows(self.feed, "EURUSD", "M15", 600, 4, span=3000)
        p = self.pub("engulfingCore", "big", big)
        name = "engulfingCore/2026-12-08_big"
        try:
            self.open_page(f"&setups={name}")
            self.b.wait(f"WS.setups().name === '{name}' && WS.setups().list.length === 600", timeout=30)
            u = self.ui()
            self.assertEqual((u["shown"], u["rows"]), (200, 200), "the first page only")
            self.assertIn("400 more", self.js("document.getElementById('setMore').textContent"))
            self.js("document.getElementById('setMore').scrollIntoView()")          # scrolled to: the next page
            self.b.wait("WS.setupsUi().rows === 400", timeout=10)
            self.js("document.getElementById('setMore').click()")                   # or clicked
            self.b.wait("WS.setupsUi().rows === 600 && !document.getElementById('setMore')", timeout=10)
            # a filter starts again at the top; the URL's setup far down the list is drawn and current
            self.set("setSide", "short")
            shorts = [k for k, r in enumerate(big) if r["dir"] == "short"]
            self.assertEqual(self.ui()["rows"], min(200, len(shorts)))
            far = big[shorts[-30]]["id"]
            self.open_page(f"&setups={name}&setup={far}")
            self.b.wait(f"WS.setups().cur === {shorts[-30]}", timeout=30)
            self.assertTrue(self.js(f"!!document.querySelector(\"#setList .su.cur[data-k='{shorts[-30]}']\")"))
            self.b.key("]", "BracketRight", text="]")
            self.b.wait(f"WS.setups().cur === {shorts[-30] + 1}", timeout=10)
            self.assertTrue(self.js(f"!!document.querySelector(\"#setList .su.cur[data-k='{shorts[-30] + 1}']\")"))
            # idle: the listing is polled (3 s while the tab is open) and the open file is not read again
            u0 = self.ui()
            self.b.pump(7.0)
            u1 = self.ui()
            self.assertGreaterEqual(u1["polls"] - u0["polls"], 2)
            self.assertEqual(u1["loads"], u0["loads"], "an unchanged file is not read again")
            # the file is removed from the inbox: said, the list kept
            p.unlink()
            self.b.wait("WS.setupsUi().gone === true", timeout=10)
            self.assertIn("no longer in the inbox", self.js("document.getElementById('setInfo').textContent"))
            self.assertEqual(self.b.errors, [], "page errors")
        finally:
            p.unlink(missing_ok=True)

    def test_s4_a_failed_save_is_retried_later_not_hammered(self):
        k = 4
        sid = self.rows[k]["id"]
        self.open_page(f"&setups={self.NAME}&setup={sid}")
        self.b.wait(f"WS.setups().cur === {k}", timeout=20)
        self.js("""(function(){ window.__puts = 0; window.__fail = true; var f = window.fetch;
          window.fetch = function (u, o) {
            if (String(u).indexOf('/api/setup-review') >= 0 && o && o.method === 'PUT') {
              window.__puts++;
              if (window.__fail) return Promise.reject(new TypeError('network down (test)'));
            }
            return f.apply(this, arguments);
          }; })()""")
        self.click(f"#setList .su[data-k='{k}'] .mk a[data-m='maybe']")
        self.b.wait("WS.setupsUi().failing === true", timeout=10)
        self.b.pump(2.0)
        self.assertEqual(self.js("window.__puts"), 1, "one try, then a wait: no loop while the server is down")
        self.assertNotEqual(self.review_on_disk().get("marks", {}).get(sid), "maybe")
        self.assertIn("not saved yet", self.js("document.getElementById('stMsg').textContent"))
        self.js("window.__fail = false")
        self.wait_saved()
        self.assertEqual(self.review_on_disk()["marks"][sid], "maybe")
        self.assertEqual(self.js("window.__puts"), 2)
        self.assertFalse(self.ui()["failing"])
        self.assertEqual(self.b.errors, [], "page errors")


if __name__ == "__main__":
    unittest.main()
