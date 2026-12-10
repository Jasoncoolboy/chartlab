"""Round 5, Phase 5 (owner 2026-12-07, docs/ROUND5_PLAN.md §4.1): adding a symbol to priceData, ChartLab's side.

ChartLab only ASKS priceData (its own ``additions.request_add`` + its runner) and READS the progress; priceData's job
does the work (priceData ``scripts/add_symbol.py``, tested in priceData). Here, on a scratch priceData root (the real
package copied, the requests and the lock in the scratch folder; a runner is recorded, never started):

* ``adding.Additions``: a request is queued through priceData's function and starts its runner; a class without audit
  rules and a held symbol are refused with priceData's reason; a cancel; the busy text while a request waits, while
  priceData's add job holds the maintenance lock (with its step), and while another job (the refresh) does; an older
  priceData (no ``additions`` module) is "unavailable", never an error;
* the popup (``terminal.TerminalWatch``): during a job a close brings a note, never "open it?", and an open question
  is withdrawn; the question comes once priceData is done (planted control: without ``busy`` it asks at once);
* the API: ``/api/pricedata/additions``, ``/add``, ``/cancel``; ``/api/terminal/open`` is refused (409) while priceData
  needs the terminal closed and the opener is never called; the catalogue rows carry their request;
* a symbol whose costs are pending (registered by the job, not in ``COST_MODELS``): listed by ``/api/symbols`` without
  a restart (the manifest changed), its geometry from the probed spec, ``/api/costs`` says "no FTMO cost model yet"
  and quotes no cost;
* ``pricedata.SYMBOLS`` = priceData's registry (it follows the file);
* the PAGE (headless Edge): the card's "Add to priceData", the ⬇ row with its step, a refusal's reason, cancel, the
  banner while priceData is busy (no "Open FTMO terminal" button), a FTMO-named row renamed once priceData holds it.
"""
from __future__ import annotations

import json
import os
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
from test_live_feed import HAVE_BROWSER, HAVE_DATA, REAL, FakeSync, make_root, pd  # noqa: E402

if pd is not None:
    from chartlab import adding, feeds, pricedata, server, terminal  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402

HAVE_ADD = HAVE_DATA and (REAL / "price_data" / "additions.py").exists() and (REAL / "price_data" / "registry.py").exists()

CATALOG = {"written": "2026-12-08T10:00:00", "terminal": {"login": 1, "server": "FTMO-Demo", "build": 1}, "count": 5,
           "symbols": [
               {"name": "EURUSD", "description": "Euro vs US Dollar", "folder": "Forex", "group": "Forex", "digits": 5,
                "currency_base": "EUR", "currency_profit": "USD", "pricedata": "EURUSD"},
               {"name": "EURSEK", "description": "Euro vs Swedish Krona", "folder": "Exotics", "group": "Forex",
                "digits": 5, "currency_base": "EUR", "currency_profit": "SEK", "pricedata": None},
               {"name": "US100.cash", "description": "US Tech 100 Index", "folder": "Cash CFD", "group": "Indices",
                "digits": 2, "currency_base": "USD", "currency_profit": "USD", "pricedata": None},
               {"name": "ETHUSD", "description": "Ethereum vs US Dollar", "folder": "Crypto I CFD", "group": "Crypto",
                "digits": 2, "currency_base": "ETH", "currency_profit": "USD", "pricedata": None},
               {"name": "XNGUSD", "description": "Natural gas", "folder": "Commodities", "group": "Commodities",
                "digits": 3, "currency_base": "XNG", "currency_profit": "USD", "pricedata": None}]}


class Runner:
    """Records priceData's runner start (``ensure_runner``'s spawn): a test never starts the real job."""

    def __init__(self):
        self.calls = []

    def __call__(self, cmd, cwd, log):
        self.calls.append([str(c) for c in cmd])
        return 4242


# The symbols these tests add by hand (as priceData's job would). A scratch root never holds them, whatever the real
# registry holds by now: the owner's first real addition (US100, 2026-12-09) made "priceData lacks US100" false.
ADDED_HERE = ("US100", "EURSEK")


