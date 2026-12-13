"""Bars, data notes and costs for the ChartLab Workstation, served on demand (``python run.py serve``).

One feed today, ``PriceDataFeed``: FTMO bars and costs from priceData ONLY (owner rule 2026-09-26), the verified-clean
years only unless ``pre_clean`` is asked for (the price-verified FX years, labelled, context only). A better data feed
later implements the same methods (``symbols``, ``bars``, ``bins``, ``notes``, ``costs``) and the server stays as it is.

Every time in and out is true UTC, epoch SECONDS (ints). The display zone (MYT / UTC) is the page's business.

LIVE (``python run.py serve --live``, owner 2026-12-04): with ``live=`` a priceData ``LiveSync`` (priceData's
``price_data/live.py``, the one reader of the running FTMO terminal), every frame gets the live layer's bars after its
clean end (``pricedata.live_extension``: closed M1 as synced; higher timeframes built from M1, complete bars only), and
``forming(symbol, tf)`` folds the bar still forming from that M1 and the terminal's forming minute. The big clean frame
stays cached; only the small live tail is spliced again when ``data/live`` changes. Live bars are for display and
alerts only - never a tested or quoted number.

Timeframes: priceData's native nine (M1 M5 M15 M30 H1 H4 D1 W1 MN) plus MT5's others that it does not store (M2 M3 M4
M6 M10 M12 M20 H2 H3 H6 H8 H12), built from priceData M1 on the FTMO SERVER clock by ``pricedata.aggregate_m1`` - the
same code that builds and checks every page from M1. Each built timeframe divides a day, so its bins sit on server
midnight and never depend on where the loaded history starts.
"""
from __future__ import annotations

import json
import math
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd

from . import pricedata, sources, timeframes

NATIVE = tuple(pricedata.TIMEFRAMES)
BUILT = tuple(pricedata.BUILT_RULES)
ORDER = ("M1", "M2", "M3", "M4", "M5", "M6", "M10", "M12", "M15", "M20", "M30",
         "H1", "H2", "H3", "H4", "H6", "H8", "H12", "D1", "W1", "MN", "MN3", "MN6", "Y1", "Y2", "Y3")
GROUPS = (("Minutes", ORDER[:11]), ("Hours", ORDER[11:18]),
          ("H4 on another broker's day", tuple(timeframes.VARIANT_BASE + "@" + k for k in timeframes.VARIANTS)),
          ("Days", ("D1",)), ("Weeks", ("W1",)),
          ("Months", ("MN", "MN3", "MN6")), ("Years", ("Y1", "Y2", "Y3")))
SECONDS = {**pricedata.PERIOD_SEC, **pricedata.BUILT_SEC, "W1": 7 * 86400, "MN": 31 * 86400}
# Any other timeframe (round 5): typed or searched (M7, H5, D2, W2, MN4, ...), built from priceData's M1 / D1 / W1 / MN
# on the fixed anchors of ``timeframes.py``. A symbol offers a unit when it has that unit's source file.
UNITS_FROM = {"M1": ("M", "H"), "D1": ("D",), "W1": ("W",), "MN": ("MN", "Y")}


def seconds(tf: str) -> int:
    """A timeframe's nominal length in seconds (``SECONDS`` for MT5's own, ``timeframes.seconds`` otherwise; 60 for a
    name that is not a timeframe, as the alert engine's old ``SECONDS.get(tf, 60)``)."""
    try:
        return SECONDS.get(tf) or timeframes.seconds(tf)
    except timeframes.TimeframeError:
        return 60


def is_built(tf: str) -> bool:
    """Not one of priceData's nine native files: folded from a native frame by ChartLab."""
    return tf not in NATIVE
MAX_LIMIT = 100_000                # bars per request (a chart pages in up to this many at once when zoomed out)
MAX_RANGE_M1 = 60 * 24 * 40        # M1 bars per replay request (40 days)
CACHE_BYTES = 1_500_000_000        # frames kept in memory (an M1 frame of 1.8 M bars is ~90 MB)
DISK_CACHE_BYTES = 3_000_000_000   # converted frames kept on disk (``cache_dir``), oldest use evicted first
DISK_CACHE_VERSION = 1             # bump when the conversion (UTC, pre-clean, built bins) changes: old files are ignored
M1_KEEP = 3                        # server-clock M1 frames kept for building (one per symbol)


def _code_key() -> str:
    """A fingerprint of the code that converts priceData files into frames (this file, ``pricedata.py``,
    ``sources.py``): a cached frame made by other code is never used."""
    import hashlib
    h = hashlib.sha256()
    for name in ("feeds.py", "pricedata.py", "sources.py"):
        h.update((Path(__file__).resolve().parent / name).read_bytes())
    return h.hexdigest()[:16]


CODE_KEY = _code_key()


