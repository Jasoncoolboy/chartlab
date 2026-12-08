"""Round 5, Phase 4 (owner 2026-12-07, docs/ROUND5_PLAN.md §4.1): the watchlist and the live set.

* the store (``workspace/watchlists.json``): the default list = the owner's 13 core symbols in sections; a save based
  on an older revision is refused (409) with the file as it is; bad documents are refused with the reason; a symbol
  twice keeps its first place; a broken hand-edited file shows the default and is kept;
* the catalogue: FTMO's names joined with priceData's (``US30.cash`` -> ``US30``), a symbol priceData lacks is marked
  not held, a priceData symbol FTMO stopped listing is marked not offered; before any catalogue, priceData's symbols;
* the live set (Q2): the active list + the charts that ask ``/api/live`` (kept ``LINGER_S`` after their last ask) +
  active alerts, held symbols only; an empty wish keeps the set; an old priceData without ``set_symbols`` is left as
  it is;
* END TO END through priceData's real ``LiveSync`` (its own fake terminal): a chart opened on a symbol outside the
  live set brings it in, caught up from the clean end with every minute equal to the terminal's, and it leaves after
  the linger; planted control: without the ask the symbol is never synced;
* the HTTP API on a temp priceData root, and the PAGE (headless Edge): add from the catalogue, sections, remove with
  ✕ / Delete, drag to reorder, ↑ / ↓ switch the chart, several lists, a not-in-priceData card, prices equal to
  ``/api/quotes``, and everything survives a reload.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_live_feed import HAVE_BROWSER, HAVE_DATA, REAL, FakeSync, make_root, pd  # noqa: E402

if pd is not None:
    import numpy as np
    from chartlab import feeds, server, watchlists as WLM  # noqa: E402
if HAVE_BROWSER:
    from cdp import Browser  # noqa: E402

HELD = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD", "EURGBP", "XAUUSD", "XAGUSD", "US30",
        "GER40", "BTCUSD", "EURJPY"]
CATALOG = {"written": "2026-12-07T10:00:00", "terminal": {"login": 1, "server": "FTMO-Demo", "build": 1}, "count": 3,
           "symbols": [
               {"name": "EURUSD", "description": "Euro vs US Dollar", "folder": "Forex", "group": "Forex", "digits": 5,
                "pricedata": "EURUSD"},
               {"name": "US30.cash", "description": "Dow Jones", "folder": "Indices\\Cash", "group": "Indices",
                "digits": 2, "pricedata": "US30"},
               {"name": "XNGUSD", "description": "Natural gas", "folder": "Energies", "group": "Energies", "digits": 3,
                "pricedata": None}]}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class SetSync:
    """A live layer that records its symbol set (what LiveSetKeeper drives)."""

    def __init__(self, symbols):
        self.symbols = list(symbols)
        self.calls = []

    def set_symbols(self, syms):
        old = list(self.symbols)
        self.symbols = list(syms)
        self.calls.append(list(syms))
        return {"symbols": list(syms), "added": [s for s in syms if s not in old],
                "removed": [s for s in old if s not in syms]}


# ---------------------------------------------------------------------------------------------- store, catalogue, keeper
@unittest.skipUnless(pd is not None, "needs pandas")
class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="chartlab_wl_"))
        self.st = WLM.WatchlistStore(self.tmp, lambda: HELD)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_is_the_core_symbols_in_sections(self):
        doc, rev = self.st.get()
        self.assertEqual(rev, "0")
        self.assertEqual(WLM.symbols_of(doc), ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD",
                                              "EURGBP", "XAUUSD", "XAGUSD", "US30", "GER40", "BTCUSD"])
        self.assertEqual([r["section"] for r in doc["lists"][0]["rows"] if "section" in r],
                         ["Majors", "Crosses", "Metals", "Indices", "Crypto"])
        only = WLM.WatchlistStore(self.tmp, lambda: ["EURUSD", "EURJPY"]).get()[0]       # a root without most of them
        self.assertEqual(WLM.symbols_of(only), ["EURUSD"])

    def test_revisions_and_conflicts(self):
        doc = {"active": "A", "lists": [{"name": "A", "rows": [{"section": "Fx"}, {"symbol": "eurusd"},
                                                                 {"symbol": "EURUSD"}, {"symbol": "US30.cash"}]},
                                        {"name": "B", "rows": []}]}
        ok, rev, saved = self.st.put(doc, "0")
        self.assertTrue(ok)
        self.assertEqual(saved["lists"][0]["rows"], [{"section": "Fx"}, {"symbol": "EURUSD"}, {"symbol": "US30.CASH"}])
        self.assertEqual(self.st.get(), (saved, rev))
        ok2, rev2, theirs = self.st.put({"active": "B", "lists": doc["lists"]}, "0")      # stale base: refused
        self.assertFalse(ok2)
        self.assertEqual((rev2, theirs), (rev, saved))
        self.assertEqual(self.st.get()[1], rev)                                             # nothing written
        ok3, rev3, _ = self.st.put({"active": "B", "lists": doc["lists"]}, rev)
        self.assertTrue(ok3)
        self.assertNotEqual(rev3, rev)
        self.assertEqual(WLM.symbols_of(self.st.get()[0]), [])
        self.assertEqual(WLM.symbols_of(self.st.get()[0], "A"), ["EURUSD", "US30.CASH"])
        (self.tmp / WLM.FILE).write_text(json.dumps({"active": "B", "lists": [{"name": "B", "rows": [{"symbol": "GBPUSD"}]}]}))
        self.assertEqual(WLM.symbols_of(self.st.get()[0]), ["GBPUSD"])                      # an edit from outside: seen

    def test_bad_documents_are_refused_with_the_reason(self):
        bad = [({}, "at least one list"), ({"lists": []}, "at least one list"),
               ({"lists": [{"name": "", "rows": []}]}, "list name"),
               ({"lists": [{"name": "A", "rows": []}, {"name": "a", "rows": []}]}, "two lists"),
               ({"lists": [{"name": "A", "rows": [{"symbol": "../etc"}]}]}, "bad symbol"),
               ({"lists": [{"name": "A", "rows": [{"symbol": "EUR USD"}]}]}, "bad symbol"),
               ({"lists": [{"name": "A", "rows": [{"section": "x" * 41}]}]}, "section name"),
               ({"lists": [{"name": "L%d" % i, "rows": []} for i in range(31)]}, "at most 30")]
        for doc, why in bad:
            with self.subTest(why=why), self.assertRaises(WLM.WatchlistError) as cm:
                self.st.put(doc, None)
            self.assertIn(why, str(cm.exception))
        self.assertFalse((self.tmp / WLM.FILE).exists())

    def test_a_broken_file_shows_the_default_and_is_kept(self):
        (self.tmp / WLM.FILE).write_text("{not json")
        doc, rev = self.st.get()
        self.assertEqual(doc, WLM.default_doc(HELD))
        self.assertNotEqual(rev, "0")
        self.assertEqual((self.tmp / WLM.FILE).read_text(), "{not json")


@unittest.skipUnless(pd is not None, "needs pandas")
class CatalogTest(unittest.TestCase):
    def test_joined_with_pricedata(self):
        held = [{"symbol": s, "digits": 5} for s in ("EURUSD", "US30", "BTCUSD")]
        v = WLM.catalog_view(CATALOG, held, ["EURUSD"])
        by = {r["symbol"]: r for r in v["symbols"]}
        self.assertEqual(set(by), {"EURUSD", "US30", "XNGUSD", "BTCUSD"})
        self.assertEqual((by["US30"]["broker"], by["US30"]["held"], by["US30"]["group"]), ("US30.cash", True, "Indices"))
        self.assertEqual((by["XNGUSD"]["held"], by["XNGUSD"]["offered"]), (False, True))
        self.assertEqual((by["BTCUSD"]["held"], by["BTCUSD"]["offered"], by["BTCUSD"]["group"]), (True, False, "Crypto"))
        self.assertEqual([r["symbol"] for r in v["symbols"] if r["live"]], ["EURUSD"])
        self.assertEqual(v["groups"], ["Forex", "Indices", "Energies", "Crypto"])
        none = WLM.catalog_view(None, held)                        # no catalogue yet: priceData's own, offered unknown
        self.assertEqual({r["symbol"]: (r["group"], r["offered"]) for r in none["symbols"]},
                         {"EURUSD": ("Forex", None), "US30": ("Indices", None), "BTCUSD": ("Crypto", None)})
        self.assertIsNone(none["catalog"])

    def test_guess_group(self):
        self.assertEqual([WLM.guess_group(s) for s in ("EURJPY", "XAGUSD", "GER40", "BTCUSD", "ABC")],
                         ["Forex", "Metals", "Indices", "Crypto", "Other"])


@unittest.skipUnless(pd is not None, "needs pandas")
class KeeperTest(unittest.TestCase):
    def test_union_linger_and_held_only(self):
        sync, clock, want = SetSync(["EURUSD"]), Clock(), {"w": ["EURUSD", "XNGUSD"], "a": []}
        k = WLM.LiveSetKeeper(sync, lambda: want["w"] + want["a"], lambda: HELD, clock=clock, linger=120)
        self.assertIsNone(k.apply())                               # XNGUSD is not held: ignored, nothing changes
        k.touch("gbpusd")
        self.assertTrue(k._wake.is_set())                          # a chart on a symbol not live: the keeper wakes now
        self.assertEqual(k.apply()["added"], ["GBPUSD"])
        want["a"] = ["XAUUSD"]                                     # an active alert
        self.assertEqual(sync.symbols, ["EURUSD", "GBPUSD"])
        self.assertEqual(k.apply()["added"], ["XAUUSD"])
        self.assertEqual(sync.symbols, ["EURUSD", "XAUUSD", "GBPUSD"])
        clock.t += 100
        k.touch("GBPUSD")                                          # still asked for: stays
        clock.t += 100
        self.assertIsNone(k.apply())
        clock.t += 121                                             # nobody asked for 121 s: leaves
        self.assertEqual(k.apply()["removed"], ["GBPUSD"])
        want["w"], want["a"] = [], []                              # an empty wish keeps the set
        self.assertIsNone(k.apply())
        self.assertEqual(sync.symbols, ["EURUSD", "XAUUSD"])
        old = WLM.LiveSetKeeper(SimpleNamespace(symbols=["EURUSD"]), lambda: ["GBPUSD"], lambda: HELD)
        self.assertFalse(old.supported)                            # an older priceData: left alone
        self.assertIsNone(old.apply())
        self.assertIs(old.start(), old)
        self.assertIsNone(old._thread)

    def test_a_refusal_keeps_the_old_set(self):
        class Refuses(SetSync):
            def set_symbols(self, syms):
                raise ValueError("no")
        k = WLM.LiveSetKeeper(Refuses(["EURUSD"]), lambda: ["GBPUSD"], lambda: HELD)
        self.assertIsNone(k.apply())
        self.assertEqual(k.sync.symbols, ["EURUSD"])
        self.assertIn("no", k.status()["error"])

    def test_initial_set_from_the_workspace(self):
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_wl_"))
        try:
            self.assertEqual(WLM.initial_set(tmp, HELD)[:3], ["EURUSD", "GBPUSD", "USDJPY"])      # the default list
            WLM.WatchlistStore(tmp, lambda: HELD).put({"lists": [{"name": "A", "rows": [{"symbol": "XNGUSD"},
                                                                                         {"symbol": "GER40"}]}]}, None)
            (tmp / "layout.json").write_text(json.dumps({"windows": {"main": {"cells": [{"symbol": "EURJPY"},
                                                                                        {"symbol": "GER40"}]}}}))
            (tmp / "alerts").mkdir()
            (tmp / "alerts" / "alerts.json").write_text(json.dumps([{"symbol": "XAUUSD", "status": "active"},
                                                                    {"symbol": "BTCUSD", "status": "paused"}]))
            self.assertEqual(WLM.initial_set(tmp, HELD), ["GER40", "EURJPY", "XAUUSD"])
            (tmp / "layout.json").write_text("{broken")
            self.assertEqual(WLM.initial_set(tmp, HELD), ["GER40", "XAUUSD"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------------------------- end to end, priceData
def _pricedata_live_tests():
    """priceData's own live-layer test helpers (its fake terminal), under a name that cannot clash."""
    p = REAL / "tests" / "test_live.py"
    spec = importlib.util.spec_from_file_location("pricedata_test_live", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


HAVE_SET = HAVE_DATA and "def set_symbols" in (REAL / "price_data" / "live.py").read_text(encoding="utf-8")


@unittest.skipUnless(HAVE_SET, "needs priceData with LiveSync.set_symbols (priceData PR #3)")
class EndToEndTest(unittest.TestCase):
    """ChartLab's keeper driving priceData's real LiveSync on priceData's fake terminal."""

    def run_case(self, ask: bool):
        T = _pricedata_live_tests()
        L = T.L
        tmp = Path(tempfile.mkdtemp(prefix="chartlab_e2e_"))
        old = L.SETTLE_S
        L.SETTLE_S = 0
        try:
            truth = {s: T.truth_series(s) for s in T.SYMS}
            root = T.make_root(tmp, truth)
            fake = T.FakeMT5(truth, T.T0 + pd.Timedelta(seconds=90))
            clock = T.Clock()
            term = L.Terminal(mt5=fake, processes=lambda: [(1, L.TERMINAL)], kill=lambda pid: None)
            sync = L.LiveSync(root, ["EURUSD"], terminal=term, monotonic=clock)
            k = WLM.LiveSetKeeper(sync, lambda: ["EURUSD"], lambda: list(T.SYMS), clock=clock, linger=120)
            T.run(sync, fake, clock, T.T0 + pd.Timedelta(minutes=20))
            if ask:
                k.touch("BTCUSD")                                   # a chart opened on BTCUSD asks /api/live
            k.apply()
            T.run(sync, fake, clock, fake.now + pd.Timedelta(minutes=10))
            btc = L.live_path(root, "BTCUSD")
            if not ask:                                             # planted control: nobody asked, never synced
                self.assertEqual(sync.symbols, ["EURUSD"])
                self.assertFalse(btc.exists())
                self.assertEqual(fake.calls["rates:BTCUSD"], 0)
                return
            self.assertEqual(sync.symbols, ["EURUSD", "BTCUSD"])
            for sym in T.SYMS:                                      # every minute from the clean end, once
                pd.testing.assert_frame_equal(L.load_live(root, sym), T._want(truth, sym, fake.now), check_freq=False)
            self.assertEqual(T.kinds(sync)["reject"], 0)
            clock.t += 121                                          # the chart closed: BTCUSD leaves after the linger
            self.assertEqual(k.apply()["removed"], ["BTCUSD"])
            kept, n = L.load_live(root, "BTCUSD"), fake.calls["rates:BTCUSD"]
            T.run(sync, fake, clock, fake.now + pd.Timedelta(minutes=5))
            self.assertEqual(fake.calls["rates:BTCUSD"], n)
            pd.testing.assert_frame_equal(L.load_live(root, "BTCUSD"), kept)
            sync.stop()
        finally:
            L.SETTLE_S = old
            shutil.rmtree(tmp, ignore_errors=True)

    def test_an_open_chart_brings_its_symbol_in_without_a_hole(self):
        self.run_case(True)

    def test_control_without_the_ask_the_symbol_is_never_synced(self):
        self.run_case(False)


# ---------------------------------------------------------------------------------------------- HTTP
class LiveWithSet(FakeSync):
    def __init__(self):
        super().__init__()
        self.symbols = ["EURUSD"]
        self.calls = []

    def set_symbols(self, syms):
        self.calls.append(list(syms))
        self.symbols = list(syms)
        return {"symbols": list(syms), "added": [], "removed": []}


@unittest.skipUnless(HAVE_DATA, "needs priceData's clean EURUSD")
class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_wlapi_"))
        cls.full, cls.t0, cls.end = make_root(cls.tmp)
        (cls.tmp / "data" / "live" / "catalog.json").write_text(json.dumps(CATALOG))
        cls.sync = LiveWithSet()
        cls.feed = feeds.PriceDataFeed(cls.tmp, live=cls.sync)
        cls.srv = server.make_server(0, feed=cls.feed, workspace=cls.tmp / "ws", alert_engine=False, live=cls.sync,
                                     keep_live_set=False)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, path, body=None, method="GET"):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_watchlists_round_trip_conflict_and_refusal(self):
        st, j = self.call("/api/watchlists")
        self.assertEqual((st, j["rev"], len(WLM.symbols_of(j["doc"]))), (200, "0", 13))      # the core 13
        doc = {"active": "Main", "lists": [{"name": "Main", "rows": [{"symbol": "EURUSD"}, {"symbol": "XNGUSD"}]}]}
        st, j = self.call("/api/watchlists", {"doc": doc, "base": "0"}, "PUT")
        self.assertEqual(st, 200)
        rev = j["rev"]
        st, j = self.call("/api/watchlists", {"doc": doc, "base": "0"}, "PUT")
        self.assertEqual((st, j["conflict"], j["rev"]), (409, True, rev))
        st, j = self.call("/api/watchlists", {"doc": {"lists": [{"name": "A", "rows": [{"symbol": "a b"}]}]},
                                              "base": rev}, "PUT")
        self.assertEqual(st, 400)
        self.assertIn("bad symbol", j["error"])
        self.assertTrue(self.srv.liveset._wake.is_set())             # the save woke the keeper
        self.srv.liveset.apply()
        self.assertEqual(self.sync.symbols, ["EURUSD"])              # XNGUSD is not held: never sent to priceData

    def test_catalog(self):
        st, j = self.call("/api/catalog")
        by = {r["symbol"]: r for r in j["symbols"]}
        self.assertEqual((by["EURUSD"]["held"], by["EURUSD"]["live"]), (True, True))
        self.assertEqual((by["XNGUSD"]["held"], by["US30"]["held"], by["US30"]["broker"]), (False, True, "US30.cash"))
        self.assertEqual((by["US30"]["live"], by["GBPUSD"]["offered"]), (False, False))   # the manifest's 33 are held
        self.assertEqual(j["catalog"]["count"], 3)

    def test_api_live_brings_a_chart_into_the_live_set(self):
        self.call("/api/live?symbol=EURUSD&tf=M1")
        self.assertIn("EURUSD", self.srv.liveset.seen)
        self.assertEqual(self.call("/api/info")[1]["liveset"]["symbols"], self.sync.symbols)

    def test_quotes_with_spread_and_unknown_left_out(self):
        nxt = self.full["M1"].index[-1] + pd.Timedelta(minutes=1)
        self.sync.f = {"time": int(nxt.value // 10**9), "open": 1.1, "high": 1.1, "low": 1.1, "close": 1.10012,
                       "volume": 1}
        self.sync.tk = {"time": int(nxt.value // 10**9), "bid": 1.10012, "ask": 1.10019}
        try:
            st, j = self.call("/api/quotes?symbols=EURUSD,XNGUSD,NOPE")
            self.assertEqual(list(j["quotes"]), ["EURUSD"])
            q = j["quotes"]["EURUSD"]
            self.assertEqual((q["live"], q["bid"], q["ask"], q["sp"]), (True, 1.10012, 1.10019, 0.7))
        finally:
            self.sync.f = self.sync.tk = None
        q = self.call("/api/quotes?symbols=EURUSD")[1]["quotes"]["EURUSD"]
        self.assertNotIn("sp", q)                                     # nothing forming: the D1 closes, no spread
        self.assertFalse(q["live"])


# ---------------------------------------------------------------------------------------------- the page
@unittest.skipUnless(HAVE_DATA and HAVE_BROWSER, "needs priceData's clean data and Microsoft Edge")
class WatchPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="chartlab_wlpage_"))
        cls.feed = feeds.PriceDataFeed()
        cls.srv = server.make_server(0, workspace=cls.tmp / "ws", alert_engine=False, feed=cls.feed)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.b = Browser(width=1400, height=820, timeout=90).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open_page(self, win="main"):
        self.b.errors.clear()
        self.b.goto(self.url + f"?win={win}&symbol=EURUSD&tf=H1")
        self.b.wait("window.WS && WS.debug().cells.length && WS.debug().cells[0].bars > 0 && WS.watch() && "
                    "WS.watch().debug().active", timeout=90)
        self.b.eval("WS.idle()", timeout=60)
        self.b.eval("document.querySelector('#side .tab[data-side=watch]').click()")
        self.b.pump(0.5)

    def wl(self):
        return self.b.eval("WS.watch().debug()")

    def saved(self):
        return self.srv.watchlists.get()[0]

    def click(self, sel, button="left", n=1):
        r = self.b.eval(f"(function(){{var r=document.querySelector({json.dumps(sel)}).getBoundingClientRect();"
                        f"return {{x:r.left+r.width/2,y:r.top+r.height/2}};}})()")
        for _ in range(n):
            self.b.mouse("mousePressed", r["x"], r["y"], button=button, clickCount=1)
            self.b.mouse("mouseReleased", r["x"], r["y"], button=button, clickCount=1)
        self.b.pump(0.3)

    def wait_saved(self):
        self.b.wait("!document.getElementById('stSave').textContent.match(/Saving|Not saved/) && "
                    "!localStorage.getItem('chartlab.ws.watch')", timeout=30)

    def test_the_list_add_remove_drag_keys_and_reload(self):
        self.open_page()
        d = self.wl()
        self.assertEqual([r.get("symbol") for r in d["rows"] if "symbol" in r][:3], ["EURUSD", "GBPUSD", "USDJPY"])
        self.assertGreaterEqual(d["catalogSize"], 33)
        # prices: the page shows what /api/quotes says (no live layer: the last two complete D1 closes)
        self.b.wait("Object.keys(WS.watch().debug().quotes).length >= 13", timeout=30)
        q = self.feed.quotes(["EURUSD"])["EURUSD"]
        self.assertEqual(self.wl()["quotes"]["EURUSD"]["c"], q["c"])
        shown = self.b.eval("document.querySelector(\"#sideWatch .wl[data-s='EURUSD'] .p\").textContent")
        self.assertEqual(shown, f"{q['c']:.5f}")
        self.assertEqual(set(self.wl()["states"].values()), {"off"})            # not live (no --live): ○
        # + : search the catalogue, add EURJPY after the selection, then a symbol priceData lacks
        self.click("#sideWatch .wl[data-s='EURUSD']")
        self.click("#wlAdd")
        self.b.eval("var q=document.getElementById('wlQ'); q.value='eurjp'; q.dispatchEvent(new Event('input'))")
        self.b.pump(0.2)
        self.assertEqual(self.b.eval("document.querySelector('#wlHits .hit.on').dataset.s"), "EURJPY")
        self.b.key("Enter", "Enter")
        self.b.key("Escape", "Escape")
        self.wait_saved()
        syms = WLM.symbols_of(self.saved())
        self.assertEqual(syms[:2], ["EURUSD", "EURJPY"])
        self.b.eval("WS.watch().add('XNGUSD')")
        self.wait_saved()
        self.assertEqual(self.wl()["states"]["XNGUSD"], "missing")
        self.click("#sideWatch .wl[data-s='XNGUSD']")
        self.assertIn("is not in priceData yet", self.b.eval("document.getElementById('mTitle').textContent"))
        self.assertEqual(self.b.eval("WS.debug().cells[0].symbol"), "EURUSD")       # no chart for it
        self.b.key("Escape", "Escape")
        # ✕ removes it; Delete removes the selected row
        self.b.eval("document.querySelector(\"#sideWatch .wl[data-s='XNGUSD'] .x\").click()")
        self.click("#sideWatch .wl[data-s='EURJPY']")
        self.b.wait("WS.debug().cells[0].symbol === 'EURJPY'", timeout=60)
        self.b.key("Delete", "Delete")
        self.wait_saved()
        syms = WLM.symbols_of(self.saved())
        self.assertNotIn("XNGUSD", syms)
        self.assertNotIn("EURJPY", syms)
        # ↑ / ↓ walk the list and switch the chart (EURUSD -> GBPUSD); a click on the chart gives the keys back
        self.click("#sideWatch .wl[data-s='EURUSD']")
        self.b.wait("WS.debug().cells[0].symbol === 'EURUSD'", timeout=60)
        self.b.key("ArrowDown", "ArrowDown")
        self.b.wait("WS.debug().cells[0].symbol === 'GBPUSD'", timeout=60)
        self.b.key("ArrowUp", "ArrowUp")
        self.b.wait("WS.debug().cells[0].symbol === 'EURUSD'", timeout=60)
        r = self.b.eval("(function(){var r=WS.cells()[0].root.getBoundingClientRect(); return {x:r.left+r.width/2, y:r.top+r.height/2};})()")
        self.b.mouse("mousePressed", r["x"], r["y"], button="left", clickCount=1)
        self.b.mouse("mouseReleased", r["x"], r["y"], button="left", clickCount=1)
        self.b.pump(0.2)
        self.assertFalse(self.wl()["focus"])
        self.b.key("ArrowDown", "ArrowDown")
        self.b.pump(0.5)
        self.assertEqual(self.b.eval("WS.debug().cells[0].symbol"), "EURUSD")      # the chart's own key now
        # drag USDJPY above EURUSD (the real drag events)
        self.b.eval("""(function(){var a=document.querySelector("#sideWatch .wl[data-s='USDJPY']"),
            b=document.querySelector("#sideWatch .wl[data-s='EURUSD']"), dt=new DataTransfer(), r=b.getBoundingClientRect();
            a.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dt}));
            b.dispatchEvent(new DragEvent('dragover',{bubbles:true,cancelable:true,dataTransfer:dt,clientY:r.top+2}));
            b.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:dt,clientY:r.top+2}));
            a.dispatchEvent(new DragEvent('dragend',{bubbles:true,dataTransfer:dt}));})()""")
        self.wait_saved()
        rows = self.saved()["lists"][0]["rows"]
        self.assertEqual(rows[:3], [{"section": "Majors"}, {"symbol": "USDJPY"}, {"symbol": "EURUSD"}])
        # a second list, then back; collapse a section; all of it survives a reload
        self.b.eval("WS.watch().newList('Scalps'); WS.watch().add('XAUUSD'); WS.watch().add('GER40')")
        self.wait_saved()
        self.assertEqual(WLM.symbols_of(self.saved()), ["XAUUSD", "GER40"])
        self.b.eval("WS.watch().useList('Main')")
        self.b.eval("document.querySelector('#sideWatch .wsec .tw').click()")        # collapse Majors
        self.wait_saved()
        before = self.saved()
        self.assertTrue(before["lists"][0]["rows"][0].get("collapsed"))
        self.open_page()
        d = self.wl()
        self.assertEqual((d["active"], d["lists"]), ("Main", ["Main", "Scalps"]))
        self.assertEqual(self.b.eval("document.querySelectorAll(\"#sideWatch .wl[data-s='USDJPY']\").length"), 0)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.b.errors, [])

    def test_a_change_the_server_never_got_is_sent_again(self):
        """ChartLab not answering (the page's PUT fails): the change stays in this browser, is retried by itself, and a
        page reloaded meanwhile sends it again. Control: the server's file lacks it while the PUT fails."""
        self.open_page("w2")
        self.b.eval("""(function(){var f=window.fetch; window.WL_FAIL=true; window.fetch=function(u,o){
            if (window.WL_FAIL && String(u).indexOf('/api/watchlists')>=0 && o && o.method==='PUT')
              return Promise.reject(new TypeError('Failed to fetch'));
            return f.apply(this, arguments);};})()""")
        self.b.eval("WS.watch().add('AUDCAD')")
        self.b.wait("document.getElementById('stSave').textContent.indexOf('Not saved') >= 0", timeout=30)
        self.assertNotIn("AUDCAD", WLM.symbols_of(self.saved()))           # control: the server never got it
        self.b.eval("window.WL_FAIL=false")
        self.b.wait("document.getElementById('stSave').textContent.indexOf('Saved') >= 0 && "
                    "!localStorage.getItem('chartlab.ws.watch')", timeout=60)       # retried by itself
        self.assertIn("AUDCAD", WLM.symbols_of(self.saved()))
        # a change still unsent when the page goes: the reload sends it
        self.b.eval("window.WL_FAIL=true; WS.watch().add('AUDNZD')")
        self.b.wait("document.getElementById('stSave').textContent.indexOf('Not saved') >= 0", timeout=30)
        self.assertNotIn("AUDNZD", WLM.symbols_of(self.saved()))
        leave = ("(function(){var e=new Event('beforeunload',{cancelable:true}); window.dispatchEvent(e); "
                 "return e.defaultPrevented;})()")
        self.assertTrue(self.b.eval(leave))                                 # the tab asks before closing
        n = len(self.b.dialogs)
        self.open_page("w2")                                                # left anyway (the prompt accepted)
        self.assertEqual([d["type"] for d in self.b.dialogs[n:]], ["beforeunload"])
        self.b.wait("!localStorage.getItem('chartlab.ws.watch')", timeout=30)
        self.assertIn("AUDNZD", WLM.symbols_of(self.saved()))
        self.assertIn("AUDNZD", self.b.eval("WS.watch().symbols()"))

    def test_categories_in_the_top_symbol_search(self):
        self.open_page()
        self.b.eval("var i=document.getElementById('symIn'); i.focus(); i.value='metals'; i.dispatchEvent(new Event('input'))")
        self.b.pump(0.3)
        hits = self.b.eval("Array.prototype.map.call(document.querySelectorAll('#symDrop .hit[data-s]'), function(h){return h.dataset.s;})")
        self.assertEqual(sorted(hits), ["XAGUSD", "XAUUSD"])
        self.b.key("Escape", "Escape")


if __name__ == "__main__":
    unittest.main()