def scratch_root(tmp: Path):
    """A priceData root: the real package (its registry minus ADDED_HERE), the last days of real EURUSD, FTMO's
    catalogue."""
    make_root(tmp, days=12, cut_hours=30)
    reg = tmp / "price_data" / "symbols.json"
    doc = json.loads(reg.read_text(encoding="utf-8"))
    doc["symbols"] = [e for e in doc["symbols"] if e.get("symbol") not in ADDED_HERE]
    reg.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    man = tmp / "data" / "clean" / "manifest.json"
    m = json.loads(man.read_text(encoding="utf-8"))
    for v in m.values():                                   # every per-symbol map of the manifest
        if isinstance(v, dict):
            for sym in ADDED_HERE:
                v.pop(sym, None)
    man.write_text(json.dumps(m), encoding="utf-8")
    (tmp / "data" / "live").mkdir(parents=True, exist_ok=True)
    (tmp / "data" / "live" / "catalog.json").write_text(json.dumps(CATALOG), encoding="utf-8")
    return tmp


def eursek_entry():
    """A registry entry as priceData's add job writes it (costs PENDING: not in COST_MODELS)."""
    return {"symbol": "EURSEK", "broker": "EURSEK", "class": "fx", "added": "2026-12-08 by scripts/add_symbol.py",
            "added_by": "add_symbol", "costs": {"state": "pending", "prepared": "data/additions/runs/x/costs_prepared.md"},
            "spec": {"broker": "EURSEK", "digits": 5, "point": 1e-05, "pip": 0.0001, "contract": 100000.0,
                     "desc": "Euro vs Swedish Krona", "folder": "Exotics"}}


