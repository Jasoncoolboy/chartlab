"""Indicator maths for the alert engine (round 5 Phase 6): a line-by-line port of the workstation's ``core.js``.

The page draws its indicators with ``assets/workstation/core.js``; an indicator alert is judged on the server. Both
must give the same number on the same bars, or an alert fires on a crossing the chart does not show. So each function
here repeats core.js's arithmetic in the same order (Python floats and JavaScript numbers are both IEEE doubles, and
+ - * / and sqrt round the same way): on the same input bars the values are bit for bit equal
(``tests/test_round5_alerts.py`` runs core.js under node on real priceData bars and compares).

Every value at bar i reads bars 0..i only (the core.js cut test applies here too). ``None`` in core.js is ``nan`` here.

An alert computes over a bounded window: the bars it judges plus ``warmup()`` bars before them. For the recursive
averages (EMA, RMA, RSI, ATR, MACD) the seed is then at least ten lengths back, so the value differs from one computed
over the whole history by less than about 1e-9 of the seed's distance (the chart, too, seeds at the first bar it loaded).
"""
from __future__ import annotations

import math

import numpy as np

RESYNC = 256          # core.js: rolling sums are recomputed exactly every RESYNC bars (no float drift)
NAN = float("nan")

# id -> default params, outputs (core.js INDICATORS: name, keys in the same order), parameter limits
INDICATORS = {
    "SMA": {"name": "SMA", "params": {"length": 50}, "keys": ("SMA",)},
    "EMA": {"name": "EMA", "params": {"length": 50}, "keys": ("EMA",)},
    "WMA": {"name": "WMA", "params": {"length": 20}, "keys": ("WMA",)},
    "BB": {"name": "Bollinger", "params": {"length": 20, "mult": 2}, "keys": ("Upper", "Basis", "Lower")},
    "DONCHIAN": {"name": "Donchian", "params": {"length": 20}, "keys": ("Upper", "Mid", "Lower")},
    "RSI": {"name": "RSI", "params": {"length": 14}, "keys": ("RSI",)},
    "MACD": {"name": "MACD", "params": {"fast": 12, "slow": 26, "signal": 9}, "keys": ("Hist", "MACD", "Signal")},
    "ATR": {"name": "ATR", "params": {"length": 14}, "keys": ("ATR",)},
    "STOCH": {"name": "Stochastic", "params": {"length": 14, "smoothK": 3, "d": 3}, "keys": ("%K", "%D")},
    "VOL": {"name": "Volume (ticks)", "params": {}, "keys": ("Volume",)},
}
INT_LIMITS = (1, 1000)
MULT_LIMITS = (0.1, 10.0)


class IndicatorError(ValueError):
    """An indicator the alert engine cannot compute: the message says why."""


# ---------------------------------------------------------------------------------------------------- core.js port
def sma(a: list, n: int) -> list:
    o, s = [None] * len(a), 0.0
    for i in range(len(a)):
        s += a[i]
        if i >= n:
            s -= a[i - n]
        o[i] = s / n if i >= n - 1 else None
    return o


def ema(a: list, n: int) -> list:
    """EMA seeded with the SMA of the first n values (TradingView's ta.ema)."""
    o, k, p, s = [None] * len(a), 2 / (n + 1), None, 0.0
    for i in range(len(a)):
        if i < n - 1:
            s += a[i]
            continue
        if i == n - 1:
            s += a[i]
            p = s / n
        else:
            p = a[i] * k + p * (1 - k)
        o[i] = p
    return o


def rma(a: list, n: int) -> list:
    """Wilder's moving average (ta.rma), seeded with an SMA; a None input repeats the last value."""
    o, p, s, c = [None] * len(a), None, 0.0, 0
    for i in range(len(a)):
        v = a[i]
        if v is None:
            o[i] = p
            continue
        if c < n:
            s += v
            c += 1
            if c == n:
                p = s / n
                o[i] = p
            continue
        p = (p * (n - 1) + v) / n
        o[i] = p
    return o


def wma(a: list, n: int) -> list:
    """Weighted moving average: numerator(i) = numerator(i-1) + n * a[i] - sum(a[i-n .. i-1]), resynced exactly."""
    o, d, num, s = [None] * len(a), n * (n + 1) / 2, 0.0, 0.0
    for i in range(len(a)):
        if i < n - 1:
            continue
        if i == n - 1 or (i - n + 1) % RESYNC == 0:
            num, s = 0.0, 0.0
            for j in range(n):
                num += a[i - j] * (n - j)
                s += a[i - j]
        else:
            num += n * a[i] - s
            s += a[i] - a[i - n]
        o[i] = num / d
    return o