def _sec(ts) -> int:
    """A UTC instant -> epoch seconds. Never ``pd.Timestamp(int)``: that reads NANOSECONDS."""
    return int(pd.Timestamp(ts).value // 1_000_000_000)


def _ts(sec) -> pd.Timestamp:
    return pd.Timestamp(int(sec), unit="s")


BIN_KEYS = ("t", "o", "h", "l", "c", "v")


def pack_binary(out: dict) -> bytes:
    """A bars answer as bytes for the page (``&fmt=bin``, round 5): a uint32 (little-endian) header length, a JSON
    header (every field but the arrays, plus ``arrays: [[name, n], ...]``), spaces to an 8-byte boundary, then each
    array as little-endian float64. Exact: prices are the same doubles as in the frame, times are integers far below
    2**53. ``core.js decodeBin`` reads it back. 100,000 bars: about 1 ms against ~140 ms for JSON (measured)."""
    import struct
    head, arrays = {}, []
    for k, v in out.items():
        if k in BIN_KEYS:
            arrays.append((k, np.ascontiguousarray(v, dtype="<f8")))
        elif k == "bins" and isinstance(v, dict):
            for tf, arr in v.items():
                arrays.append(("bins." + tf, np.ascontiguousarray(arr, dtype="<f8")))
        else:
            head[k] = v
    head["arrays"] = [[name, int(len(a))] for name, a in arrays]
    hb = json.dumps(head, separators=(",", ":"), allow_nan=False).encode("utf-8")
    hb += b" " * ((-(4 + len(hb))) % 8)
    return b"".join([struct.pack("<I", len(hb)), hb] + [a.tobytes() for _, a in arrays])


class FeedError(ValueError):
    """A request the feed refuses (unknown symbol / timeframe, bad window): the message says why."""


class _Frame:
    __slots__ = ("t", "o", "h", "l", "c", "v", "pre_clean_until", "nbytes", "stamp", "notes", "live_from")

    def __init__(self, df: pd.DataFrame | None, stamp):
        if df is not None:
            self.t = (df.index.asi8 // 1_000_000_000).astype(np.int64)
            self.o, self.h, self.l, self.c = (df[k].to_numpy(np.float64) for k in ("Open", "High", "Low", "Close"))
            self.v = df["Volume"].to_numpy(np.float64) if "Volume" in df.columns else np.zeros(len(df))
            until = df.attrs.get("pre_clean_until")
            self.pre_clean_until = _sec(until) if until is not None else None
            self.nbytes = sum(a.nbytes for a in (self.t, self.o, self.h, self.l, self.c, self.v))
        self.stamp = stamp
        self.notes = None
        self.live_from = None                   # UTC seconds of the first live bar (None: clean bars only)

    # ---- the disk cache (round 5): the converted arrays, so a symbol's first chart skips parquet + UTC conversion
    def save(self, path: Path, stamp_key) -> None:
        """Write the arrays and what they were built from, atomically (a half-written file is never read)."""
        meta = json.dumps({"v": DISK_CACHE_VERSION, "stamp": stamp_key, "pre_clean_until": self.pre_clean_until,
                           "n": int(len(self.t))})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
        with open(tmp, "wb") as fh:
            np.savez(fh, meta=np.array(meta), t=self.t, o=self.o, h=self.h, l=self.l, c=self.c, v=self.v)
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path, stamp_key, stamp) -> "_Frame | None":
        """The cached frame when it was built from exactly these source files (paths, mtimes, sizes) by this cache
        version, and passes the checks a fresh load passes (times strictly rising, equal lengths, finite prices,
        high >= low); None otherwise (the caller rebuilds and overwrites it)."""
        try:
            # the file is opened here, not by np.load: np.load left its handle open when the zip was damaged
            with open(path, "rb") as fh, np.load(fh, allow_pickle=False) as z:
                meta = json.loads(str(z["meta"]))
                if meta.get("v") != DISK_CACHE_VERSION or meta.get("stamp") != stamp_key:
                    return None
                fr = cls(None, stamp)
                fr.t, fr.o, fr.h, fr.l, fr.c, fr.v = (z[k] for k in ("t", "o", "h", "l", "c", "v"))
        except Exception:                               # noqa: BLE001 - a damaged cache file (BadZipFile, ...) = rebuild
            return None
        n = len(fr.t)
        if n != meta.get("n") or any(len(a) != n for a in (fr.o, fr.h, fr.l, fr.c, fr.v)) or fr.t.dtype != np.int64:
            return None
        if n and (np.any(np.diff(fr.t) <= 0) or not np.isfinite(fr.c).all() or np.any(fr.h < fr.l)):
            return None
        fr.pre_clean_until = meta.get("pre_clean_until")
        fr.nbytes = sum(a.nbytes for a in (fr.t, fr.o, fr.h, fr.l, fr.c, fr.v))
        return fr

    def extended(self, ext: pd.DataFrame) -> "_Frame":
        """A new frame: these bars followed by ``ext`` (UTC index, bars after the last one here)."""
        fr = object.__new__(_Frame)
        t = (ext.index.asi8 // 1_000_000_000).astype(np.int64)
        fr.t = np.concatenate([self.t, t])
        fr.o, fr.h, fr.l, fr.c = (np.concatenate([a, ext[k].to_numpy(np.float64)]) for a, k in
                                  ((self.o, "Open"), (self.h, "High"), (self.l, "Low"), (self.c, "Close")))
        vol = ext["Volume"].to_numpy(np.float64) if "Volume" in ext.columns else np.zeros(len(ext))
        fr.v = np.concatenate([self.v, vol])
        fr.pre_clean_until, fr.stamp, fr.notes = self.pre_clean_until, self.stamp, None
        fr.nbytes = sum(a.nbytes for a in (fr.t, fr.o, fr.h, fr.l, fr.c, fr.v))
        fr.live_from = int(t[0]) if len(t) else None
        return fr


class PriceDataFeed:
    """priceData bars on demand, cached in memory and re-read when priceData's files change."""

    complete_frames = True     # every frame holds complete bars only (priceData's cutoff, complete_until, live extension)

    def __init__(self, root: str | Path | None = None, cache_bytes: int = CACHE_BYTES, live=None,
                 cache_dir: str | Path | None = None, disk_cache_bytes: int = DISK_CACHE_BYTES):
        self.root = Path(root) if root else pricedata.DEFAULT_ROOT
        self.cache_bytes = cache_bytes
        self._frames: OrderedDict = OrderedDict()
        self._m1: OrderedDict = OrderedDict()         # (symbol, pre_clean) -> (stamp, server-clock M1), for building
        self.cache_dir = Path(cache_dir) if cache_dir else None     # converted frames on disk (None: memory only)
        self.disk_cache_bytes = disk_cache_bytes
        self.disk_hits = self.disk_misses = 0
        self._weekend: dict = {}
        self._lock = threading.RLock()
        self._symbols, self._symbols_stamp = None, None
        self.live = live                              # a priceData LiveSync, or None (clean bars only)
        self._ext: dict = {}                          # (symbol, tf, pre_clean) -> ((base stamp, live stamp), frame)
        self._klocks: dict = {}                       # build locks per frame (round 7): see ``_key_lock``

    @property
    def name(self) -> str:
        return "priceData (FTMO, BID)" + (" + live layer (FTMO terminal)" if self.live is not None else "")

    # ---------------------------------------------------------------- catalogue
    def _path(self, symbol: str, tf: str) -> Path:
        return pricedata.parquet_path(symbol, tf, self.root)

    def _manifest_stamp(self):
        try:
            st = (Path(self.root) / "data" / "clean" / "manifest.json").stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def symbols(self) -> list:
        """Every symbol priceData lists, with its digits, pip, clean dates and timeframes. Kept until priceData's
        manifest changes (round 5 Phase 5: a symbol priceData's add job adds shows up without a restart; one stat a
        call). ``costs_pending``: priceData holds its bars but no FTMO cost model yet (its geometry comes from the
        spec priceData probed)."""
        stamp = self._manifest_stamp()
        if self._symbols is not None and self._symbols_stamp == stamp:
            return self._symbols
        out = []
        entries = pricedata.manifest(self.root).get("symbols") or {}       # one parse for the whole catalogue
        for sym, info in entries.items():
            geo = pricedata.geometry(sym, self.root)
            native = [tf for tf in NATIVE if self._path(sym, tf).exists()]
            units = sorted({u for src, us in UNITS_FROM.items() if src in native for u in us}, key=timeframes.UNITS.index)
            built = [tf for tf in ORDER if tf not in NATIVE and timeframes.split(tf)[0] in units]
            info = info or {}
            cf, pcf = pricedata.clean_from(sym, self.root, info=info), pricedata.pre_clean_from(sym, self.root, info=info)
            out.append({"symbol": sym, "digits": geo["digits"], "pip": geo["pip"], "point": geo["point"],
                        "costs_pending": geo["costs_pending"],
                        "clean_from": _sec(pricedata.server_to_utc(cf)) if cf is not None else None,
                        "pre_clean_from": _sec(pricedata.server_to_utc(pcf)) if pcf is not None else None,
                        "timeframes": [tf for tf in ORDER if tf in native or tf in built],
                        "built": built, "units": units})
        self._symbols, self._symbols_stamp = out, stamp
        return out

    def symbol_info(self, symbol: str) -> dict:
        sym = str(symbol or "").upper()
        for s in self.symbols():
            if s["symbol"] == sym:
                return s
        raise FeedError(f"unknown symbol {symbol!r}; priceData has {', '.join(s['symbol'] for s in self.symbols())}")

    def _check(self, symbol: str, tf: str) -> tuple:
        """(symbol, canonical timeframe): one of the symbol's listed timeframes, or any timeframe of a unit it has a
        source file for (``M7``, ``D2``, ``MN4``; ``M60`` is read as ``H1``)."""
        info = self.symbol_info(symbol)
        raw = str(tf or "").upper()
        if raw in info["timeframes"]:
            return info["symbol"], raw
        try:
            tf = timeframes.canonical(raw)
        except timeframes.TimeframeError as exc:
            raise FeedError(f"{info['symbol']}: {exc}") from None
        if tf in info["timeframes"] or timeframes.split(tf)[0] in info.get("units", ()):
            return info["symbol"], tf
        raise FeedError(f"{info['symbol']} has no timeframe {raw!r}; it has {', '.join(info['timeframes'])} and any "
                        f"{'/'.join(info.get('units', ()))} multiple")

    def weekends(self, symbol: str) -> bool:
        """Whether ``symbol`` trades at weekends (its D1 holds Saturday / Sunday bars; BTCUSD): N-day bars then
        count calendar days, not Monday to Friday. Read once from the D1 file's index."""
        hit = self._weekend.get(symbol)
        if hit is None:
            p = self._path(symbol, "D1")
            ix = pd.read_parquet(p, columns=[]).index if p.exists() else pd.DatetimeIndex([])
            hit = self._weekend[symbol] = bool(int((pd.DatetimeIndex(ix).dayofweek >= 5).sum()) > 10)
        return hit

    # ---------------------------------------------------------------- bins on the server clock (alerts, round 5 Phase 6)
    def bin_open(self, symbol: str, tf: str, t):
        """UTC open of the ``tf`` bar (FTMO server-clock bins, the frames' own) that holds UTC time(s) ``t``: an int for
        an int, an int64 array for an array. A bar-close alert made at ``t`` is first judged on that bar."""
        symbol, tf = self._check(symbol, tf)
        arr = np.atleast_1d(np.asarray(t, dtype=np.int64)) // 60 * 60          # every bin starts on a minute
        server = sources.utc_to_ftmo_server(pd.DatetimeIndex(pd.to_datetime(arr, unit="s")))
        out = np.asarray(self._bin_open(pd.DatetimeIndex(server), tf, True, self.weekends(symbol)), dtype=np.int64)
        return out if np.ndim(t) else int(out[0])

    def bar_end(self, symbol: str, tf: str, t):
        """UTC end of the ``tf`` bar opening at UTC time(s) ``t`` (``pricedata.bin_end`` on the server clock: W1 = 7
        days, MN = the next month's 1st, any other timeframe its true bin end, incl. a day's shorter last bar)."""
        symbol, tf = self._check(symbol, tf)
        arr = np.atleast_1d(np.asarray(t, dtype=np.int64))
        clk = timeframes.variant(tf)[1]
        if clk is not None:              # an H4 variant: on UTC itself (exact where FTMO's server clock repeats an hour)
            ends = pricedata.clocks_module().utc_ends(pd.DatetimeIndex(pd.to_datetime(arr, unit="s")),
                                                      timeframes.VARIANT_BASE, timeframes.VARIANTS[clk][0])
            out = (ends.asi8 // 1_000_000_000).astype(np.int64)
            return out if np.ndim(t) else int(out[0])
        server = sources.utc_to_ftmo_server(pd.DatetimeIndex(pd.to_datetime(arr, unit="s")))
        wk = self.weekends(symbol)
        ends = pd.DatetimeIndex([pricedata.bin_end(x, tf, wk) for x in server])
        out = (pd.DatetimeIndex(sources.ftmo_server_to_utc(ends)).asi8 // 1_000_000_000).astype(np.int64)
        return out if np.ndim(t) else int(out[0])

    # ---------------------------------------------------------------- frames
    def _stamp(self, symbol: str, tf: str):
        """What the cached frame was built from: the source file(s) and their modification times."""
        src = timeframes.source(tf) if is_built(tf) else tf
        paths = [self._path(symbol, src)]
        if is_built(tf):           # complete_until reads the native files' last bars too
            paths += [self._path(symbol, t) for t in NATIVE[1:]]
        return tuple((str(p), p.stat().st_mtime_ns) for p in paths if p.exists())

    def _key_lock(self, key) -> threading.Lock:
        """The lock that builds ONE frame (round 7). ``self._lock`` only guards the dictionaries, so a frame being read
        from parquet or extended with the live tail no longer holds up a request for another, already cached frame
        (the push stream's quotes, another chart, the alert engine). Two requests for the same frame still build it
        once: the second waits on this lock and then finds it cached."""
        with self._lock:
            lk = self._klocks.get(key)
            if lk is None:
                lk = self._klocks[key] = threading.Lock()
            return lk

    def frame(self, symbol: str, tf: str, pre_clean: bool = False) -> _Frame:
        """The clean frame (cached), with the live layer's bars after it when the feed is live."""
        base = self._base_frame(symbol, tf, pre_clean)
        if self.live is None or not len(base.t):
            return base
        symbol, tf = self._check(symbol, tf)
        key = (symbol, tf, bool(pre_clean))
        lp = pricedata.live_module(self.root).live_path(self.root, symbol)
        stamp = (base.stamp, lp.stat().st_mtime_ns if lp.exists() else 0)
        with self._lock:
            hit = self._ext.get(key)
            if hit is not None and hit[0] == stamp:
                return hit[1]
        with self._key_lock(("ext",) + key):
            with self._lock:                                # built by another thread while this one waited
                hit = self._ext.get(key)
                if hit is not None and hit[0] == stamp:
                    return hit[1]
            after = sources.utc_to_ftmo_server(pd.DatetimeIndex([_ts(base.t[-1])]))[0]
            m1 = (self._m1_server_frame(symbol, False)
                  if (stamp[1] and is_built(tf) and timeframes.source(tf) == "M1") else None)
            ext = (pricedata.live_extension(symbol, tf, after, self.root, clean_m1=m1, weekends=self.weekends(symbol))
                   if stamp[1] else None)
            if ext is None or ext.empty:
                fr = base
            else:
                ext = ext.copy()
                ext.index = pd.DatetimeIndex(pricedata.label_utc(ext.index, tf), name=ext.index.name)
                ext = ext[ext.index > _ts(base.t[-1])]
                fr = base.extended(ext) if len(ext) else base
            with self._lock:
                self._ext[key] = (stamp, fr)
            return fr

    def _base_frame(self, symbol: str, tf: str, pre_clean: bool = False) -> _Frame:
        symbol, tf = self._check(symbol, tf)
        key = (symbol, tf, bool(pre_clean))
        stamp = self._stamp(symbol, tf)
        with self._lock:
            fr = self._frames.get(key)
            if fr is not None and fr.stamp == stamp:
                self._frames.move_to_end(key)
                return fr
        with self._key_lock(("base",) + key):
            with self._lock:                                # built by another thread while this one waited
                fr = self._frames.get(key)
                if fr is not None and fr.stamp == stamp:
                    self._frames.move_to_end(key)
                    return fr
            fr = self._disk_get(key, stamp)
            if fr is None:
                df = self._load(symbol, tf, bool(pre_clean))
                fr = _Frame(df, stamp)
                self._disk_put(key, stamp, fr)
            with self._lock:
                self._frames[key] = fr
                self._frames.move_to_end(key)
                total = sum(f.nbytes for f in self._frames.values())
                while total > self.cache_bytes and len(self._frames) > 1:
                    _, old = self._frames.popitem(last=False)
                    total -= old.nbytes
            return fr

    def _load(self, symbol: str, tf: str, pre_clean: bool) -> pd.DataFrame:
        if tf in NATIVE:
            return pricedata.load_frame(symbol, tf, root=self.root, clock="utc", pre_clean=pre_clean)
        src_tf = timeframes.source(tf)
        src = (self._m1_server_frame(symbol, pre_clean) if src_tf == "M1" else
               pricedata.load_frame(symbol, src_tf, root=self.root, clock="server", pre_clean=pre_clean))
        if src_tf == "M1":
            m1_last = src.index[-1]
        else:                                          # the last M1 minute, from the file's index only
            p1 = self._path(symbol, "M1")
            m1_last = pd.read_parquet(p1, columns=[]).index[-1] if p1.exists() else src.index[0]
        until = pricedata.complete_until(symbol, m1_last, self.root)
        info = pricedata.manifest(self.root).get("symbols", {}).get(symbol) or {}
        cover = (pricedata.pre_clean_from(symbol, self.root, info=info) if pre_clean else None) or             pricedata.clean_from(symbol, self.root, info=info)
        df = pricedata._m1_build(src, tf, None, None, "utc", until=until, weekends=self.weekends(symbol),
                                 covered_from=cover)
        if df.empty:
            raise FeedError(f"{symbol} {tf}: no complete bar yet in priceData's clean data")
        loaded = src.attrs.get("pre_clean_rows")
        return pricedata._tag_pre_clean(df, symbol, "utc", loaded, self.root)

    def _m1_server_frame(self, symbol: str, pre_clean: bool) -> pd.DataFrame:
        """Server-clock M1 for building, kept for the last ``M1_KEEP`` symbols (one symbol thrashed when a layout
        showed two symbols on built timeframes)."""
        key = (symbol, pre_clean)
        stamp = self._stamp(symbol, "M1")
        with self._lock:
            hit = self._m1.get(key)
            if hit is not None and hit[0] == stamp:
                self._m1.move_to_end(key)
                return hit[1]
        with self._key_lock(("m1",) + key):
            with self._lock:
                hit = self._m1.get(key)
                if hit is not None and hit[0] == stamp:
                    self._m1.move_to_end(key)
                    return hit[1]
            m1 = pricedata.load_frame(symbol, "M1", root=self.root, clock="server", pre_clean=pre_clean)
            with self._lock:
                self._m1[key] = (stamp, m1)
                self._m1.move_to_end(key)
                while len(self._m1) > M1_KEEP:
                    self._m1.popitem(last=False)
            return m1

    # ---------------------------------------------------------------- disk cache
    def _disk_path(self, key) -> Path:
        symbol, tf, pre = key
        return self.cache_dir / f"{symbol}_{tf}_{'pre' if pre else 'clean'}.npz"

    def _stamp_key(self, stamp, key) -> list:
        """The stamp as the cache stores it: each source file's name, modification time and SIZE (a rewrite inside
        one clock tick still changes the size or the next refresh's mtime), plus the manifest's (clean_from,
        pre-clean years), the pre-clean file when it is used, and the conversion code's fingerprint."""
        symbol, tf, pre = key
        man = self.root / "data" / "clean" / "manifest.json"
        files = [str(p) for p, _ in stamp] + [str(man)]
        if pre:
            src = timeframes.source(tf) if is_built(tf) else tf
            files.append(str(self.root / "data" / "pre_clean" / symbol / f"{symbol}_{src}.parquet"))
        out = [["code", CODE_KEY, 0]]
        for f in files:
            try:
                st = Path(f).stat()
                out.append([f, st.st_mtime_ns, st.st_size])
            except FileNotFoundError:
                out.append([f, 0, 0])
        return out

    def _disk_get(self, key, stamp):
        if self.cache_dir is None:
            return None
        p = self._disk_path(key)
        if not p.exists():
            self.disk_misses += 1
            return None
        fr = _Frame.load(p, self._stamp_key(stamp, key), stamp)
        if fr is None:
            self.disk_misses += 1
            return None
        self.disk_hits += 1
        try:
            p.touch()                                   # recently used: evicted last
        except OSError:
            pass
        return fr

    def _disk_put(self, key, stamp, fr: _Frame) -> None:
        if self.cache_dir is None:
            return
        try:
            fr.save(self._disk_path(key), self._stamp_key(stamp, key))
            files = sorted(self.cache_dir.glob("*.npz"), key=lambda q: q.stat().st_mtime)
            total = sum(q.stat().st_size for q in files)
            while total > self.disk_cache_bytes and len(files) > 1:
                old = files.pop(0)
                total -= old.stat().st_size
                old.unlink(missing_ok=True)
        except OSError:                                 # a full disk or a locked file: memory only, never an error
            pass

    # ---------------------------------------------------------------- requests
    @staticmethod
    def _pack(fr: _Frame, a: int, b: int, raw: bool = False) -> dict:
        """Bars a..b as lists (JSON), or with ``raw`` as numpy views (``pack_binary``)."""
        cols = {"t": fr.t[a:b], "o": fr.o[a:b], "h": fr.h[a:b], "l": fr.l[a:b], "c": fr.c[a:b], "v": fr.v[a:b]}
        return cols if raw else {k: v.tolist() for k, v in cols.items()}

    def bars(self, symbol: str, tf: str, *, before=None, after=None, limit: int = 3000,
             pre_clean: bool = False, raw: bool = False) -> dict:
        """``limit`` bars: those opening before ``before`` (UTC seconds; default: the latest bars), or with ``after``
        the first ones opening at or after it.

        ``more`` = older bars exist, ``newer`` = later bars exist; ``first`` / ``last`` are the frame's own ends.
        """
        symbol, tf = self._check(symbol, tf)
        limit = int(limit)
        if not 1 <= limit <= MAX_LIMIT:
            raise FeedError(f"limit must be 1..{MAX_LIMIT}, got {limit}")
        if before is not None and after is not None:
            raise FeedError("give 'before' or 'after', not both")
        rev = self.live_rev(symbol)                   # read BEFORE the frame: a later change moves it past this
        fr = self.frame(symbol, tf, pre_clean)
        if after is not None:
            a = int(np.searchsorted(fr.t, int(after), side="left"))
            b = min(len(fr.t), a + limit)
        else:
            b = len(fr.t) if before is None else int(np.searchsorted(fr.t, int(before), side="left"))
            a = max(0, b - limit)
        out = {"symbol": symbol, "tf": tf, "more": a > 0, "newer": b < len(fr.t), "count": int(b - a),
               "total": int(len(fr.t)), "start": int(a),
               "first": int(fr.t[0]) if len(fr.t) else None, "last": int(fr.t[-1]) if len(fr.t) else None,
               "pre_clean_until": fr.pre_clean_until, "built": is_built(tf),
               "source": timeframes.source(tf) if is_built(tf) else tf}
        if rev is not None:
            out["rev"] = rev
        out.update(self._pack(fr, a, b, raw))
        return out

    def range(self, symbol: str, tf: str, start, end, *, pre_clean: bool = False, max_bars: int = MAX_LIMIT,
              raw: bool = False) -> dict:
        """Bars opening in [start, end) (UTC seconds)."""
        symbol, tf = self._check(symbol, tf)
        fr = self.frame(symbol, tf, pre_clean)
        a = int(np.searchsorted(fr.t, int(start), side="left"))
        b = int(np.searchsorted(fr.t, int(end), side="left"))
        if b - a > max_bars:
            raise FeedError(f"{symbol} {tf}: {b - a:,} bars in that window; at most {max_bars:,} per request")
        out = {"symbol": symbol, "tf": tf, "count": b - a, "pre_clean_until": fr.pre_clean_until}
        out.update(self._pack(fr, a, b, raw))
        return out

    def bins(self, symbol: str, tfs, start, end, *, pre_clean: bool = False, raw: bool = False) -> dict:
        """For replay: the M1 bars opening in [start, end) and, per timeframe, the UTC open of the bar each falls in.

        The bins are cut on the FTMO server clock as ``pricedata.aggregate_m1`` cuts them, so folding these M1 bars by
        bin rebuilds every timeframe's bars - the page builds the bar still forming at its replay time this way.
        """
        symbol, _ = self._check(symbol, "M1")
        tfs = [self._check(symbol, tf)[1] for tf in tfs]
        m1 = self.range(symbol, "M1", start, end, pre_clean=pre_clean, max_bars=MAX_RANGE_M1, raw=raw)
        utc = pd.DatetimeIndex(pd.to_datetime(np.asarray(m1["t"], dtype=np.int64), unit="s"))
        server = sources.utc_to_ftmo_server(utc)
        wk = self.weekends(symbol)
        m1["bins"] = {tf: self._bin_open(server, tf, raw, wk) for tf in tfs}
        m1["heads"] = self._heads(symbol, m1["t"], m1["bins"], pre_clean)
        return m1

    def _heads(self, symbol: str, t, bins: dict, pre_clean: bool) -> dict:
        """Per timeframe, the part of the bin holding the first M1 sent that lies BEFORE it ({t, o, h, l, v}), when that
        bin began earlier: the page folds the forming bar from it, so a quarter or a year in replay is the whole bar,
        not the 33 days of M1 a replay buffer holds (round 5). From the M1 frame (+ live), the same bars as the fold."""
        if not len(t):
            return {}
        first, out, fr = int(t[0]), {}, None
        for tf, b in bins.items():
            if not len(b) or int(b[0]) >= first:
                continue
            fr = fr or self.frame(symbol, "M1", pre_clean)
            a, z = int(np.searchsorted(fr.t, int(b[0]), side="left")), int(np.searchsorted(fr.t, first, side="left"))
            if z > a:
                out[tf] = {"t": int(b[0]), "o": float(fr.o[a]), "h": float(fr.h[a:z].max()),
                           "l": float(fr.l[a:z].min()), "v": float(fr.v[a:z].sum())}
        return out

    @staticmethod
    def _bin_open(server: pd.DatetimeIndex, tf: str, raw: bool = False, weekends: bool = False):
        """UTC epoch seconds of the ``tf`` bin (server clock) that holds each server-clock M1 open (any timeframe:
        ``timeframes.labels`` on the same fixed anchors the frames are built on)."""
        if not len(server):
            return np.zeros(0, dtype=np.int64) if raw else []
        if tf == "M1":
            lab = server
        elif tf == "MN":
            lab = server.to_period("M").to_timestamp()
        elif tf == "W1":                       # MT5 W1 opens on Sunday 00:00 server (pandas W-SUN, closed left)
            day = server.normalize()
            lab = day - pd.to_timedelta((day.dayofweek + 1) % 7, unit="D")
        elif tf in SECONDS:
            lab = server.floor(f"{SECONDS[tf]}s")   # every intraday rule divides a day: server midnight grid
        else:
            lab = timeframes.labels(server, tf, weekends)
        utc = pricedata.label_utc(pd.DatetimeIndex(lab), tf)
        sec = pd.DatetimeIndex(utc).asi8 // 1_000_000_000
        return sec if raw else sec.tolist()

    def notes(self, symbol: str, tf: str, *, pre_clean: bool = False, check: bool = True) -> list:
        """The data notes for one chart: priceData's verdict and ChartLab's own M1 check of the whole frame (+ the
        live layer, when the feed is live)."""
        symbol, tf = self._check(symbol, tf)
        out = self._clean_notes(symbol, tf, pre_clean=pre_clean, check=check)
        if self.live is not None:
            fr = self.frame(symbol, tf, pre_clean)
            st = self.live_status() or {}
            when = (pd.Timestamp(fr.live_from, unit="s").strftime("%Y-%m-%d %H:%M UTC") if fr.live_from is not None
                    else "-")
            out = out + [{"level": "warn", "text": (
                f"{symbol} {tf}: LIVE layer from {when} - the FTMO terminal's closed bars after priceData's last "
                f"refresh, integrity-checked by priceData (state: {st.get('state', '?')}, integrity "
                f"{st.get('integrity', '?')}), handed over to the verified data by the next refresh. Display and "
                "alerts only, never a tested or quoted number.")}]
        return out

    def _clean_notes(self, symbol: str, tf: str, *, pre_clean: bool = False, check: bool = True) -> list:
        fr = self._base_frame(symbol, tf, pre_clean)
        if fr.notes is not None and (fr.notes[0] or not check):
            return fr.notes[1]
        key = (symbol, tf, bool(pre_clean))
        got = self._notes_get(key, fr.stamp, check)          # round 7: the check (0.6-1.4 s) is kept on disk
        if got is not None:
            fr.notes = got
            return got[1]
        notes = []
        if fr.pre_clean_until is not None and len(fr.t) and fr.t[0] < fr.pre_clean_until:
            notes.append({"level": "warn", "text": pricedata.pre_clean_text(symbol, _ts(fr.pre_clean_until))})
        if is_built(tf):
            src = timeframes.source(tf)
            notes.append({"level": "info", "text": f"{symbol} {tf} ({timeframes.label(tf)}): built from priceData "
                                                   f"{src} on the FTMO server clock (fixed bin anchors), then "
                                                   "converted to UTC"})
        elif tf == "M1":
            notes.append({"level": "info", "text": f"{symbol} M1: priceData's verified-clean M1, the reference every "
                                                   "other timeframe is checked against"})
        else:
            status = pricedata.verification_status(symbol, [tf], self.root)
            check_lines, checked = [], []
            if check:                          # ChartLab's own check: the whole native frame against M1
                df = pricedata.load_frame(symbol, tf, root=self.root, clock="utc", pre_clean=pre_clean)
                res = pricedata.check_vs_m1(symbol, {tf: df}, root=self.root, pre_clean=pre_clean)
                check_lines = pricedata.describe_check(symbol, pricedata.covered_by_pricedata(res, status))
                checked = [t for t, r in res.items() if r["status"] != "unverified"]
            # page_notes adds priceData's own verdict (describe_verification) in front of the check's lines
            notes += pricedata.page_notes(symbol, [tf], status=status, check_lines=check_lines, checked=checked)
        fr.notes = (check, notes)
        self._notes_put(key, fr.stamp, check, notes)
        return notes

    # ---------------------------------------------------------------- data notes on disk (round 7)
    def _notes_path(self, key) -> Path:
        symbol, tf, pre = key
        return self.cache_dir / f"{symbol}_{tf}_{'pre' if pre else 'clean'}.notes.json"

    def _notes_key(self, key, stamp) -> list:
        """What the notes were made from: the frame's files and the manifest (``_stamp_key``: priceData's verdict
        lives in the manifest) and the M1 file the check compares with."""
        out = self._stamp_key(stamp, key)
        m1 = self._path(key[0], "M1")
        try:
            st = m1.stat()
            out.append([str(m1), st.st_mtime_ns, st.st_size])
        except FileNotFoundError:
            out.append([str(m1), 0, 0])
        return out

    def _notes_get(self, key, stamp, check: bool):
        """``(checked, notes)`` from the disk when they were made from exactly these files (and checked, when a check
        is asked for), else None."""
        if self.cache_dir is None:
            return None
        try:
            doc = json.loads(self._notes_path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("key") != self._notes_key(key, stamp) or (check and not doc.get("check")):
            return None
        return (bool(doc.get("check")), list(doc.get("notes") or []))

    def _notes_put(self, key, stamp, check: bool, notes: list) -> None:
        if self.cache_dir is None:
            return
        p = self._notes_path(key)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"key": self._notes_key(key, stamp), "check": bool(check), "notes": notes}),
                           encoding="utf-8")
            tmp.replace(p)
        except OSError:                                 # memory only, never an error
            pass

    def costs(self, symbol: str, price=None) -> dict:
        """priceData's cost model for ``symbol`` and its all-in round-trip cost in pips at ``price``."""
        info = self.symbol_info(symbol)
        sym = info["symbol"]
        pkg = pricedata.package(self.root)
        try:
            cm = pricedata.cost_model(sym, self.root)
        except pricedata.CostsPending as exc:          # priceData added it; its costs wait for review: quote none
            return {"symbol": sym, "pending": True, "why": str(exc), "pip": info.get("pip"),
                    "point": info.get("point"), "source": "priceData COST_MODELS (docs/COSTS.md): not adopted yet"}
        px = float(price) if price not in (None, "") else None
        if px is not None and not (math.isfinite(px) and px > 0):
            raise FeedError(f"price must be a positive number, got {price!r}")
        # Commission in pips is a straight line in the price for every symbol kind (constant for USD-quoted FX and
        # crosses, proportional for metals / BTC and USD-based pairs), so two points give it exactly: [a, b].
        ref = float(cm.get("ref_price") or 1.0)
        c1, c2 = pkg.commission_pips(sym, ref), pkg.commission_pips(sym, 2 * ref)
        slope = (c2 - c1) / ref
        return {"symbol": sym, "price": px if px is not None else cm.get("ref_price"),
                "commission_line": [c1 - slope * ref, slope],
                "pip": cm.get("pip"), "point": cm.get("point"), "spread_pip": cm.get("spread_pip"),
                "commission_pip": pkg.commission_pips(sym, px),
                "slippage_pip_per_fill": cm.get("slippage_pip_per_fill", 0.0),
                "all_in_pips": {str(k): pkg.all_in_pips(sym, px, k) for k in (0, 1, 2)},
                "source": "priceData COST_MODELS (docs/COSTS.md)"}

    # ---------------------------------------------------------------- live
    def live_rev(self, symbol: str) -> int | None:
        """The live layer's change counter for ``symbol`` (priceData ``LiveSync.rev``): it moves when bars change other
        than by an append - minutes a reopened terminal downloaded late and the repair inserted, a revised bar. A page
        that sees it move reloads that chart. None when not live."""
        if self.live is None or not hasattr(self.live, "rev"):
            return None
        return int(self.live.rev(symbol))

    def live_changes(self, after: int = 0) -> tuple:
        """(latest seq, the live layer's changes after ``after`` that are not appends), times in UTC seconds:
        ``{seq, symbol, kind insert / revise / remove, times}``. (0, []) when not live."""
        if self.live is None or not hasattr(self.live, "changes_after"):
            return 0, []
        seq, changes = self.live.changes_after(int(after))
        out = []
        for c in changes:
            server = pd.DatetimeIndex(pd.to_datetime(np.asarray(c["times"], dtype="int64"), unit="s"))
            utc = pd.DatetimeIndex(sources.ftmo_server_to_utc(server))
            out.append(dict(c, times=[int(x) for x in utc.asi8 // 10**9]))
        return int(seq), out

    def live_status(self) -> dict | None:
        """The live layer's status (state live / down / stale / paused / stopped, integrity, server time), None when not
        live. ``paused``: a priceData job runs its own MT5 sessions (``job``; ``terminal_open`` false, keep it closed)."""
        if self.live is None:
            return None
        st = dict(self.live.status)
        st["terminal"] = dict(getattr(self.live.term, "info", {}) or {})
        return st

    def tick(self, symbol: str) -> dict | None:
        """The terminal's newest bid / ask for ``symbol`` (``t`` = UTC seconds), None when not live."""
        if self.live is None:
            return None
        sym = self.symbol_info(symbol)["symbol"]
        tk = self.live.tick(sym)
        if not tk:
            return None
        t = sources.ftmo_server_to_utc(pd.DatetimeIndex([pd.Timestamp(tk["time"], unit="s")]))[0]
        return {"t": _sec(t), "bid": tk["bid"], "ask": tk["ask"]}

    def forming(self, symbol: str, tf: str) -> dict | None:
        """The ``tf`` bar still forming: the frame's complete M1 bars in its bin folded with the terminal's forming
        minute (open of the first, highest high, lowest low, the forming close, summed volume). UTC seconds; None when
        the feed is not live or nothing is forming."""
        if self.live is None:
            return None
        symbol, tf = self._check(symbol, tf)
        f = self.live.forming_bar(symbol)
        if not f:
            return None
        server = pd.DatetimeIndex([pd.Timestamp(int(f["time"]), unit="s")])
        m1_t = _sec(sources.ftmo_server_to_utc(server)[0])
        bin_t = int(self._bin_open(server, tf, False, self.weekends(symbol))[0])
        o, h, l, c, v = f["open"], f["high"], f["low"], f["close"], float(f.get("volume") or 0)
        if tf != "M1":
            m1 = self.frame(symbol, "M1")
            a, b = int(np.searchsorted(m1.t, bin_t, side="left")), int(np.searchsorted(m1.t, m1_t, side="left"))
            if b > a:
                o, h, l = float(m1.o[a]), max(h, float(m1.h[a:b].max())), min(l, float(m1.l[a:b].min()))
                v += float(m1.v[a:b].sum())
        out = {"t": bin_t, "o": o, "h": h, "l": l, "c": c, "v": v, "m1_t": m1_t}
        if tf == "M1" and f.get("prev_time") is not None:      # the closed bar before it, as the sync knew it
            out["prev_t"] = _sec(sources.ftmo_server_to_utc(pd.DatetimeIndex([pd.Timestamp(int(f["prev_time"]),
                                                                                           unit="s")]))[0])
            out["prev_c"] = float(f["prev_close"])
        return out

    def quotes(self, symbols=None) -> dict:
        """The watchlist: per symbol ``{c, p, t, live}`` = the last price against the close of the complete D1 bar
        before it. Live: ``c`` = the forming minute's close (BID) and ``p`` = the last complete D1 close before that
        minute's day, plus the terminal's newest ``bid`` / ``ask`` and ``sp`` = their spread in pips (display only,
        never a cost: costs come from priceData's cost models); otherwise (or nothing forming) the last two complete
        D1 closes. Reads only the D1 frames. A symbol priceData does not hold is left out."""
        out = {}
        held = {x["symbol"]: x for x in self.symbols()}
        for s in symbols or list(held):
            s = str(s).upper()
            if s not in held:
                continue
            try:
                d1 = self.frame(s, "D1")
            except (KeyError, ValueError, FileNotFoundError):
                continue
            f = self.live.forming_bar(s) if self.live is not None else None
            if f:
                server = pd.DatetimeIndex([pd.Timestamp(int(f["time"]), unit="s")])
                day = int(self._bin_open(server, "D1")[0])
                i = int(np.searchsorted(d1.t, day, side="left"))
                if i > 0:
                    q = {"c": float(f["close"]), "p": float(d1.c[i - 1]), "t": int(d1.t[i - 1]), "live": True}
                    tk = self.live.tick(s)
                    pip = held[s].get("pip")
                    if tk and pip:
                        q.update(bid=float(tk["bid"]), ask=float(tk["ask"]),
                                 sp=round((float(tk["ask"]) - float(tk["bid"])) / float(pip), 2))
                    out[s] = q
                    continue
            if len(d1.t) >= 2:
                out[s] = {"c": float(d1.c[-1]), "p": float(d1.c[-2]), "t": int(d1.t[-1]), "live": False}
        return out

    def live_bars(self, symbol: str, tf: str, after=None, limit: int = 500) -> dict:
        """For the page's live loop: the complete bars opening after ``after`` (UTC seconds), the bar forming, the
        tick and the live status."""
        symbol, tf = self._check(symbol, tf)
        out = {"live": self.live is not None, "symbol": symbol, "tf": tf, "status": self.live_status()}
        if self.live is None:
            return out
        out["rev"] = self.live_rev(symbol)            # read BEFORE the frame (see ``live_rev``)
        fr = self.frame(symbol, tf)
        a = int(np.searchsorted(fr.t, int(after), side="right")) if after is not None else max(0, len(fr.t) - 1)
        b = min(len(fr.t), a + int(limit))
        out.update(self._pack(fr, a, b))
        out["more"] = b < len(fr.t)
        out["last"] = int(fr.t[-1]) if len(fr.t) else None
        out["live_from"] = fr.live_from
        out["forming"] = self.forming(symbol, tf)
        out["tick"] = self.tick(symbol)
        return out