# ------------------------------------------------------------------------------------------------- Additions
@unittest.skipUnless(HAVE_ADD, "needs priceData with its symbol registry and additions (2026-12-08)")
class AdditionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = scratch_root(Path(tempfile.mkdtemp(prefix="chartlab_add_")))
        self.runner = Runner()
        self.adds = adding.Additions(self.tmp, spawn=self.runner, ttl=0)
        self.mod = pricedata.additions_module(self.tmp)
        self.jobs = pricedata.jobs_module(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_request_runner_busy_cancel(self):
        self.assertTrue(self.adds.available)
        s = self.adds.summary()
        self.assertEqual((s["requests"], s["job"], s["active"]), ([], None, []))
        self.assertIsNone(self.adds.busy_text())                       # nothing asked: the terminal may be opened
        out = self.adds.request("eursek", CATALOG)
        req = out["request"]
        self.assertEqual((req["symbol"], req["broker"], req["class"], req["state"]), ("EURSEK", "EURSEK", "fx", "queued"))
        self.assertEqual(len(self.runner.calls), 1)                    # priceData's runner, recorded
        self.assertTrue(self.runner.calls[0][-2].endswith("add_symbol.py") and self.runner.calls[0][-1] == "--queue")
        self.assertTrue((self.tmp / "data" / "additions" / "EURSEK.json").is_file())      # priceData's own file
        self.assertEqual(self.adds.states()["EURSEK"]["state"], "queued")
        busy = self.adds.busy_text()
        self.assertIn("priceData will add EURSEK as soon as the FTMO terminal is closed", busy)
        self.assertIn("keep it closed until it finishes", busy)
        again = self.adds.request("EURSEK", CATALOG)["request"]          # an active request is returned as it is
        self.assertEqual(again["requested_at"], req["requested_at"])
        self.adds.cancel("EURSEK")
        self.assertEqual(self.adds.states()["EURSEK"]["state"], "cancelled")
        self.assertIsNone(self.adds.busy_text())

    def test_refusals_carry_pricedatas_reason(self):
        with self.assertRaisesRegex(ValueError, "ETHUSD cannot be added by priceData's job"):
            self.adds.request("ETHUSD", CATALOG)
        with self.assertRaisesRegex(ValueError, "no audit rules for FTMO's 'Commodities' symbols"):
            self.adds.request("XNGUSD", CATALOG)
        with self.assertRaisesRegex(ValueError, "priceData already holds EURUSD"):
            self.adds.request("EURUSD", CATALOG)
        with self.assertRaisesRegex(ValueError, "FTMO does not offer"):
            self.adds.request("NOPE1", CATALOG)
        with self.assertRaisesRegex(ValueError, "no request for EURSEK"):
            self.adds.cancel("EURSEK")
        self.assertEqual(self.runner.calls, [])                          # nothing queued, nothing started
        self.assertFalse((self.tmp / "data" / "additions" / "ETHUSD.json").exists())

    def test_busy_while_a_job_holds_the_lock(self):
        self.adds.request("US100.cash", CATALOG)
        with self.jobs.job_lock(self.tmp, "add_symbol", "adding US100 (FTMO's US100.cash)", wait_s=0):
            self.jobs.set_step(self.tmp, self.mod.LABEL["dumping"])
            busy = self.adds.busy_text()
            self.assertEqual(busy, "priceData is adding US100 (FTMO's US100.cash) (downloading from 2019): keep the "
                                   "FTMO terminal closed until it finishes.")
            self.assertNotIn("token", json.dumps(self.adds.summary()["job"]))      # the lock's token is never shown
        self.adds.cancel("US100")
        self.assertIsNone(self.adds.busy_text())
        with self.jobs.job_lock(self.tmp, "update_data", "refreshing the data (update_data.py)", wait_s=0):
            self.assertEqual(self.adds.busy_text(), "priceData is busy: refreshing the data (update_data.py). Keep the "
                                                    "FTMO terminal closed until it finishes.")
        self.assertIsNone(self.adds.busy_text())                         # the lock is gone with its holder

    def test_an_older_pricedata_is_unavailable_not_an_error(self):
        old = self.tmp / "old"                       # a priceData without the add machinery (before 2026-12-08)
        shutil.copytree(self.tmp / "price_data", old / "price_data", ignore=shutil.ignore_patterns("__pycache__"))
        for f in ("additions.py", "jobs.py"):
            (old / "price_data" / f).unlink()
        a = adding.Additions(old, ttl=0)
        self.assertFalse(a.available)
        self.assertEqual((a.summary()["available"], a.busy_text()), (False, None))
        with self.assertRaises(adding.Unavailable):
            a.request("EURSEK", CATALOG)


# ------------------------------------------------------------------------------------------------- the popup
@unittest.skipUnless(pd is not None, "needs pandas")
class BusyPopupTest(unittest.TestCase):
    def make(self, busy=None, answer=True):
        sync = SimpleNamespace(status={"terminal_open": None})
        calls = {"ask": [], "dismiss": 0, "tell": [], "untell": 0, "open": 0}
        w = None

        def ask():
            calls["ask"].append(w.ask_text)
            return answer

        def dismiss():
            calls["dismiss"] += 1
            return True

        def tell(text):
            calls["tell"].append(text)
            gate.wait(5)                                   # the OK box stays up until untell

        def untell():
            calls["untell"] += 1
            gate.set()
            return True

        def opener():
            calls["open"] += 1
            return {"started": True}

        gate = threading.Event()
        w = terminal.TerminalWatch(sync, ask=ask, dismiss=dismiss, opener=opener, busy=busy, tell=tell, untell=untell)
        return sync, w, calls

    @staticmethod
    def settle(w):
        for t in (w._asker, w._teller):
            if t is not None:
                t.join(5)

    def test_a_close_during_a_job_brings_a_note_then_the_question_after(self):
        state = {"busy": "priceData is adding EURSEK (downloading from 2019): keep the FTMO terminal closed until it finishes."}
        sync, w, calls = self.make(busy=lambda: state["busy"])
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        for _ in range(5):
            w.poll()
        time.sleep(0.1)
        self.assertEqual((calls["ask"], calls["tell"]), ([], [state["busy"]]))      # a note, never "open it?", once
        self.assertTrue(w.telling)
        state["busy"] = None                                                         # priceData is done
        w.poll()                                                                     # the note goes ...
        self.settle(w)
        self.assertEqual(calls["untell"], 1)
        w.poll()                                                                     # ... the question comes
        self.settle(w)
        self.assertEqual(calls["ask"], [terminal.AFTER_JOB_TEXT])
        self.assertEqual(calls["open"], 1)
        for _ in range(3):
            w.poll()
        self.assertEqual(len(calls["ask"]), 1)                                       # once

    def test_a_question_open_when_a_job_starts_is_withdrawn(self):
        state = {"busy": None}
        sync, w, calls = self.make(busy=lambda: state["busy"])
        w.asking = True                                                              # "open it?" on screen
        sync.status["terminal_open"] = False
        state["busy"] = "priceData is busy: refreshing. Keep the FTMO terminal closed until it finishes."
        w.poll()
        self.assertEqual(calls["dismiss"], 1)

    def test_back_open_clears_the_question_after_the_job(self):
        state = {"busy": "busy"}
        sync, w, calls = self.make(busy=lambda: state["busy"])
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        sync.status["terminal_open"] = True                       # opened anyway (the job waits for it to close)
        w.poll()
        state["busy"] = None
        w.poll()
        self.settle(w)
        self.assertEqual(calls["ask"], [])
        self.assertFalse(w.held)

    def test_control_without_busy_it_asks_at_once(self):
        sync, w, calls = self.make(busy=None)
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        self.settle(w)
        self.assertEqual((calls["ask"], calls["tell"]), ([terminal.TEXT], []))

    def test_a_busy_check_that_fails_behaves_as_before(self):
        def broken():
            raise OSError("priceData unreadable")
        sync, w, calls = self.make(busy=broken)
        sync.status["terminal_open"] = True
        w.poll()
        sync.status["terminal_open"] = False
        w.poll()
        self.settle(w)
        self.assertEqual(calls["ask"], [terminal.TEXT])


# ------------------------------------------------------------------------------------------------- the API
@unittest.skipUnless(HAVE_ADD, "needs priceData with its symbol registry and additions (2026-12-08)")
class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = scratch_root(Path(tempfile.mkdtemp(prefix="chartlab_addapi_")))
        cls.sync = FakeSync()
        cls.sync.status["terminal_open"] = False
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False, live=cls.sync,
                                     keep_live_set=False)
        cls.runner, cls.opened = Runner(), []
        cls.srv.hooks["additions"] = adding.Additions(cls.tmp, spawn=cls.runner, ttl=0)
        cls.srv.hooks["open_terminal"] = lambda: cls.opened.append(1) or {"started": True, "why": "fake start"}
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, path, body=None, method="GET", ctype="application/json"):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"null")

    def test_add_busy_refuses_the_opener_then_cancel(self):
        st, j = self.call("/api/pricedata/additions")
        self.assertEqual((st, j["available"], j["requests"], j["busy"]), (200, True, [], None))
        self.assertEqual(self.call("/api/info")[1]["additions"], True)
        self.assertEqual(self.call("/api/pricedata/add", {"symbol": "EURSEK"}, "POST", "text/plain")[0], 415)
        self.assertEqual(self.call("/api/pricedata/add", {}, "POST")[0], 400)
        st, j = self.call("/api/pricedata/add", {"symbol": "ETHUSD"}, "POST")
        self.assertEqual(st, 400)
        self.assertIn("cannot be added by priceData's job", j["error"])
        st, j = self.call("/api/pricedata/add", {"symbol": "EURSEK"}, "POST")
        self.assertEqual((st, j["request"]["state"]), (200, "queued"))
        self.assertIn("priceData will add EURSEK", j["busy"])
        self.assertEqual(len(self.runner.calls), 1)
        row = {r["symbol"]: r for r in self.call("/api/catalog")[1]["symbols"]}["EURSEK"]
        self.assertEqual((row["held"], row["adding"]["state"]), (False, "queued"))
        st, j = self.call("/api/terminal/open", {}, "POST")            # priceData needs it closed: refused
        self.assertEqual((st, j["busy"], j["started"]), (409, True, False))
        self.assertIn("priceData will add EURSEK", j["error"])
        self.assertEqual(self.opened, [])                               # the opener was never called
        st, j = self.call("/api/pricedata/cancel", {"symbol": "EURSEK"}, "POST")
        self.assertEqual((st, j["request"]["state"], j["busy"]), (200, "cancelled", None))
        st, j = self.call("/api/terminal/open", {}, "POST")            # control: free again, the opener runs
        self.assertEqual((st, j["why"], self.opened), (200, "fake start", [1]))
        st, j = self.call("/api/pricedata/cancel", {"symbol": "EURSEK"}, "POST")
        self.assertEqual(st, 400)
        self.assertIn("only a queued or waiting request can be cancelled", j["error"])