def stdev(a: list, n: int, mean: list) -> list:
    """Population standard deviation over n bars around ``mean`` (the SMA), as core.js (sums around a reference)."""
    o, s1, s2, ref = [None] * len(a), 0.0, 0.0, 0.0
    for i in range(len(a)):
        if mean[i] is None:
            continue
        if i == n - 1 or (i - n + 1) % RESYNC == 0 or o[i - 1] is None:
            ref, s1, s2 = a[i], 0.0, 0.0
            for j in range(i - n + 1, i + 1):
                x = a[j] - ref
                s1 += x
                s2 += x * x
        else:
            x = a[i] - ref
            s1 += x
            s2 += x * x
            x = a[i - n] - ref
            s1 -= x
            s2 -= x * x
        dm = mean[i] - ref
        v = (s2 - 2 * dm * s1 + n * dm * dm) / n
        o[i] = math.sqrt(v if v > 0 else 0)
    return o


def bb(a: list, n: int, mult) -> dict:
    m = sma(a, n)
    sd = stdev(a, n, m)
    k = mult or 2
    up = [None if m[i] is None else m[i] + k * sd[i] for i in range(len(a))]
    lo = [None if m[i] is None else m[i] - k * sd[i] for i in range(len(a))]
    return {"mid": m, "upper": up, "lower": lo}


def rsi(a: list, n: int) -> list:
    """RSI with Wilder's averages (ta.rsi), seeded with the SMA of the gains / losses over bars 1..n."""
    ln = len(a)
    o, su, sd, pu, pd_ = [None] * ln, 0.0, 0.0, 0.0, 0.0
    for i in range(1, ln):
        d = a[i] - a[i - 1]
        u, w = max(d, 0), max(-d, 0)
        if i < n:
            su += u
            sd += w
            continue
        if i == n:
            su += u
            sd += w
            pu, pd_ = su / n, sd / n
        else:
            pu = (pu * (n - 1) + u) / n
            pd_ = (pd_ * (n - 1) + w) / n
        o[i] = 100 if pd_ == 0 else (0 if pu == 0 else 100 - 100 / (1 + pu / pd_))
    return o


def _first(a: list) -> int:
    for i, v in enumerate(a):
        if v is not None:
            return i
    return -1


def macd(a: list, fast, slow, sig) -> dict:
    f, s = ema(a, fast or 12), ema(a, slow or 26)
    line = [None if f[i] is None or s[i] is None else f[i] - s[i] for i in range(len(a))]
    first, sg = _first(line), [None] * len(a)
    if first >= 0:
        tail = ema(line[first:], sig or 9)
        for i, v in enumerate(tail):
            sg[first + i] = v
    hist = [None if v is None or sg[j] is None else v - sg[j] for j, v in enumerate(line)]
    return {"macd": line, "signal": sg, "hist": hist}


def true_range(h: list, l: list, c: list) -> list:
    return [h[i] - l[i] if i == 0 else max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
            for i in range(len(c))]


def atr(h: list, l: list, c: list, n: int) -> list:
    return rma(true_range(h, l, c), n)


def extreme(a: list, n: int, sign: int) -> list:
    """The highest (sign 1) or lowest (sign -1) of the last n values, with a monotonic queue (exact)."""
    o, q, head = [None] * len(a), [], 0
    for i in range(len(a)):
        while len(q) > head and sign * a[q[-1]] <= sign * a[i]:
            q.pop()
        q.append(i)
        if q[head] <= i - n:
            head += 1
        o[i] = None if i < n - 1 else a[q[head]]
    return o


def highest(a: list, n: int) -> list:
    return extreme(a, n, 1)


def lowest(a: list, n: int) -> list:
    return extreme(a, n, -1)


def donchian(h: list, l: list, n: int) -> dict:
    up, lo = highest(h, n), lowest(l, n)
    return {"upper": up, "lower": lo, "mid": [None if v is None else (v + lo[i]) / 2 for i, v in enumerate(up)]}


def sma_n(a: list, n: int) -> list:
    """An SMA over a series that starts with Nones."""
    first, o = _first(a), [None] * len(a)
    if first < 0:
        return o
    t = sma(a[first:], n)
    for i, v in enumerate(t):
        o[first + i] = v
    return o


def stoch(h: list, l: list, c: list, n: int, smooth_k, d) -> dict:
    hh, ll = highest(h, n), lowest(l, n)
    raw = [None if hh[i] is None else (50 if hh[i] == ll[i] else 100 * (c[i] - ll[i]) / (hh[i] - ll[i]))
           for i in range(len(c))]
    k = sma_n(raw, smooth_k or 3)
    return {"k": k, "d": sma_n(k, d or 3)}


