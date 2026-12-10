"""Watchlists, FTMO's symbol catalogue and the live set (round 5 Phase 4, owner 2026-12-07; ``docs/ROUND5_PLAN.md`` §4.1).

* **Watchlists** (``workspace/watchlists.json``): named lists of symbols with section headers, in the owner's order.
  Saved like the drawings: the file's revision is a hash of its bytes, and a write based on an older revision is
  refused (409) with the file as it is now. ``WatchlistStore``.
* **Catalogue**: every symbol the owner's FTMO terminal offers, as priceData's live layer last wrote it
  (``data/live/catalog.json``, written at each attach), joined with what priceData holds. A symbol priceData does not
  hold has no chart: FTMO prices come from priceData only (no preview from another source). Before the live layer has
  ever attached, the catalogue is priceData's own symbols. ``catalog_view``.
* **Live set** (Q2: "the union, so an alert never goes deaf"): the symbols of the ACTIVE watchlist + the symbols of
  the charts open on any page (a chart asks ``/api/live`` every second while it follows the newest bar; it stays in
  the set ``LINGER_S`` after its last ask, so switching back and forth does not re-probe) + the symbols with an active
  alert. Only symbols priceData holds. ``LiveSetKeeper`` hands the set to priceData's ``LiveSync.set_symbols``, which
  catches an added symbol up with no hole (priceData ``docs/LIVE.md``).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, List, Optional

LINGER_S = 120.0                 # an open chart's symbol stays live this long after its last /api/live ask
KEEP_EVERY_S = 2.0               # the keeper compares the wanted set with the live layer's this often
MAX_LISTS, MAX_ROWS, MAX_NAME = 30, 600, 40
SYMBOL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._#&-]{0,31}$")        # FTMO names: US30.cash, ...
FILE = "watchlists.json"

# The owner's 13 core symbols (global notes) open the first list; the 20 G8 crosses are a search away.
DEFAULT_SECTIONS = (("Majors", ("EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD")),
                    ("Crosses", ("EURGBP",)), ("Metals", ("XAUUSD", "XAGUSD")), ("Indices", ("US30", "GER40")),
                    ("Crypto", ("BTCUSD",)))
_CCY = {"EUR", "GBP", "USD", "JPY", "CHF", "CAD", "AUD", "NZD"}


class WatchlistError(ValueError):
    pass


def guess_group(symbol: str) -> str:
    """A group for a priceData symbol when the terminal's catalogue is not there yet (FTMO's own folders win)."""
    s = symbol.upper()
    if s[:3] in ("XAU", "XAG", "XPT", "XPD"):
        return "Metals"
    if s[:3] in ("BTC", "ETH", "LTC", "XRP"):
        return "Crypto"
    if len(s) == 6 and s[:3] in _CCY and s[3:] in _CCY:
        return "Forex"
    return "Indices" if re.match(r"^[A-Z]{2,3}\d{2,3}", s) else "Other"


def default_doc(held: Iterable[str]) -> dict:
    held = list(held)
    rows: List[dict] = []
    for name, syms in DEFAULT_SECTIONS:
        have = [s for s in syms if s in held]
        if have:
            rows.append({"section": name})
            rows.extend({"symbol": s} for s in have)
    if not rows:                                                    # a priceData root without the core symbols
        rows = [{"symbol": s} for s in held[:20]]
    return {"active": "Main", "lists": [{"name": "Main", "rows": rows}]}


def _name(v, what: str) -> str:
    v = str(v if v is not None else "").strip()
    if not v or len(v) > MAX_NAME or any(ord(c) < 32 for c in v):
        raise WatchlistError(f"bad {what} {v!r}: 1-{MAX_NAME} printable characters")
    return v


def validate(doc) -> dict:
    """The document as stored: ``{active, lists: [{name, rows: [{symbol} | {section, collapsed?}]}]}``. Symbols are
    upper-cased; a symbol twice in one list keeps its first place. Raises ``WatchlistError`` with the reason."""
    if not isinstance(doc, dict) or not isinstance(doc.get("lists"), list) or not doc["lists"]:
        raise WatchlistError("a watchlist document is {active, lists: [{name, rows}]} with at least one list")
    if len(doc["lists"]) > MAX_LISTS:
        raise WatchlistError(f"at most {MAX_LISTS} lists")
    lists, names = [], set()
    for lst in doc["lists"]:
        if not isinstance(lst, dict) or not isinstance(lst.get("rows", []), list):
            raise WatchlistError("each list is {name, rows: [...]}")
        name = _name(lst.get("name"), "list name")
        if name.lower() in names:
            raise WatchlistError(f"two lists are called {name!r}")
        names.add(name.lower())
        rows, seen = [], set()
        for r in lst.get("rows") or []:
            if not isinstance(r, dict):
                raise WatchlistError(f"list {name!r}: a row is {{symbol}} or {{section}}")
            if "section" in r:
                row = {"section": _name(r["section"], "section name")}
                if r.get("collapsed"):
                    row["collapsed"] = True
                rows.append(row)
                continue
            s = str(r.get("symbol") or "").strip()
            if not SYMBOL.match(s):
                raise WatchlistError(f"list {name!r}: bad symbol {s!r}")
            s = s.upper()
            if s not in seen:
                seen.add(s)
                rows.append({"symbol": s})
        if len(rows) > MAX_ROWS:
            raise WatchlistError(f"list {name!r}: at most {MAX_ROWS} rows")
        lists.append({"name": name, "rows": rows})
    active = str(doc.get("active") or lists[0]["name"])
    if active not in [x["name"] for x in lists]:
        active = lists[0]["name"]
    return {"active": active, "lists": lists}


def symbols_of(doc: dict, name: Optional[str] = None) -> List[str]:
    """The symbols of list ``name`` (default: the active one), in order."""
    name = name or doc.get("active")
    for lst in doc.get("lists") or []:
        if lst.get("name") == name:
            return [r["symbol"] for r in lst.get("rows") or [] if "symbol" in r]
    return []


class WatchlistStore:
    """``workspace/watchlists.json`` (module docstring). Thread-safe; revision = a hash of the file's bytes."""

    def __init__(self, folder: Path, held: Callable[[], Iterable[str]]):
        self.path = Path(folder) / FILE
        self.held = held
        self._lock = threading.RLock()
        self._cache = None                    # (mtime_ns, size, doc, rev): the keeper reads it every 2 s

    def _rev(self, raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()[:16]

    def get(self) -> tuple:
        """(doc, rev). No file yet: the default list and revision "0"."""
        with self._lock:
            try:
                st = self.path.stat()
            except FileNotFoundError:
                return default_doc(self.held()), "0"
            key = (st.st_mtime_ns, st.st_size)
            if self._cache and self._cache[:2] == key:
                return json.loads(json.dumps(self._cache[2])), self._cache[3]
            raw = self.path.read_bytes()
            try:
                doc = validate(json.loads(raw.decode("utf-8")))
            except (ValueError, WatchlistError):               # hand-edited and broken: keep it, show the default
                doc = default_doc(self.held())
            self._cache = (key[0], key[1], doc, self._rev(raw))
            return json.loads(json.dumps(doc)), self._cache[3]

    def put(self, doc, base: Optional[str]) -> tuple:
        """Save unless the file changed since revision ``base``: (ok, rev, doc). Refused: (False, rev now, theirs)."""
        doc = validate(doc)
        with self._lock:
            cur_doc, cur = self.get()
            if base is not None and str(base) != cur:
                return False, cur, cur_doc
            raw = json.dumps(doc, indent=1).encode("utf-8")
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_bytes(raw)
            tmp.replace(self.path)
            self._cache = None
            return True, self._rev(raw), doc


def catalog_view(catalog: Optional[dict], held: List[dict], live_set: Optional[Iterable[str]] = None, *,
                 brokers: Optional[dict] = None, adding: Optional[dict] = None, cannot_add=None) -> dict:
    """The page's symbol catalogue: one row per FTMO symbol (``catalog``: priceData's ``read_catalog``) plus every
    priceData symbol the catalogue lacks. Row: ``symbol`` (priceData's name when priceData holds it, else FTMO's),
    ``broker`` (FTMO's name), ``group`` / ``folder`` (FTMO's), ``desc``, ``digits``, ``held`` (priceData has its bars),
    ``offered`` (the terminal lists it; None = no catalogue yet), ``live`` (in the live set), ``adding`` (priceData's
    latest request to add it: ``state``, ``label``, ``why``; round 5 Phase 5), ``cannot_add`` (round 7: why
    priceData's job cannot add a symbol it does not hold, else None; ``cannot_add`` = a function of FTMO's catalogue
    row, ``adding.Additions.cannot_add``). ``brokers``: priceData name -> FTMO name (priceData's registry), so a symbol
    added since the catalogue was written still maps to priceData's name."""
    live = set(live_set or ())
    have = {h["symbol"]: h for h in held}
    to_pd = {str(b).upper(): s for s, b in (brokers or {}).items() if s in have}
    reqs = {}
    for s, r in (adding or {}).items():
        reqs[str(s).upper()] = r
        if r.get("broker"):
            reqs.setdefault(str(r["broker"]).upper(), r)
    rows, seen = [], set()

    def req_of(sym: str, broker) -> Optional[dict]:
        r = reqs.get(sym) or (reqs.get(str(broker).upper()) if broker else None)
        if not r:
            return None
        return {k: r.get(k) for k in ("symbol", "broker", "state", "label", "why", "updated_at", "requested_at",
                                      "about_min", "result")}
    for r in (catalog or {}).get("symbols") or []:
        name = str(r.get("name") or "")
        pd_name = r.get("pricedata") if r.get("pricedata") in have else to_pd.get(name.upper())
        sym = pd_name if pd_name in have else name.upper()
        if not sym or sym in seen:
            continue
        seen.add(sym)
        rows.append({"symbol": sym, "broker": r.get("name"), "group": r.get("group") or "Other",
                     "folder": r.get("folder") or "", "desc": r.get("description") or "",
                     "digits": r.get("digits"), "held": sym in have, "offered": True, "live": sym in live,
                     "adding": req_of(sym, r.get("name")),
                     "cannot_add": cannot_add(r) if cannot_add is not None and sym not in have else None})
    for sym, h in have.items():
        if sym not in seen:
            rows.append({"symbol": sym, "broker": None, "group": guess_group(sym), "folder": "", "desc": "",
                         "digits": h.get("digits"), "held": True, "offered": False if catalog else None,
                         "live": sym in live, "adding": req_of(sym, None), "cannot_add": None})
    order = {g: i for i, g in enumerate(("Forex", "Metals", "Indices", "Energies", "Crypto"))}
    rows.sort(key=lambda r: (order.get(r["group"], 9), r["group"].lower(), not r["held"], r["symbol"]))
    return {"symbols": rows, "catalog": {k: (catalog or {}).get(k) for k in ("written", "terminal", "count")}
            if catalog else None, "groups": sorted({r["group"] for r in rows}, key=lambda g: (order.get(g, 9), g))}


class LiveSetKeeper:
    """Keeps priceData's live set = the wanted symbols (module docstring). ``wanted()`` returns the watchlist's and
    the active alerts' symbols; ``touch(symbol)`` records an open chart. Only symbols in ``held()`` go live. An empty
    wish keeps the set as it is (the live layer needs at least one symbol for its clock)."""

    def __init__(self, sync, wanted: Callable[[], Iterable[str]], held: Callable[[], Iterable[str]], *,
                 every: float = KEEP_EVERY_S, linger: float = LINGER_S, clock: Callable[[], float] = time.monotonic):
        self.sync, self.wanted, self.held = sync, wanted, held
        self.every, self.linger, self.clock = float(every), float(linger), clock
        self.seen: dict = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last: Optional[dict] = None
        self.error: Optional[str] = None
        self.supported = callable(getattr(sync, "set_symbols", None))      # an older priceData: all its symbols

    def touch(self, symbol: str) -> None:
        sym = str(symbol or "").upper()
        with self._lock:
            new = sym not in self.seen or self.clock() - self.seen[sym] > self.linger
            self.seen[sym] = self.clock()
        if new and sym not in (getattr(self.sync, "symbols", None) or ()):
            self._wake.set()                                    # a chart opened on a symbol not yet live: now

    def want(self) -> List[str]:
        held = set(self.held())
        now = self.clock()
        with self._lock:
            charts = [s for s, t in self.seen.items() if now - t <= self.linger]
            for s in [s for s, t in self.seen.items() if now - t > self.linger]:
                del self.seen[s]
        out: List[str] = []
        for s in list(self.wanted()) + sorted(charts):
            s = str(s).upper()
            if s in held and s not in out:
                out.append(s)
        return out

    def apply(self) -> Optional[dict]:
        """One comparison; returns what ``set_symbols`` changed, or None."""
        if not self.supported:
            return None
        want = self.want()
        if not want or set(want) == set(getattr(self.sync, "symbols", ()) or ()):
            return None
        try:
            self.last = self.sync.set_symbols(want)
            self.error = None
            return self.last
        except Exception as exc:                                        # noqa: BLE001 - keep the old set
            self.error = f"{type(exc).__name__}: {exc}"
            return None

    def start(self) -> "LiveSetKeeper":
        if self.supported and not (self._thread and self._thread.is_alive()):
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="chartlab-liveset")
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.apply()
            self._wake.wait(self.every)
            self._wake.clear()

    def status(self) -> dict:
        return {"supported": self.supported, "symbols": list(getattr(self.sync, "symbols", ()) or ()),
                "last": self.last, "error": self.error}


def initial_set(workspace: Path, held: List[str]) -> Optional[List[str]]:
    """The live set to START priceData's live layer with (``serve --live``): the active watchlist + the symbols of
    the charts in the saved layout + the symbols with an active alert, held by priceData. None = all (nothing saved)."""
    ws = Path(workspace)
    store = WatchlistStore(ws, lambda: held)
    out = list(symbols_of(store.get()[0]))
    try:
        lay = json.loads((ws / "layout.json").read_text(encoding="utf-8")) or {}
        for win in (lay.get("windows") or {}).values():
            out += [c.get("symbol") for c in (win or {}).get("cells") or [] if isinstance(c, dict)]
    except (OSError, ValueError, AttributeError):
        pass
    try:
        al = json.loads((ws / "alerts" / "alerts.json").read_text(encoding="utf-8")) or []
        out += [a.get("symbol") for a in al if isinstance(a, dict) and a.get("status") == "active"]
    except (OSError, ValueError, AttributeError):
        pass
    have = set(held)
    res: List[str] = []
    for s in out:
        s = str(s or "").upper()
        if s in have and s not in res:
            res.append(s)
    return res or None
