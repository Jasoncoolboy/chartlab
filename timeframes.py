"""Any timeframe, built from priceData's native bars on the FTMO server clock (round 5, owner 2026-12-07).

Asked: 3 months, 6 months, 1 year, 2 years, 3 years, and custom timeframes typed or searched ("shouldn't be too
much work to rebuild from existing data right?" - right: every one is a fold of bars priceData already holds).

Names (MT5 style, canonical): ``M<n>`` minutes (1..1439), ``H<n>`` hours (1..23), ``D<n>`` days, ``W<n>`` weeks,
``MN<n>`` months, ``Y<n>`` years. ``M60`` is ``H1``, ``H24`` / ``M1440`` are ``D1``, ``MN12`` is ``Y1``.

Bins sit on FIXED anchors, so paging in history or adding pre-clean years never moves a boundary:

* minutes / hours: counted from each server midnight; a period that does not divide the day gets a shorter last
  bar of the day (``end`` says where it ends);
* ``D<n>``: n trading days counted from Monday 2001-01-01 (Monday to Friday; a symbol that trades at weekends, e.g.
  BTCUSD, counts calendar days);
* ``W<n>``: n weeks counted from Sunday 2000-01-02 (FTMO's W1 opens on Sunday 00:00 server);
* ``MN<n>``: n months counted from January of year 0, so 3 / 6 / 12 fall on calendar quarters, halves and years;
* ``Y<n>``: years divisible by n (Y2 on even years, Y3 on 2022, 2025, ...).

A bar is labelled with its bin's FIRST instant (as MT5 does), on the server clock; ``feeds`` converts to UTC.
Pure functions on pandas indexes: no I/O. One exception (2026-12-13): an H4 VARIANT (``H4@UTC``, ``H4@EU``, ``H4@CME``)
is H4 cut on another broker's or provider's day; its bins come from priceData's ``price_data/clocks.py`` (the one
implementation, proven there to rebuild FTMO's own H4 bar for bar), imported only when such a name is used.
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

NATIVE = ("M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1", "MN")
UNITS = ("M", "H", "D", "W", "MN", "Y")
UNIT_NAME = {"M": "minute", "H": "hour", "D": "day", "W": "week", "MN": "month", "Y": "year"}
LIMIT = {"M": 1439, "H": 23, "D": 365, "W": 104, "MN": 120, "Y": 10}
SOURCE = {"M": "M1", "H": "M1", "D": "D1", "W": "W1", "MN": "MN", "Y": "MN"}
ANCHOR_MONDAY = np.datetime64("2001-01-01", "D")
ANCHOR_SUNDAY = pd.Timestamp("2000-01-02")
_AGG = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}


class TimeframeError(ValueError):
    """A timeframe name that cannot be read or is out of range."""


# H4 on another broker's day (owner 2026-12-13: "the h4 needs to have switch to display the other variants"). The name
# carries the clock after "@"; plain H4 is FTMO's own (17:00 New York). Who uses which: priceData docs/SOURCES.md.
VARIANT_BASE = "H4"
VARIANTS = {
    "UTC": ("utc", "00:00 UTC = 08:00 MYT: Dukascopy, Binance, Exness"),
    "EU": ("eu", "00:00 GMT+2 / +3 on the EU DST dates: XM"),
    "CME": ("cme", "17:00 Chicago: CME futures"),
}


def variant(tf: str) -> tuple:
    """``"H4@UTC"`` -> ``("H4", "UTC")``; a name without "@" -> ``(name, None)``. No check (``canonical`` checks)."""
    base, sep, clk = str(tf or "").strip().upper().partition("@")
    return base, (clk if sep else None)


def _clock(tf: str):
    """(priceData's clocks module, its clock name) for a canonical H4 variant; None for any other timeframe."""
    base, clk = variant(tf)
    if clk is None:
        return None
    from . import pricedata                                    # here, not at import: pricedata imports this module
    mod = pricedata.clocks_module()
    if mod is None:
        raise TimeframeError(f"{tf}: H4 on another broker's day needs priceData's price_data/clocks.py (2026-12-13)")
    return mod, VARIANTS[clk][0]


def split(tf: str) -> tuple:
    """``"MN3"`` -> ``("MN", 3)``, ``"MN"`` -> ``("MN", 1)``; names only (see ``parse`` for typed text). An H4 variant
    splits as H4 (``"H4@UTC"`` -> ``("H", 4)``)."""
    raw = str(tf or "").strip().upper().partition("@")[0]
    if raw == "MN":
        return "MN", 1
    m = re.fullmatch(r"(MN|M|H|D|W|Y)(\d{1,4})", raw)
    if not m:
        raise TimeframeError(f"not a timeframe: {tf!r} (M15, H4, D2, W2, MN3, Y1, ...)")
    unit, n = m.group(1), int(m.group(2))
    if not 1 <= n <= LIMIT[unit] + (1 if unit == "H" else 0) + (1 if unit == "M" else 0):
        raise TimeframeError(f"{tf!r}: {UNIT_NAME[unit]}s must be 1..{LIMIT[unit]}")
    return unit, n


def canonical(tf: str) -> str:
    """The one name of a timeframe: ``M60`` -> ``H1``, ``H24`` -> ``D1``, ``MN12`` -> ``Y1``, ``M240`` -> ``H4``,
    ``MN1`` -> ``MN`` (priceData's and MT5's name for one month). core.js ``tfCanonical`` is the same rule.
    An H4 variant: ``h4@utc`` -> ``H4@UTC``, ``H4@FTMO`` / ``H4@`` -> ``H4``; any other base or clock is refused."""
    base, clk = variant(tf)
    if clk is not None:
        b = canonical(base)
        if clk in ("", "FTMO"):
            return b
        if b != VARIANT_BASE or clk not in VARIANTS:
            raise TimeframeError(f"{tf!r}: only {VARIANT_BASE} has broker variants "
                                 f"({', '.join(VARIANT_BASE + '@' + k for k in VARIANTS)})")
        return f"{b}@{clk}"
    unit, n = split(tf)
    if unit == "M" and n % 60 == 0:
        unit, n = "H", n // 60
    if unit == "H" and n == 24:
        unit, n = "D", 1
    if unit == "MN" and n % 12 == 0:
        unit, n = "Y", n // 12
    if n > LIMIT[unit]:
        raise TimeframeError(f"{tf!r}: {UNIT_NAME[unit]}s must be 1..{LIMIT[unit]}")
    return "MN" if (unit, n) == ("MN", 1) else f"{unit}{n}"


_WORDS = (("MN", r"mn|mo|mos|mon|mons|month|months"), ("Y", r"y|yr|yrs|year|years"), ("W", r"w|wk|wks|week|weeks"),
          ("D", r"d|day|days"), ("H", r"h|hr|hrs|hour|hours"), ("M", r"m|min|mins|minute|minutes"))


def parse(text: str) -> list:
    """Every timeframe a typed text can mean, most likely first (canonical names, no duplicates, valid only).

    ``"90"`` -> M90 (then 90 hours is out of range, D90, W90, MN90); ``"4h"`` -> H4; ``"3 months"`` / ``"3mn"`` ->
    MN3; ``"1y"`` -> Y1; ``"M15"`` / ``"MN3"`` (MT5 names) -> themselves; ``"3"`` -> M3, H3, D3, W3, MN3, Y3.
    """
    s = str(text or "").strip().lower().replace(" ", "")
    out: list = []

    def add(unit, n):
        try:
            c = canonical(f"{unit}{n}")
        except TimeframeError:
            return
        if c not in out:
            out.append(c)
    if not s:
        return out
    if s == "mn":
        return ["MN"]
    m = re.fullmatch(r"(mn|m|h|d|w|y)(\d{1,4})", s)                 # an MT5 name
    if m:
        add(m.group(1).upper(), int(m.group(2)))
        return out
    m = re.fullmatch(r"(\d{1,4})([a-z]*)", s)
    if not m:
        return out
    n, word = int(m.group(1)), m.group(2)
    if word:
        for unit, pat in _WORDS:
            if re.fullmatch(pat, word):
                add(unit, n)
        return out
    for unit in ("M", "H", "D", "W", "MN", "Y"):                      # a bare number: minutes first (TradingView)
        add(unit, n)
    return out


def label(tf: str) -> str:
    """A name for menus: ``MN3`` -> "3 months", ``H4`` -> "4 hours", ``M1`` -> "1 minute"."""
    unit, n = split(canonical(tf))
    return f"{n} {UNIT_NAME[unit]}{'s' if n != 1 else ''}"


def seconds(tf: str) -> int:
    """The nominal length in seconds (a month = 30 days, a year = 365): for paging and display only."""
    unit, n = split(canonical(tf))
    return n * {"M": 60, "H": 3600, "D": 86400, "W": 7 * 86400, "MN": 30 * 86400, "Y": 365 * 86400}[unit]


def source(tf: str) -> str:
    """The native timeframe a timeframe is built from (itself when native)."""
    c = canonical(tf)
    return c if c in NATIVE else SOURCE[split(c)[0]]


def is_native(tf: str) -> bool:
    return canonical(tf) in NATIVE


def sort_key(tf: str) -> tuple:
    unit, n = split(canonical(tf))
    return (UNITS.index(unit), n)


def _days(index: pd.DatetimeIndex) -> np.ndarray:
    return index.normalize().values.astype("datetime64[D]")


def labels(index: pd.DatetimeIndex, tf: str, weekends: bool = False) -> pd.DatetimeIndex:
    """The bin label (server clock) of each server-clock bar open in ``index``. ``weekends``: the symbol trades at
    weekends (calendar days for ``D<n>``). Vectorised; reads each bar's own time only. An H4 variant: its clock's bins
    (priceData ``clocks.bin_starts``)."""
    unit, n = split(canonical(tf))
    idx = pd.DatetimeIndex(index)
    if not len(idx):
        return idx
    ck = _clock(canonical(tf))
    if ck is not None:
        return pd.DatetimeIndex(ck[0].bin_starts(idx, VARIANT_BASE, ck[1]), name=idx.name)
    if unit in ("M", "H"):
        p = np.int64(n * (60 if unit == "M" else 3600) * 1_000_000_000)
        day = idx.normalize()
        off = (idx.asi8 - day.asi8) // p * p
        return pd.DatetimeIndex(day.asi8 + off)
    if unit == "D":
        d = _days(idx)
        if weekends:
            k = (d - ANCHOR_MONDAY).astype(np.int64)
            first = ANCHOR_MONDAY + (k // n * n)
        else:
            k = np.busday_count(ANCHOR_MONDAY, d)
            first = np.busday_offset(ANCHOR_MONDAY, k // n * n, roll="forward")
        return pd.DatetimeIndex(first.astype("datetime64[ns]"))
    if unit == "W":
        day = idx.normalize()
        sunday = day - pd.to_timedelta((day.dayofweek + 1) % 7, unit="D")
        k = (sunday - ANCHOR_SUNDAY).days.values // 7
        return pd.DatetimeIndex(ANCHOR_SUNDAY + pd.to_timedelta(k // n * n * 7, unit="D"))
    if unit == "MN":
        m = idx.year.values * 12 + idx.month.values - 1
        m = m // n * n
        return pd.DatetimeIndex(pd.to_datetime({"year": m // 12, "month": m % 12 + 1, "day": 1}))
    y = idx.year.values // n * n                                     # Y
    return pd.DatetimeIndex(pd.to_datetime({"year": y, "month": 1, "day": 1}))


def end(lab, tf: str, weekends: bool = False) -> pd.Timestamp:
    """Where the bin opening at ``lab`` ends (server clock): minutes / hours at the next step or the next midnight,
    whichever is first; ``D<n>`` at the midnight after its n-th trading day; ``W<n>`` n weeks; ``MN<n>`` n months;
    ``Y<n>`` n years. An H4 variant: four hours on its own clock (an hour more or less across its DST switch)."""
    unit, n = split(canonical(tf))
    t = pd.Timestamp(lab)
    ck = _clock(canonical(tf))
    if ck is not None:
        return pd.Timestamp(ck[0].bin_ends(pd.DatetimeIndex([t]), VARIANT_BASE, ck[1])[0])
    if unit in ("M", "H"):
        step = pd.Timedelta(seconds=n * (60 if unit == "M" else 3600))
        return min(t + step, t.normalize() + pd.Timedelta(days=1))
    if unit == "D":
        # the midnight after the bin's last day (a Thursday + Friday D2 closes at Saturday 00:00, as D1 does, not
        # when the next bin opens on Monday)
        d = np.datetime64(t.normalize().date(), "D")
        last = d + (n - 1) if weekends else np.busday_offset(d, n - 1, roll="forward")
        return pd.Timestamp(last + 1)
    if unit == "W":
        return t + pd.Timedelta(days=7 * n)
    if unit == "MN":
        return t + pd.DateOffset(months=n)
    return t + pd.DateOffset(years=n)


def build(src: pd.DataFrame, tf: str, weekends: bool = False, covered_from=None) -> pd.DataFrame:
    """``tf`` bars folded from a server-clock frame of its ``source`` timeframe: open of the first bar, highest high,
    lowest low, close of the last, summed volume; labelled with the bin's first instant. Empty bins do not appear.

    ``covered_from``: the instant (server clock) from which ``src`` holds every bar there is - priceData's
    ``clean_from`` (or ``pre_clean_from``), or where a caller cut the data. A bin that opens before it is left out: its
    open / high / low would be a truncated bar's (D2 counted from a fixed Monday can open on 2021-12-31, before the
    clean data). None keeps every bin (the market's own first bar is not a truncation: FX opens Monday 00:05)."""
    cols = [c for c in _AGG if c in src.columns]
    if src.empty:
        return src.iloc[0:0][cols]
    lab = labels(src.index, tf, weekends)
    out = src[cols].groupby(lab, sort=True).agg({c: _AGG[c] for c in cols})
    out.index = pd.DatetimeIndex(out.index, name=src.index.name)
    if covered_from is not None and len(out):
        out = out.loc[out.index >= pd.Timestamp(covered_from)]
    return out


def ends(index: pd.DatetimeIndex, tf: str, weekends: bool = False) -> pd.DatetimeIndex:
    """``end`` of every label in ``index`` (vectorised for minutes / hours: 260,000 M7 bins in milliseconds)."""
    unit, n = split(canonical(tf))
    idx = pd.DatetimeIndex(index)
    ck = _clock(canonical(tf))
    if ck is not None:
        return pd.DatetimeIndex(ck[0].bin_ends(idx, VARIANT_BASE, ck[1])) if len(idx) else idx
    if unit in ("M", "H"):
        step = np.int64(n * (60 if unit == "M" else 3600) * 1_000_000_000)
        nxt_day = idx.normalize().asi8 + np.int64(86400 * 1_000_000_000)
        return pd.DatetimeIndex(np.minimum(idx.asi8 + step, nxt_day))
    return pd.DatetimeIndex([end(t, tf, weekends) for t in idx])


def complete(out: pd.DataFrame, tf: str, until, weekends: bool = False) -> pd.DataFrame:
    """Only the bins that end at or before ``until`` (server time): the bin still forming is dropped, as priceData's
    native files never hold one."""
    if out.empty or until is None:
        return out
    return out.loc[ends(out.index, tf, weekends) <= pd.Timestamp(until)]