# ---------------------------------------------------------------------------------------------------- catalogue
def check_spec(spec) -> dict:
    """``{id, params, key}`` -> the same, checked and with every parameter filled in (defaults for the missing)."""
    if not isinstance(spec, dict) or spec.get("id") not in INDICATORS:
        raise IndicatorError(f"indicator must be one of {', '.join(INDICATORS)}")
    ind = INDICATORS[spec["id"]]
    params = {}
    given = spec.get("params") or {}
    if not isinstance(given, dict):
        raise IndicatorError("indicator params must be an object")
    for k, default in ind["params"].items():
        v = given.get(k, default)
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise IndicatorError(f"{spec['id']} {k} must be a number") from None
        if k == "mult":
            if not MULT_LIMITS[0] <= v <= MULT_LIMITS[1]:
                raise IndicatorError(f"{spec['id']} mult must be {MULT_LIMITS[0]}..{MULT_LIMITS[1]}")
            params[k] = v
        else:
            if v != int(v) or not INT_LIMITS[0] <= v <= INT_LIMITS[1]:
                raise IndicatorError(f"{spec['id']} {k} must be a whole number {INT_LIMITS[0]}..{INT_LIMITS[1]}")
            params[k] = int(v)
    key = spec.get("key") or ind["keys"][0]
    if key not in ind["keys"]:
        raise IndicatorError(f"{spec['id']} has the lines {', '.join(ind['keys'])}, not {key!r}")
    return {"id": spec["id"], "params": params, "key": key}


def label(spec: dict) -> str:
    """``EMA 50``, ``BB 20 2 Upper``, ``MACD 12 26 9 Signal``: the name an alert shows."""
    ind = INDICATORS[spec["id"]]
    nums = " ".join(f"{v:g}" for v in spec["params"].values())
    name = spec["id"] if spec["id"] != "VOL" else "Volume"
    out = f"{name} {nums}".strip()
    return out if len(ind["keys"]) == 1 else f"{out} {spec['key']}"


def warmup(spec: dict) -> int:
    """Bars computed before the first bar an alert judges: at least ten lengths for the recursive averages."""
    p = spec["params"]
    longest = max([int(v) for k, v in p.items() if k != "mult"] or [1])
    if spec["id"] == "MACD":
        longest = p["slow"] + p["signal"]
    if spec["id"] == "STOCH":
        longest = p["length"] + p["smoothK"] + p["d"]
    return max(300, 10 * longest)


def calc(spec: dict, o, h, l, c, v=None) -> np.ndarray:
    """The values of one indicator line over the bars given (numpy arrays or lists), ``nan`` where core.js gives
    null. ``spec`` from ``check_spec``."""
    cl = np.asarray(c, dtype=np.float64).tolist()
    p, sid, key = spec["params"], spec["id"], spec["key"]
    if sid == "SMA":
        out = sma(cl, p["length"])
    elif sid == "EMA":
        out = ema(cl, p["length"])
    elif sid == "WMA":
        out = wma(cl, p["length"])
    elif sid == "BB":
        r = bb(cl, p["length"], p["mult"])
        out = {"Upper": r["upper"], "Basis": r["mid"], "Lower": r["lower"]}[key]
    elif sid == "RSI":
        out = rsi(cl, p["length"])
    elif sid == "MACD":
        r = macd(cl, p["fast"], p["slow"], p["signal"])
        out = {"Hist": r["hist"], "MACD": r["macd"], "Signal": r["signal"]}[key]
    elif sid == "VOL":
        out = np.asarray(v if v is not None else np.zeros(len(cl)), dtype=np.float64).tolist()
    else:
        hl, ll = np.asarray(h, dtype=np.float64).tolist(), np.asarray(l, dtype=np.float64).tolist()
        if sid == "DONCHIAN":
            r = donchian(hl, ll, p["length"])
            out = {"Upper": r["upper"], "Mid": r["mid"], "Lower": r["lower"]}[key]
        elif sid == "ATR":
            out = atr(hl, ll, cl, p["length"])
        elif sid == "STOCH":
            r = stoch(hl, ll, cl, p["length"], p["smoothK"], p["d"])
            out = {"%K": r["k"], "%D": r["d"]}[key]
        else:                                                    # pragma: no cover - check_spec refuses it
            raise IndicatorError(f"unknown indicator {sid!r}")
    return np.array([NAN if x is None else x for x in out], dtype=np.float64)
