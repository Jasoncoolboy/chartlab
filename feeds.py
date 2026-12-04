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

import math
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import pandas as pd

from . import pricedata, sources

NATIVE = tuple(pricedata.TIMEFRAMES)
BUILT = tuple(pricedata.BUILT_RULES)
ORDER = ("M1", "M2", "M3", "M4", "M5", "M6", "M10", "M12", "M15", "M20", "M30",
         "H1", "H2", "H3", "H4", "H6", "H8", "H12", "D1", "W1", "MN")
GROUPS = (("Minutes", ORDER[:11]), ("Hours", ORDER[11:18]), ("Days", ("D1",)), ("Weeks", ("W1",)),
          ("Months", ("MN",)))
SECONDS = {**pricedata.PERIOD_SEC, **pricedata.BUILT_SEC, "W1": 7 * 86400, "MN": 31 * 86400}
MAX_LIMIT = 100_000                # bars per request (a chart pages in up to this many at once when zoomed out)
MAX_RANGE_M1 = 60 * 24 * 40        # M1 bars per replay request (40 days)
CACHE_BYTES = 1_500_000_000        # frames kept in memory (an M1 frame of 1.8 M bars is ~90 MB)


def _sec(ts) -> int:
    """A UTC instant -> epoch seconds. Never ``pd.Timestamp(int)``: that reads NANOSECONDS."""
    return int(pd.Timestamp(ts).value // 1_000_000_000)


def _ts(sec) -> pd.Timestamp:
    return pd.Timestamp(int(sec), unit="s")


class FeedError(ValueError):
    """A request the feed refuses (unknown symbol / timeframe, bad window): the message says why."""


class _Frame:
    __slots__ = ("t", "o", "h", "l", "c", "v", "pre_clean_until", "nbytes", "stamp", "notes", "live_from")

    def __init__(self, df: pd.DataFrame, stamp):
        self.t = (df.index.asi8 // 1_000_000_000).astype(np.int64)
        self.o, self.h, self.l, self.c = (df[k].to_numpy(np.float64) for k in ("Open", "High", "Low", "Close"))
        self.v = df["Volume"].to_numpy(np.float64) if "Volume" in df.columns else np.zeros(len(df))
        until = df.attrs.get("pre_clean_until")
        self.pre_clean_until = _sec(until) if until is not None else None
        self.nbytes = sum(a.nbytes for a in (self.t, self.o, self.h, self.l, self.c, self.v))
        self.stamp = stamp
        self.notes = None
        self.live_from = None                   # UTC seconds of the first live bar (None: clean bars only)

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

    def __init__(self, root: str | Path | None = None, cache_bytes: int = CACHE_BYTES, live=None):
        self.root = Path(root) if root else pricedata.DEFAULT_ROOT
        self.cache_bytes = cache_bytes
        self._frames: OrderedDict = OrderedDict()
        self._m1_server: tuple | None = None          # (key, stamp, server-clock M1 frame), for building
        self._lock = threading.RLock()
        self._symbols = None
        self.live = live                              # a priceData LiveSync, or None (clean bars only)
        self._ext: dict = {}                          # (symbol, tf, pre_clean) -> ((base stamp, live stamp), frame)

    @property
    def name(self) -> str:
        return "priceData (FTMO, BID)" + (" + live layer (FTMO terminal)" if self.live is not None else "")

    # ---------------------------------------------------------------- catalogue
    def _path(self, symbol: str, tf: str) -> Path:
        return pricedata.parquet_path(symbol, tf, self.root)

    def symbols(self) -> list:
        """Every symbol priceData lists, with its digits, pip, clean dates and timeframes."""
        if self._symbols is not None:
            return self._symbols
        out = []
        for sym in (pricedata.manifest(self.root).get("symbols") or {}):
            try:
                cm = pricedata.cost_model(sym, self.root)
            except ValueError:
                cm = {}
            point = cm.get("point")
            digits = int(round(-math.log10(point))) if point else None
            native = [tf for tf in NATIVE if self._path(sym, tf).exists()]
            built = list(BUILT) if "M1" in native else []
            cf, pcf = pricedata.clean_from(sym, self.root), pricedata.pre_clean_from(sym, self.root)
            out.append({"symbol": sym, "digits": digits, "pip": cm.get("pip"), "point": point,
                        "clean_from": _sec(pricedata.server_to_utc(cf)) if cf is not None else None,
                        "pre_clean_from": _sec(pricedata.server_to_utc(pcf)) if pcf is not None else None,
                        "timeframes": [tf for tf in ORDER if tf in native or tf in built],
                        "built": built})
        self._symbols = out
        return out

    def symbol_info(self, symbol: str) -> dict:
        sym = str(symbol or "").upper()
        for s in self.symbols():
            if s["symbol"] == sym:
                return s
        raise FeedError(f"unknown symbol {symbol!r}; priceData has {', '.join(s['symbol'] for s in self.symbols())}")

    def _check(self, symbol: str, tf: str) -> tuple:
        info = self.symbol_info(symbol)
        tf = str(tf or "").upper()
        if tf not in info["timeframes"]:
            raise FeedError(f"{info['symbol']} has no timeframe {tf!r}; it has {', '.join(info['timeframes'])}")
        return info["symbol"], tf

    # ---------------------------------------------------------------- frames
    def _stamp(self, symbol: str, tf: str):
        """What the cached frame was built from: the source file(s) and their modification times."""
        src = "M1" if tf in BUILT else tf
        paths = [self._path(symbol, src)]
        if tf in BUILT:            # complete_until reads the native files' last bars too
            paths += [self._path(symbol, t) for t in NATIVE[1:]]
        return tuple((str(p), p.stat().st_mtime_ns) for p in paths if p.exists())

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
            after = sources.utc_to_ftmo_server(pd.DatetimeIndex([_ts(base.t[-1])]))[0]
            ext = pricedata.live_extension(symbol, tf, after, self.root) if stamp[1] else None
            if ext is None or ext.empty:
                fr = base
            else:
                ext = ext.copy()
                ext.index = pd.DatetimeIndex(sources.ftmo_server_to_utc(ext.index), name=ext.index.name)
                ext = ext[ext.index > _ts(base.t[-1])]
                fr = base.extended(ext) if len(ext) else base
            self._ext[key] = (stamp, fr)
            return fr

    def _base_frame(self, symbol: str, tf: str, pre_clean: bool = False) -> _Frame:
        symbol, tf = self._check(symbol, tf)
        key = (symbol, tf, bool(pre_clean))
        with self._lock:
            stamp = self._stamp(symbol, tf)
            fr = self._frames.get(key)
            if fr is not None and fr.stamp == stamp:
                self._frames.move_to_end(key)
                return fr
            df = self._load(symbol, tf, bool(pre_clean))
            fr = _Frame(df, stamp)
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
        m1 = self._m1_server_frame(symbol, pre_clean)
        until = pricedata.complete_until(symbol, m1.index[-1], self.root)
        df = pricedata._m1_build(m1, tf, None, None, "utc", until=until)
        loaded = m1.attrs.get("pre_clean_rows")
        return pricedata._tag_pre_clean(df, symbol, "utc", loaded, self.root)

    def _m1_server_frame(self, symbol: str, pre_clean: bool) -> pd.DataFrame:
        key = (symbol, pre_clean)
        stamp = self._stamp(symbol, "M1")
        if self._m1_server and self._m1_server[0] == key and self._m1_server[1] == stamp:
            return self._m1_server[2]
        m1 = pricedata.load_frame(symbol, "M1", root=self.root, clock="server", pre_clean=pre_clean)
        self._m1_server = (key, stamp, m1)
        return m1

    # ---------------------------------------------------------------- requests
    @staticmethod
    def _pack(fr: _Frame, a: int, b: int) -> dict:
        return {"t": fr.t[a:b].tolist(), "o": fr.o[a:b].tolist(), "h": fr.h[a:b].tolist(),
                "l": fr.l[a:b].tolist(), "c": fr.c[a:b].tolist(), "v": fr.v[a:b].tolist()}

    def bars(self, symbol: str, tf: str, *, before=None, after=None, limit: int = 3000,
             pre_clean: bool = False) -> dict:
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
               "pre_clean_until": fr.pre_clean_until, "built": tf in BUILT}
        if rev is not None:
            out["rev"] = rev
        out.update(self._pack(fr, a, b))
        return out

    def range(self, symbol: str, tf: str, start, end, *, pre_clean: bool = False, max_bars: int = MAX_LIMIT) -> dict:
        """Bars opening in [start, end) (UTC seconds)."""
        symbol, tf = self._check(symbol, tf)
        fr = self.frame(symbol, tf, pre_clean)
        a = int(np.searchsorted(fr.t, int(start), side="left"))
        b = int(np.searchsorted(fr.t, int(end), side="left"))
        if b - a > max_bars:
            raise FeedError(f"{symbol} {tf}: {b - a:,} bars in that window; at most {max_bars:,} per request")
        out = {"symbol": symbol, "tf": tf, "count": b - a, "pre_clean_until": fr.pre_clean_until}
        out.update(self._pack(fr, a, b))
        return out

    def bins(self, symbol: str, tfs, start, end, *, pre_clean: bool = False) -> dict:
        """For replay: the M1 bars opening in [start, end) and, per timeframe, the UTC open of the bar each falls in.

        The bins are cut on the FTMO server clock as ``pricedata.aggregate_m1`` cuts them, so folding these M1 bars by
        bin rebuilds every timeframe's bars - the page builds the bar still forming at its replay time this way.
        """
        symbol, _ = self._check(symbol, "M1")
        tfs = [self._check(symbol, tf)[1] for tf in tfs]
        m1 = self.range(symbol, "M1", start, end, pre_clean=pre_clean, max_bars=MAX_RANGE_M1)
        utc = pd.DatetimeIndex(pd.to_datetime(np.asarray(m1["t"], dtype=np.int64), unit="s"))
        server = sources.utc_to_ftmo_server(utc)
        m1["bins"] = {tf: self._bin_open(server, tf) for tf in tfs}
        return m1

    @staticmethod
    def _bin_open(server: pd.DatetimeIndex, tf: str) -> list:
        """UTC epoch seconds of the ``tf`` bin (server clock) that holds each server-clock M1 open."""
        if not len(server):
            return []
        if tf == "M1":
            lab = server
        elif tf == "MN":
            lab = server.to_period("M").to_timestamp()
        elif tf == "W1":                       # MT5 W1 opens on Sunday 00:00 server (pandas W-SUN, closed left)
            day = server.normalize()
            lab = day - pd.to_timedelta((day.dayofweek + 1) % 7, unit="D")
        else:
            lab = server.floor(f"{SECONDS[tf]}s")   # every intraday rule divides a day: server midnight grid
        utc = sources.ftmo_server_to_utc(pd.DatetimeIndex(lab))
        return (pd.DatetimeIndex(utc).asi8 // 1_000_000_000).tolist()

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
        notes = []
        if fr.pre_clean_until is not None and len(fr.t) and fr.t[0] < fr.pre_clean_until:
            notes.append({"level": "warn", "text": pricedata.pre_clean_text(symbol, _ts(fr.pre_clean_until))})
        if tf in BUILT:
            notes.append({"level": "info", "text": f"{symbol} {tf}: built from priceData M1 on the FTMO server clock "
                                                   "(MT5's grid), then converted to UTC"})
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
        return notes

    def costs(self, symbol: str, price=None) -> dict:
        """priceData's cost model for ``symbol`` and its all-in round-trip cost in pips at ``price``."""
        sym = self.symbol_info(symbol)["symbol"]
        pkg = pricedata.package(self.root)
        cm = pricedata.cost_model(sym, self.root)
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
        """The live layer's status (state live / down / stale / stopped, integrity, server time), None when not live."""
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
        bin_t = int(self._bin_open(server, tf)[0])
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
        minute's day; otherwise (or nothing forming) the last two complete D1 closes. Reads only the D1 frames."""
        out = {}
        for s in symbols or [x["symbol"] for x in self.symbols()]:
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
                    out[s] = {"c": float(f["close"]), "p": float(d1.c[i - 1]), "t": int(d1.t[i - 1]), "live": True}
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