# ------------------------------------------------------------------------------------------------- costs pending
@unittest.skipUnless(HAVE_ADD, "needs priceData with its symbol registry and additions (2026-12-08)")
class CostsPendingTest(unittest.TestCase):
    """EURSEK as priceData's add job leaves it: registered (costs pending), its files built, the manifest rewritten."""

    def setUp(self):
        self.tmp = scratch_root(Path(tempfile.mkdtemp(prefix="chartlab_cp_")))
        self.feed = feeds.PriceDataFeed(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_eursek(self):
        """The job's end state, by hand: EURUSD's scratch bars as EURSEK, the registry entry, the manifest entry."""
        src, dst = self.tmp / "data" / "clean" / "EURUSD", self.tmp / "data" / "clean" / "EURSEK"
        dst.mkdir()
        for f in src.glob("EURUSD_*.parquet"):
            shutil.copy(f, dst / f.name.replace("EURUSD", "EURSEK"))
        reg = pricedata.registry_module(self.tmp)
        reg.register(eursek_entry())
        man = self.tmp / "data" / "clean" / "manifest.json"
        doc = json.loads(man.read_text(encoding="utf-8"))
        doc["symbols"]["EURSEK"] = json.loads(json.dumps(doc["symbols"]["EURUSD"]).replace("EURUSD", "EURSEK"))
        time.sleep(0.02)                                              # a new stamp even on a coarse clock
        man.write_text(json.dumps(doc), encoding="utf-8")

    def test_listed_without_a_restart_geometry_from_the_spec_no_cost_quoted(self):
        before = self.feed.symbols()
        self.assertNotIn("EURSEK", [s["symbol"] for s in before])
        self.assertFalse({s["symbol"]: s for s in before}["EURUSD"]["costs_pending"])
        self.add_eursek()
        after = {s["symbol"]: s for s in self.feed.symbols()}       # the same feed: the manifest changed
        e = after["EURSEK"]
        self.assertEqual((e["digits"], e["pip"], e["point"], e["costs_pending"]), (5, 0.0001, 1e-05, True))
        self.assertIn("H1", e["timeframes"])
        self.assertTrue(pricedata.costs_pending("EURSEK", self.tmp))
        self.assertFalse(pricedata.costs_pending("EURUSD", self.tmp))
        with self.assertRaisesRegex(pricedata.CostsPending, "no FTMO cost model yet for EURSEK"):
            pricedata.cost_model("EURSEK", self.tmp)
        self.assertEqual(pricedata.cost_model("EURUSD", self.tmp)["pip"], 0.0001)   # control: a held one
        c = self.feed.costs("EURSEK")
        self.assertTrue(c["pending"])
        self.assertIn("no FTMO cost model yet", c["why"])
        for k in ("spread_pip", "commission_pip", "all_in_pips", "commission_line"):
            self.assertNotIn(k, c)                                    # no cost is quoted
        self.assertIn("all_in_pips", self.feed.costs("EURUSD"))      # control
        self.assertEqual(len(self.feed.frame("EURSEK", "H1").t), len(self.feed.frame("EURUSD", "H1").t))

    def test_the_api_says_so(self):
        srv = server.make_server(0, feed=self.feed, workspace=self.tmp / "ws", alert_engine=False)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            self.add_eursek()
            with urllib.request.urlopen(base + "/api/symbols", timeout=20) as r:
                syms = {s["symbol"]: s for s in json.loads(r.read())["symbols"]}
            self.assertTrue(syms["EURSEK"]["costs_pending"])
            with urllib.request.urlopen(base + "/api/costs?symbol=EURSEK", timeout=20) as r:
                c = json.loads(r.read())
            self.assertTrue(c["pending"])
            self.assertIn("no FTMO cost model yet", c["why"])
        finally:
            srv.shutdown()
            srv.server_close()


@unittest.skipUnless(HAVE_ADD, "needs priceData with its symbol registry (2026-12-08)")
class SymbolsTest(unittest.TestCase):
    def test_symbols_is_pricedatas_registry(self):
        reg = pricedata.registry_module(pricedata.DEFAULT_ROOT)
        reg.refresh()
        self.assertEqual(list(pricedata.SYMBOLS), list(reg.SYMBOLS))
        self.assertGreaterEqual(len(pricedata.SYMBOLS), 33)
        self.assertIn("EURJPY", pricedata.SYMBOLS)                   # one of the 24 the old 9-symbol tuple lacked
        self.assertNotIn("EURSEK", pricedata.SYMBOLS)
        self.assertEqual(pricedata.SYMBOLS[0], reg.SYMBOLS[0])
        self.assertEqual(set(pricedata.SYMBOLS), set(pricedata.symbols(pricedata.DEFAULT_ROOT)))   # files for each

    def test_the_package_is_never_handed_out_half_loaded(self):
        """The server's threads ask for the package at once; one was handed the module while its code still ran
        (/api/symbols: "no attribute 'COST_MODELS'", 2026-12-08). Eight threads load a fresh copy together: each
        must get the whole package. Power: the old look-up (sys.modules first, no lock) failed 8 of 8 rounds of
        this race (scratch check, 2026-12-08)."""
        for rnd in range(3):
            tmp = Path(tempfile.mkdtemp(prefix="chartlab_pkg_"))
            shutil.copytree(REAL / "price_data", tmp / "price_data", ignore=shutil.ignore_patterns("__pycache__"))
            gate, got, errs = threading.Barrier(8), [], []

            def ask():
                gate.wait()
                try:
                    mod = pricedata.package(tmp)
                    got.append((mod, len(mod.COST_MODELS), callable(mod.all_in_pips)))
                except Exception as exc:                          # noqa: BLE001 - counted below
                    errs.append(repr(exc))
            ts = [threading.Thread(target=ask) for _ in range(8)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(60)
            self.assertEqual(errs, [], rnd)
            self.assertEqual(len(got), 8)
            self.assertEqual(len({id(m) for m, _, _ in got}), 1)    # one module, loaded once
            self.assertTrue(all(n >= 33 and ok for _, n, ok in got))

    def test_a_scratch_copy_never_takes_the_real_package_name(self):
        """In a fresh process: a test's scratch copy loaded FIRST, then deleted (a test class's teardown), then
        priceData's own ``import price_data`` (its tests, its scripts) must get the REAL package, whose registry finds
        its symbols.json. The old rule (the first root loaded takes the name) failed exactly so: EndToEndTest after
        test_live_feed under pytest, FileNotFoundError for the deleted copy's symbols.json (2026-12-08)."""
        import subprocess
        code = "\n".join([
            "import shutil, sys, tempfile",
            "from pathlib import Path",
            f"sys.path.insert(0, {str(Path(__file__).resolve().parent.parent.parent)!r})",
            "from chartlab import pricedata",
            "tmp = Path(tempfile.mkdtemp(prefix='chartlab_pkgname_'))",
            f"shutil.copytree({str(REAL / 'price_data')!r}, tmp / 'price_data', "
            "ignore=shutil.ignore_patterns('__pycache__'))",
            "scratch = pricedata.package(tmp)",
            "assert scratch.__name__ != 'price_data', scratch.__name__",
            "assert len(scratch.COST_MODELS) >= 33",
            "shutil.rmtree(tmp)",
            f"sys.path.insert(0, {str(REAL)!r})",
            "import price_data",
            f"assert Path(price_data.__file__).resolve() == Path({str(REAL / 'price_data' / '__init__.py')!r}).resolve()",
            "price_data.registry.refresh(force=True)",
            "assert pricedata.package() is price_data",
            "print('OK', scratch.__name__)"])
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                             env={**os.environ, "PRICEDATA_ROOT": str(REAL)})
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("OK _chartlab_price_data_", out.stdout)

    def test_fallbacks(self):
        s = pricedata._RegistrySymbols()
        s._looked, s._reg = True, None                               # an older priceData: its manifest's list
        self.assertEqual(tuple(s), pricedata.symbols(pricedata.DEFAULT_ROOT))
        old = pricedata.DEFAULT_ROOT
        try:
            pricedata.DEFAULT_ROOT = Path(tempfile.gettempdir()) / "no_pricedata_here"
            self.assertEqual(tuple(s), pricedata.LEGACY_SYMBOLS)     # no priceData at all
        finally:
            pricedata.DEFAULT_ROOT = old


# ------------------------------------------------------------------------------------------------- the page
@unittest.skipUnless(HAVE_ADD and HAVE_BROWSER, "needs priceData (2026-12-08) and Microsoft Edge")
class AddPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = scratch_root(Path(tempfile.mkdtemp(prefix="chartlab_addpage_")))
        cls.sync = FakeSync()
        cls.sync.status = {"state": "live", "why": "syncing", "integrity": "ok", "server_now": None, "terminal_open": True}
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False, live=cls.sync,
                                     keep_live_set=False)
        cls.runner, cls.opened = Runner(), []
        cls.srv.hooks["additions"] = adding.Additions(cls.tmp, spawn=cls.runner, ttl=0)
        cls.srv.hooks["open_terminal"] = lambda: cls.opened.append(1) or {"started": True, "why": "fake start"}
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1400, height=820, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open_page(self, win):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf=H1")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.watch() && "
                    "WS.watch().debug().active && WS.watch().debug().addsOk === true", timeout=90)
        self.b.eval("WS.idle()", timeout=60)
        self.b.eval("document.querySelector('#side .tab[data-side=watch]').click()")
        self.b.pump(0.5)

    def wl(self):
        return self.b.eval("WS.watch().debug()")

    def test_card_add_progress_refusal_cancel_banner_and_rename(self):
        self.open_page("add1")
        self.b.eval("WS.watch().add('EURSEK'); WS.watch().add('ETHUSD'); WS.watch().add('US100.CASH')")
        self.b.wait("WS.watch().debug().states.EURSEK === 'missing'", timeout=10)
        # a refusal: priceData's reason in the card, nothing queued (round 7: asked before the click, no button)
        self.b.eval("WS.watch().open('ETHUSD')")
        self.b.wait("document.getElementById('addNo')", timeout=10)
        self.assertIn("cannot be added by priceData's job", self.b.eval("document.getElementById('addNo').textContent"))
        self.assertFalse(self.b.eval("!!document.getElementById('addGo')"))
        self.assertEqual(self.runner.calls, [])
        # "Add to priceData": queued through priceData, the row turns ⬇ with its step, the card shows the progress
        self.b.eval("WS.watch().open('EURSEK')")
        self.b.wait("document.getElementById('addGo') && !document.getElementById('addGo').disabled && "
                    "document.getElementById('addCard').dataset.s === 'EURSEK'", timeout=10)
        self.b.eval("document.getElementById('addGo').click()")
        self.b.wait("WS.watch().debug().states.EURSEK === 'adding'", timeout=10)
        self.assertEqual(len(self.runner.calls), 1)
        self.assertTrue((self.tmp / "data" / "additions" / "EURSEK.json").is_file())
        self.b.wait("document.getElementById('addCancel')", timeout=10)              # the card now shows the request
        row = self.b.eval("document.querySelector(\"#sideWatch .wl[data-s='EURSEK']\").textContent")
        self.assertIn("⬇", row)
        self.assertIn("queued", row)
        self.assertTrue(self.wl()["polling"])                                       # every 3 s while active
        # priceData's job starts: the step shows up by itself
        mod = pricedata.additions_module(self.tmp)
        mod.update(self.tmp, "EURSEK", "dumping", why="the nine timeframes of EURSEK from 2019")
        self.b.wait("document.querySelector(\"#sideWatch .wl[data-s='EURSEK'] .addl\") && "
                    "document.querySelector(\"#sideWatch .wl[data-s='EURSEK'] .addl\").textContent.indexOf('downloading') >= 0",
                    timeout=10)
        self.assertFalse(self.b.eval("!!document.getElementById('addCancel')"))     # running: no cancel
        self.b.eval("document.getElementById('mClose').click()")
        self.b.pump(3.5)                                                            # a poll with the card closed
        self.assertTrue(self.b.eval("document.getElementById('modal').classList.contains('hide')"))   # stays closed
        # the terminal closes while priceData works: the banner says keep it closed, with no button
        jobs = pricedata.jobs_module(self.tmp)
        with jobs.job_lock(self.tmp, "add_symbol", "adding EURSEK", wait_s=0):
            jobs.set_step(self.tmp, mod.LABEL["dumping"])
            self.sync.status = {"state": "down", "why": "the FTMO terminal is closed", "integrity": "ok",
                                "server_now": None, "terminal_open": False}
            self.b.wait("document.getElementById('termBanner').textContent.indexOf('keep it closed') >= 0", timeout=20)
            self.assertFalse(self.b.eval("!!document.getElementById('tbOpen')"))       # never offered meanwhile
            # the request's text first ("will add ... as soon as the terminal is closed"), the job's own at the next
            # look (every 3 s while a request is active, every 5 s while the terminal is closed)
            self.b.wait("document.getElementById('termBanner').textContent.indexOf('priceData is adding EURSEK') >= 0",
                        timeout=15)
            self.assertIn("downloading from 2019", self.b.eval("document.getElementById('termBanner').textContent"))
            self.assertFalse(self.b.eval("!!document.getElementById('tbOpen')"))
        # the job ends: built (as the job leaves it) -> the row gets its chart, the banner offers the button again
        CostsPendingTest.add_eursek(SimpleNamespace(tmp=self.tmp))
        mod.update(self.tmp, "EURSEK", "built", why="added: clean from 2022-01-01; costs pending review")
        self.b.wait("WS.watch().debug().states.EURSEK === 'off'", timeout=20)
        self.b.wait("document.getElementById('tbOpen')", timeout=20)
        self.assertIn("is in priceData now", self.b.eval("document.getElementById('stMsg').textContent"))
        self.b.eval("WS.watch().open('EURSEK')")
        self.b.wait("WS.debug().cells[0].symbol === 'EURSEK' && WS.debug().cells[0].bars > 0", timeout=60)
        # a FTMO-named row takes priceData's name once priceData holds it (US100.CASH -> US100): asked from another
        # window, the page picks the request up at its next look, then the job's end state
        self.srv.hooks["additions"].request("US100.cash", CATALOG)
        self.b.eval("WS.watch().pollAdds()")
        self.b.wait("WS.watch().debug().states['US100.CASH'] === 'adding'", timeout=10)
        reg = pricedata.registry_module(self.tmp)
        e = eursek_entry()
        e.update(symbol="US100", broker="US100.cash", **{"class": "index_us"})
        reg.register(e)
        src, dst = self.tmp / "data" / "clean" / "EURUSD", self.tmp / "data" / "clean" / "US100"
        dst.mkdir()
        for f in src.glob("EURUSD_*.parquet"):
            shutil.copy(f, dst / f.name.replace("EURUSD", "US100"))
        man = self.tmp / "data" / "clean" / "manifest.json"
        doc = json.loads(man.read_text(encoding="utf-8"))
        doc["symbols"]["US100"] = json.loads(json.dumps(doc["symbols"]["EURUSD"]).replace("EURUSD", "US100"))
        man.write_text(json.dumps(doc), encoding="utf-8")
        mod.update(self.tmp, "US100", "built", why="added: clean from 2022-01-01; costs pending review")
        self.b.wait("WS.watch().debug().rows.some(function (r) { return r.symbol === 'US100'; })", timeout=20)
        self.assertFalse(self.b.eval("WS.watch().debug().rows.some(function (r) { return r.symbol === 'US100.CASH'; })"))
        self.b.wait("!localStorage.getItem('chartlab.ws.watch')", timeout=20)       # the renamed list is saved
        syms = [r.get("symbol") for r in self.srv.watchlists.get()[0]["lists"][0]["rows"]]
        self.assertIn("US100", syms)
        self.assertNotIn("US100.CASH", syms)
        self.assertEqual(self.wl()["states"]["US100"], "off")
        self.assertEqual([e for e in self.b.errors if "status of 400" not in e and "status of 409" not in e], [])
