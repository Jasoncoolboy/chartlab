"""ChartLab standalone chart generator.

Reads a JSON chart spec (bars + trades + zones + equity + indicators) and
writes an offline, TradingView-style interactive HTML page.

Standard library only. The only external files needed are the viewer
template and the vendored lightweight-charts build, both beside this module
in ``assets/`` (overridable via ``viewer=``/``lib=``).

Copy ``chart.py`` plus ``assets/`` into any project to use it there.
"""
from __future__ import annotations

import argparse
import array
import base64
import csv
import html as _html
import json
import math
import re
import shutil
import struct
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
VIEWER_NAME = "viewer.html"
LIB_NAME = "lightweight-charts.standalone.production.js"
SPEC_VERSION = 1

# Every time in a spec is a true UTC epoch. ``tz`` only says how the viewer DISPLAYS
# them (the viewer also lets the user switch). MYT = Malaysian time, UTC+8, no DST.
TIMEZONES = {"UTC": 0, "MYT": 8 * 3600}
DEFAULT_TZ = "MYT"

_TF_COMPACT = {"t": "time", "o": "open", "h": "high", "l": "low",
               "c": "close", "v": "volume"}


# --------------------------------------------------------------------------
# time helpers
# --------------------------------------------------------------------------
def to_epoch(value) -> int:
    """Convert an epoch number, ISO string, or datetime to epoch seconds UTC."""
    if isinstance(value, bool):
        raise TypeError("boolean is not a timestamp")
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        s = value.strip()
        if any(ch in s for ch in "-T:") or "/" in s:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        else:
            return int(float(s))
    else:
        raise TypeError(f"cannot parse timestamp: {value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def to_iso(seconds, tz: str = "UTC", suffix: bool = False) -> str:
    """Epoch seconds -> ``YYYY-MM-DD HH:MM`` shown in ``tz`` (UTC or MYT)."""
    if tz not in TIMEZONES:
        raise ValueError(f"unknown tz {tz!r}; use one of {list(TIMEZONES)}")
    text = datetime.fromtimestamp(int(seconds) + TIMEZONES[tz], tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
    return f"{text} {tz}" if suffix else text


# --------------------------------------------------------------------------
# normalization helpers
# --------------------------------------------------------------------------
def _num_list(values):
    out = []
    for v in values:
        if v is None or v == "":
            out.append(None)
        else:
            out.append(float(v))
    return out


def _bars_from_block(block: dict) -> dict:
    src = {}
    for k, v in block.items():
        src[_TF_COMPACT.get(k, k)] = v
    missing = [k for k in ("time", "open", "high", "low", "close") if k not in src]
    if missing:
        raise ValueError(f"bar block missing keys: {missing}")
    out = {
        "time": [to_epoch(x) for x in src["time"]],
        "open": _num_list(src["open"]),
        "high": _num_list(src["high"]),
        "low": _num_list(src["low"]),
        "close": _num_list(src["close"]),
    }
    if src.get("volume") is not None:
        out["volume"] = [None if v is None else float(v) for v in src["volume"]]
    return out


def bars_from_rows(rows, time="time", open="open", high="high",
                   low="low", close="close", volume=None) -> dict:
    """Build a bar block from dict rows (by column name) or row sequences.

    Dict rows are read by the given column names; sequences are read
    positionally as ``(time, open, high, low, close[, volume])``.
    """
    keys = {"time": time, "open": open, "high": high, "low": low, "close": close}
    has_vol = volume is not None
    out = {"time": [], "open": [], "high": [], "low": [], "close": []}
    if has_vol:
        out["volume"] = []
    positional = ["time", "open", "high", "low", "close"] + (["volume"] if has_vol else [])
    for row in rows:
        if isinstance(row, dict):
            out["time"].append(to_epoch(row.get(keys["time"])))
            for name in ("open", "high", "low", "close"):
                out[name].append(float(row.get(keys[name])))
            if has_vol:
                v = row.get(volume)
                out["volume"].append(None if v in (None, "") else float(v))
        else:
            for j, name in enumerate(positional):
                v = row[j]
                if name == "time":
                    out["time"].append(to_epoch(v))
                elif name == "volume":
                    out["volume"].append(None if v in (None, "") else float(v))
                else:
                    out[name].append(float(v))
    return out


def _norm_trade(t: dict) -> dict:
    def pick(*names, default=None):
        for n in names:
            if n in t and t[n] is not None:
                return t[n]
        return default
    d = str(pick("dir", "direction", "side", default="long")).lower()
    if d in ("1", "buy", "l", "long"):
        d = "long"
    elif d in ("-1", "sell", "s", "short"):
        d = "short"
    out = {
        "dir": d,
        "entryTime": to_epoch(pick("entryTime", "entry_time", "time")),
        "entryPrice": float(pick("entryPrice", "entry_price", "price")),
    }
    lots = pick("lots", "size", "qty", "quantity")
    if lots is not None:
        out["lots"] = float(lots)
    for src, dst in (("exitTime", "exitTime"), ("exit_time", "exitTime"),
                     ("exitPrice", "exitPrice"), ("exit_price", "exitPrice"),
                     ("net", "net"), ("reason", "reason"),
                     ("sl", "sl"), ("stop", "sl"), ("tp", "tp"), ("target", "tp")):
        val = t.get(src)
        if val is None or val == "":
            continue
        if dst in out:
            continue
        out[dst] = to_epoch(val) if dst.endswith("Time") else (
            float(val) if dst in ("exitPrice", "net", "sl", "tp") else str(val))
    unit = pick("netUnit", "net_unit")
    if unit is not None:
        out["netUnit"] = norm_net_unit(unit)
    return out


# The unit a trade's ``net`` is in: dollars (the default) are shown whole, R and pips with decimals.
NET_UNITS = {"$": "$", "usd": "$", "r": "R", "pips": "pips", "pip": "pips"}


def norm_net_unit(unit) -> str:
    """``"$"`` (default), ``"R"`` or ``"pips"``; aliases usd / r / pip. Anything else raises."""
    key = str(unit).strip()
    key = key if key == "$" else key.lower()
    if key not in NET_UNITS:
        raise ValueError(f"net unit must be '$', 'R' or 'pips', got {unit!r}")
    return NET_UNITS[key]


def trades_from_rows(rows) -> list:
    return [_norm_trade(dict(r)) for r in rows]


def _norm_zone(z: dict) -> dict:
    def pick(*names, default=None):
        for n in names:
            if n in z and z[n] is not None:
                return z[n]
        return default
    out = {
        "start": to_epoch(pick("start", "s", "from")),
        "end": to_epoch(pick("end", "e", "to")),
        "low": float(pick("low", "lo", "bottom")),
        "high": float(pick("high", "hi", "top")),
    }
    label = pick("label", "name")
    if label:
        out["label"] = str(label)
    if z.get("color"):
        out["color"] = str(z["color"])
    if z.get("opacity") is not None:
        out["opacity"] = _check_opacity(z["opacity"], "zone opacity")
    style = z.get("style")
    if style is not None and style not in ("box", "line"):
        raise ValueError(f"zone style must be 'box' or 'line', got {style!r}")
    if style == "line":
        out["style"] = "line"
    if z.get("width") is not None:
        out["width"] = _check_width(z["width"])
    return out


def _check_width(value, what="zone width") -> float:
    """A level line's stroke width in screen pixels: more than 0, at most 6. Anything else raises."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number of pixels, got {value!r}") from None
    if not 0.0 < v <= 6.0:
        raise ValueError(f"{what} must be more than 0 and at most 6 px, got {value!r}")
    return v


def _check_opacity(value, what="zoneOpacity") -> float:
    """A fill opacity: a number from 0 (clear) to 1 (solid). Anything else raises."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number from 0 to 1, got {value!r}") from None
    if not 0.0 <= v <= 1.0:
        raise ValueError(f"{what} must be from 0 to 1, got {value!r}")
    return v


def _check_magnet(value) -> float:
    """The soft magnet's reach in screen pixels, 0 (a free crosshair) to 50."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"magnetPx must be a number of pixels from 0 to 50, got {value!r}") from None
    if not 0.0 <= v <= 50.0:
        raise ValueError(f"magnetPx must be from 0 to 50, got {value!r}")
    return v


def zones_from_rows(rows) -> list:
    return [_norm_zone(dict(z)) for z in rows]


def _norm_indicator(ind: dict) -> dict:
    out = {}
    for k in ("name", "color", "values", "type", "width", "scale"):
        if ind.get(k) is not None:
            out[k] = ind[k]
    if ind.get("precision") is not None:
        out["precision"] = int(ind["precision"])
    if "period" in ind and ind["period"] is not None:
        out["period"] = int(ind["period"])
    elif ind.get("n") is not None:
        out["period"] = int(ind["n"])
    if ind.get("k") is not None and "type" not in out:
        out["type"] = str(ind["k"]).lower()
    if ind.get("col") is not None and "color" not in out:
        out["color"] = ind["col"]
    if ind.get("on") is False:
        out["on"] = False
    return out


def indicators_from_rows(rows) -> list:
    return [_norm_indicator(dict(i)) for i in rows]


def norm_view(view) -> dict:
    """The time range a page opens on: ``{from, to}`` (or ``start``/``end``, or a
    ``(from, to)`` pair) -> ``{"from": epoch, "to": epoch}``, UTC like every spec time."""
    if isinstance(view, dict):
        lo = view.get("from", view.get("start"))
        hi = view.get("to", view.get("end"))
    else:
        try:
            lo, hi = view
        except (TypeError, ValueError):
            raise ValueError(f"view must be {{'from': t, 'to': t}} or a (from, to) pair, got {view!r}") from None
    if lo is None or hi is None:
        raise ValueError(f"view needs both 'from' and 'to', got {view!r}")
    lo, hi = to_epoch(lo), to_epoch(hi)
    if lo >= hi:
        raise ValueError(f"view 'from' must be before 'to' ({to_iso(lo)} .. {to_iso(hi)} UTC)")
    return {"from": lo, "to": hi}


_TONES = {"up": "up", "down": "down", "pos": "up", "positive": "up",
          "good": "up", "neg": "down", "negative": "down", "bad": "down"}


def _norm_stat(row) -> dict:
    if isinstance(row, dict):
        label = row.get("label", row.get("name", row.get("key")))
        value = row.get("value", row.get("v", row.get("val")))
        tone = row.get("tone")
    else:
        row = list(row)
        label = row[0] if len(row) > 0 else None
        value = row[1] if len(row) > 1 else None
        tone = row[2] if len(row) > 2 else None
    if label is None:
        raise ValueError(f"stat has no label: {row!r}")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    out = {"label": str(label), "value": value if value is not None else "—"}
    tone = _TONES.get(str(tone).lower()) if tone is not None else None
    if tone:
        out["tone"] = tone
    return out


def stats_from_rows(rows) -> list:
    """Build the metrics panel from a list of rows or a ``{label: value}`` dict.

    Each row is ``{label, value[, tone]}`` (aliases ``name``/``key`` and
    ``v``/``val`` are accepted) or the sequence ``[label, value[, tone]]``.
    """
    if isinstance(rows, dict):
        return [_norm_stat({"name": k, "value": v}) for k, v in rows.items()]
    return [_norm_stat(r) for r in rows]


NOTE_LEVELS = ("info", "warn")


def _norm_note(note) -> dict:
    if isinstance(note, str):
        note = {"text": note}
    if not isinstance(note, dict):
        raise ValueError(f"a note is text or {{'level', 'text'}}, got {note!r}")
    text = str(note.get("text") or "").strip()
    if not text:
        raise ValueError(f"note has no text: {note!r}")
    level = str(note.get("level") or "info").lower()
    level = "warn" if level == "warning" else level
    if level not in NOTE_LEVELS:
        raise ValueError(f"note level must be one of {list(NOTE_LEVELS)}, got {note.get('level')!r}")
    return {"level": level, "text": text}


def notes_from_rows(rows) -> list:
    """Data notes shown in the page footer: text, or ``{level: info|warn, text}`` each.

    They say what the bars are and how they were checked (e.g. "verified against
    M1", "pre-clean years before 2022-01-01"); any ``warn`` note turns the badge amber.
    """
    if isinstance(rows, (str, dict)):
        rows = [rows]
    return [_norm_note(n) for n in rows]


# --------------------------------------------------------------------------
# compact (base64) payload encoding — opt-in, ~3x smaller than readable JSON
# --------------------------------------------------------------------------
_INT32_MAX = 2147483647
_UINT32_MAX = 4294967295

# Price precision: how many decimals the axis, legends and labels show, and the
# scale compact encoding stores prices at. 5-digit FX needs 5; gold 2; JPY 3.
MIN_PRECISION = 2
MAX_PRECISION = 8


def _finite(v) -> bool:
    return v is not None and not isinstance(v, bool) and math.isfinite(float(v))


def infer_precision(*series, floor: int = MIN_PRECISION, cap: int = MAX_PRECISION) -> int:
    """Decimals needed to show every price in ``series`` exactly.

    Scans every value (a sample could miss a rare longer price and make compact
    encoding lossy). Never below ``floor`` (default 2) nor above ``cap``;
    null/NaN entries are skipped. ``infer_precision([1.14585, 1.1459])`` is 5.
    """
    need = floor
    # Each DISTINCT value once (prices repeat: 1.2 M prices of 300,000 bars hold far fewer values; round 5, ~10x
    # faster). The answer is the largest any value needs, so the order and repeats do not matter. Integers and
    # booleans never need more than the floor, so a set merging True with 1 changes nothing.
    distinct = set()
    for values in series:
        distinct.update(values)
    for v in distinct:
        if not _finite(v):
            continue
        v = float(v)
        tol = 1e-9 * max(1.0, abs(v))
        while need < cap and abs(round(v, need) - v) > tol:
            need += 1
        if need >= cap:
            return cap
    return need


def _spec_precision(blocks: dict) -> int:
    return infer_precision(*(b[k] for b in blocks.values()
                             for k in ("open", "high", "low", "close")))


def _check_tz(value) -> str:
    if value not in TIMEZONES:
        raise ValueError(f"tz must be one of {list(TIMEZONES)}, got {value!r}")
    return value


def _check_precision(value) -> int:
    if (isinstance(value, bool) or not isinstance(value, int)
            or not 0 <= value <= MAX_PRECISION):
        raise ValueError(f"precision must be an integer 0..{MAX_PRECISION}, got {value!r}")
    return value


def _b64_ints(values, signed: bool) -> str:
    """Little-endian 32-bit ints, base64. ``array`` packs in C (round 5: 300,000 bars ~4x faster than
    ``struct.pack(*values)``, the same bytes)."""
    code = "i" if signed else "I"
    if array.array(code).itemsize != 4:                      # a platform whose C int is not 32 bits
        return base64.b64encode(struct.pack("<%d%s" % (len(values), code), *values)).decode("ascii")
    a = array.array(code, values)
    if sys.byteorder != "little":
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def _scaled_ints(values, key: str, scale: int) -> list:
    """Prices as ints at ``scale`` (``round``, as before); null / NaN / Inf and int32 overflow are refused."""
    try:
        out = [round(float(v) * scale) for v in values]
    except (TypeError, ValueError, OverflowError):            # None -> TypeError; NaN -> ValueError; Inf -> Overflow
        bad = next(v for v in values if v is None or not math.isfinite(float(v)))
        raise ValueError(
            f"compact encoding needs finite {key} values; found "
            f"{'null' if bad is None else 'NaN/Inf'}") from None
    if out and (max(out) > _INT32_MAX or min(out) < -_INT32_MAX):
        bad = next(v for v, n in zip(values, out) if abs(n) > _INT32_MAX)
        raise ValueError(
            f"compact encoding stores prices as int32 at {scale:g}x; {key} "
            f"value {bad} does not fit. Render without compact=True, or pass "
            "a lower precision if the extra decimals are noise")
    return out


def encode_block(block: dict, precision: int | None = None) -> dict:
    """Encode a canonical bar block as base64 int arrays.

    Times stay absolute epoch seconds (uint32). Prices are stored as int32 at
    ``10**precision`` (the block's own inferred precision when omitted) and the
    scale travels in the block as ``s``, so the viewer's ``decodeBlock``
    reverses it exactly. Volume, when present, is left as-is. Raises
    ``ValueError`` for null/NaN prices, timestamps that do not fit uint32, or
    prices that overflow int32 at that scale (never silently rounds them).
    """
    times = [int(t) for t in block["time"]]
    if any(t < 0 or t > _UINT32_MAX for t in times):
        bad = next(t for t in times if t < 0 or t > _UINT32_MAX)
        raise ValueError(
            "compact encoding stores time as uint32 seconds; timestamp "
            f"{bad} is out of range (supported 0..{_UINT32_MAX})")
    if precision is None:
        precision = infer_precision(*(block[k] for k in ("open", "high", "low", "close")))
    scale = 10 ** _check_precision(precision)
    out = {"t": _b64_ints(times, False), "s": scale}
    for key, short in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c")):
        out[short] = _b64_ints(_scaled_ints(block[key], key, scale), True)
    if block.get("volume"):
        out["v"] = block["volume"]
    return out


def encode_timeframes(blocks: dict, precision: int | None = None) -> dict:
    return {tf: encode_block(b, precision) for tf, b in blocks.items()}


# --------------------------------------------------------------------------
# spec building
# --------------------------------------------------------------------------
def spec(symbol, timeframes: dict, *, exchange: str = "", period_label: str = "",
         default_tf: str | None = None, trades=None, zones=None, equity=None,
         indicators=None, stats=None, title: str | None = None,
         precision: int | None = None, source: str | None = None,
         tz: str | None = None, view=None, notes=None,
         zone_opacity: float | None = None, magnet_px: float | None = None) -> dict:
    """Assemble and validate a chart spec from flexible inputs.

    ``precision`` is the number of price decimals the viewer shows; when
    omitted it is inferred from the bars (5 for FX, 2 for gold, ...).
    All times must be true UTC epochs. ``tz`` (UTC or MYT, default MYT) is only
    how the viewer displays them; ``source`` ("ftmo"/"dukascopy") records where
    the bars came from. ``view`` (``{from, to}`` or a pair) is the time range the
    page opens on; without it the page opens fitted to every bar. ``notes`` are
    data notes for the footer badge (see ``notes_from_rows``). ``zone_opacity``
    (0-1, viewer default 0.22) is the zones' fill; a zone's own ``opacity`` wins.
    ``magnet_px`` (0-50, viewer default 20) is how close, in screen pixels, the
    pointer must come to a candle's high, low or close for the crosshair to snap
    to it; 0 leaves the crosshair free.
    """
    if not timeframes:
        raise ValueError("timeframes must not be empty")
    blocks = {}
    for tf, block in timeframes.items():
        if isinstance(block, dict):
            blocks[tf] = _bars_from_block(block)
        else:
            blocks[tf] = bars_from_rows(block)
    if default_tf is None:
        default_tf = max(blocks, key=lambda k: len(blocks[k]["time"]))
    elif default_tf not in blocks:
        raise ValueError(f"default_tf {default_tf!r} not in timeframes {list(blocks)}")

    ind_map = {}
    if indicators:
        if isinstance(indicators, list):
            ind_map = {default_tf: indicators_from_rows(indicators)}
        else:
            ind_map = {tf: indicators_from_rows(vals)
                       for tf, vals in indicators.items()}

    eq = None
    if equity:
        eq = _norm_equity(equity)

    out = {
        "version": SPEC_VERSION,
        "symbol": str(symbol),
        "exchange": str(exchange),
        "periodLabel": str(period_label),
        "defaultTimeframe": default_tf,
        "timeframes": blocks,
        "overlay": {
            "trades": trades_from_rows(trades) if trades else [],
            "zones": zones_from_rows(zones) if zones else [],
        },
        "equity": eq,
        "indicators": ind_map,
        "stats": stats_from_rows(stats) if stats else [],
        "precision": (_spec_precision(blocks) if precision is None
                      else _check_precision(precision)),
        "tz": _check_tz(tz or DEFAULT_TZ),
    }
    if source:
        out["source"] = str(source)
    if title is not None:
        out["title"] = str(title)
    if view is not None:
        out["view"] = norm_view(view)
    if notes:
        out["notes"] = notes_from_rows(notes)
    if zone_opacity is not None:
        out["zoneOpacity"] = _check_opacity(zone_opacity)
    if magnet_px is not None:
        out["magnetPx"] = _check_magnet(magnet_px)
    return out


def _norm_equity(eq) -> dict:
    if isinstance(eq, dict):
        times = eq.get("time", eq.get("t"))
        vals = eq.get("value", eq.get("v"))
        label = eq.get("label", "Equity")
    else:
        rows = list(eq)
        times = [r["time"] if isinstance(r, dict) else r[0] for r in rows]
        vals = [r["value"] if isinstance(r, dict) else r[1] for r in rows]
        label = "Equity"
    return {
        "time": [to_epoch(x) for x in times],
        "value": [float(v) for v in vals],
        "label": str(label),
    }


def _bad_number(v) -> bool:
    if v is None:
        return True
    try:
        return not math.isfinite(float(v))
    except (TypeError, ValueError):
        return True


def validate(s: dict) -> list:
    """Return a list of human-readable problems; empty means valid."""
    problems = []
    if not isinstance(s, dict):
        return ["spec is not an object"]
    tfs = s.get("timeframes") or {}
    if not tfs:
        problems.append("no timeframes")
    for tf, b in tfs.items():
        n = len(b.get("time", []))
        for key in ("open", "high", "low", "close"):
            values = b.get(key, [])
            if len(values) != n:
                problems.append(f"{tf}.{key} length {len(values)} != time {n}")
            elif any(_bad_number(v) for v in values):
                problems.append(f"{tf}.{key} contains null/NaN values")
        if b.get("volume") and len(b["volume"]) != n:
            problems.append(f"{tf}.volume length != time")
        tt = b.get("time", [])
        # the first pair out of strict order decides the message (as the per-index loop did), found in C
        k = next((i for i, (a, c) in enumerate(zip(tt, tt[1:] if isinstance(tt, list) else list(tt)[1:]))
                  if not a < c), None)
        if k is not None:
            problems.append(f"{tf}.time is not ascending" if tt[k] > tt[k + 1]
                            else f"{tf}.time has duplicate timestamps")
    dft = s.get("defaultTimeframe")
    if dft and dft not in tfs:
        problems.append(f"defaultTimeframe {dft!r} not present")
    if s.get("precision") is not None:
        try:
            _check_precision(s["precision"])
        except ValueError as exc:
            problems.append(str(exc))
    if s.get("tz") is not None and s["tz"] not in TIMEZONES:
        problems.append(f"tz must be one of {list(TIMEZONES)}, got {s['tz']!r}")
    if s.get("view") is not None:
        try:
            norm_view(s["view"])
        except (TypeError, ValueError) as exc:
            problems.append(str(exc))
    if s.get("notes") is not None:
        try:
            notes_from_rows(s["notes"])
        except (TypeError, ValueError) as exc:
            problems.append(str(exc))
    for key, check in (("zoneOpacity", _check_opacity), ("magnetPx", _check_magnet)):
        if s.get(key) is not None:
            try:
                check(s[key])
            except ValueError as exc:
                problems.append(str(exc))
    for z in (s.get("overlay") or {}).get("zones") or []:
        if not isinstance(z, dict):
            continue
        try:
            if z.get("opacity") is not None:
                _check_opacity(z["opacity"], "zone opacity")
            if z.get("width") is not None:
                _check_width(z["width"])
            if z.get("style") not in (None, "box", "line"):
                raise ValueError(f"zone style must be 'box' or 'line', got {z['style']!r}")
        except ValueError as exc:
            problems.append(str(exc))
            break

    eq = s.get("equity")
    if eq:
        eq_t, eq_v = eq.get("time", []), eq.get("value", [])
        if len(eq_t) != len(eq_v):
            problems.append(f"equity length {len(eq_v)} != time {len(eq_t)}")
        elif any(_bad_number(v) for v in eq_v):
            problems.append("equity contains null/NaN values")

    for tf, defs in (s.get("indicators") or {}).items():
        n = len((tfs.get(tf) or {}).get("time", []))
        for ind in defs:
            vals = ind.get("values")
            if vals is not None and len(vals) != n:
                name = ind.get("name") or ind.get("type") or "indicator"
                problems.append(f"{tf}.{name} values length {len(vals)} != time {n}")
    return problems


def normalize(s: dict) -> dict:
    """Coerce a hand-written spec into canonical form.

    Accepts ISO-8601 timestamps, compact bar keys (``t/o/h/l/c``) and the
    trade/zone/indicator aliases documented in ``docs/CHART_SPEC.md``, so an
    external system can write a human-friendly JSON file and still get a
    correct page. Returns a new dict; the input is not mutated.
    """
    if not isinstance(s, dict):
        raise TypeError("spec must be an object")
    out = dict(s)

    blocks = {}
    for tf, block in (s.get("timeframes") or {}).items():
        blocks[tf] = (_bars_from_block(block) if isinstance(block, dict)
                      else bars_from_rows(block))
    out["timeframes"] = blocks

    dft = out.get("defaultTimeframe")
    if not dft:
        if not blocks:
            raise ValueError("spec has no timeframes")
        dft = max(blocks, key=lambda k: len(blocks[k]["time"]))
    elif dft not in blocks:
        raise ValueError(f"defaultTimeframe {dft!r} not in timeframes {list(blocks)}")
    out["defaultTimeframe"] = dft

    ov = s.get("overlay") or {}
    out["overlay"] = {
        "trades": trades_from_rows(ov.get("trades") or []),
        "zones": zones_from_rows(ov.get("zones") or []),
    }
    if s.get("equity"):
        out["equity"] = _norm_equity(s["equity"])
    out["stats"] = stats_from_rows(s.get("stats") or [])
    inds = s.get("indicators")
    if inds:
        if isinstance(inds, list):
            out["indicators"] = {dft: indicators_from_rows(inds)}
        else:
            out["indicators"] = {tf: indicators_from_rows(v) for tf, v in inds.items()}

    out["precision"] = (_spec_precision(blocks) if s.get("precision") is None
                        else _check_precision(s["precision"]))
    out["tz"] = _check_tz(s.get("tz") or DEFAULT_TZ)
    if s.get("view") is not None:
        out["view"] = norm_view(s["view"])
    if s.get("notes"):
        out["notes"] = notes_from_rows(s["notes"])
    if s.get("zoneOpacity") is not None:
        out["zoneOpacity"] = _check_opacity(s["zoneOpacity"])
    if s.get("magnetPx") is not None:
        out["magnetPx"] = _check_magnet(s["magnetPx"])
    out["version"] = int(out.get("version") or SPEC_VERSION)
    out.setdefault("symbol", "Chart")
    out.setdefault("exchange", "")
    out.setdefault("periodLabel", "")
    return out


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------
def _resolve_asset(path, default_name):
    if path is not None:
        return Path(path)
    return ASSETS / default_name


def _emit(out_path, *, viewer_path, lib_path, title, spec, spec_url,
          inline_lib, lib_dir, compact) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not viewer_path.exists():
        raise FileNotFoundError(f"viewer template not found: {viewer_path}")
    if not lib_path.exists():
        raise FileNotFoundError(f"chart library not found: {lib_path}")

    if inline_lib:
        payload = base64.b64encode(lib_path.read_bytes()).decode("ascii")
        lib_rel = "data:text/javascript;base64," + payload
    else:
        dst = out.parent / lib_dir / LIB_NAME
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() or dst.stat().st_size != lib_path.stat().st_size:
            shutil.copyfile(lib_path, dst)
        lib_rel = f"{lib_dir}/{LIB_NAME}"

    if spec is None:
        data = "null"
    else:
        if compact:
            spec = dict(spec)
            spec["timeframes"] = encode_timeframes(spec["timeframes"],
                                                   spec.get("precision"))
        # Escape '<' so a value like "</script>" cannot terminate the block.
        data = json.dumps(spec, separators=(",", ":")).replace("<", "\\u003c")

    tpl = viewer_path.read_text(encoding="utf-8")
    safe_title = str(title or "Chart")
    safe_title = safe_title.replace("&", "&amp;").replace("<", "&lt;")
    spec_token = json.dumps(spec_url) if spec_url else "null"
    html = (
        tpl.replace("__TITLE__", safe_title)
        .replace("__LIB__", lib_rel)
        .replace("__SPEC_URL__", spec_token)
        .replace("__DATA__", data)
    )
    out.write_text(html, encoding="utf-8")
    return out


def render(s, out_path, *, title=None, viewer=None, lib=None,
           inline_lib: bool = False, lib_dir: str = "lib",
           normalize_spec: bool = True, compact: bool = False,
           spec_url: str | None = None) -> Path:
    if normalize_spec:
        s = normalize(s)
    if viewer is None and s.get("reviewPresentation"):
        viewer = _resolve_asset(None, "review_viewer.html")
    safe_title = str(title or s.get("title") or s.get("symbol") or "Chart")
    return _emit(out_path, viewer_path=_resolve_asset(viewer, VIEWER_NAME),
                 lib_path=_resolve_asset(lib, LIB_NAME), title=safe_title, spec=s,
                 spec_url=spec_url, inline_lib=inline_lib, lib_dir=lib_dir,
                 compact=compact)


def render_loader(out_path, spec_url, *, title=None, viewer=None, lib=None,
                  inline_lib: bool = False, lib_dir: str = "lib") -> Path:
    """Write a viewer page that fetches its spec JSON from ``spec_url`` at load.

    Useful when the data changes often (the page is regenerated once) or when
    the spec is served by another system alongside the page.
    """
    safe_title = str(title or "Chart")
    return _emit(out_path, viewer_path=_resolve_asset(viewer, VIEWER_NAME),
                 lib_path=_resolve_asset(lib, LIB_NAME), title=safe_title,
                 spec=None, spec_url=spec_url, inline_lib=inline_lib,
                 lib_dir=lib_dir, compact=False)


def render_file(spec_path, out_path, **kw) -> Path:
    s = normalize(json.loads(Path(spec_path).read_text(encoding="utf-8")))
    problems = validate(s)
    if problems:
        raise ValueError("invalid spec: " + "; ".join(problems))
    return render(s, out_path, **kw)


# --------------------------------------------------------------------------
# gallery index
# --------------------------------------------------------------------------
def _page_title(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(4096)
        m = re.search(r"<title>(.*?)</title>", head, re.S)
        if m and m.group(1).strip():
            return m.group(1).strip()
    except OSError:
        pass
    return path.parent.name


def gallery(out_root, *, title="Charts", subtitle="", recurse_dir="setups") -> Path:
    """Write an index.html listing top-level pages and nested catalogs."""
    root = Path(out_root)
    charts = [(p.name, p.name) for p in sorted(root.glob("*.html")) if p.name != "index.html"]
    catalogs = []
    for group in (root, root / recurse_dir):
        if not group.is_dir():
            continue
        for d in sorted(x for x in group.iterdir() if x.is_dir() and x.name != "lib"):
            idx = d / "index.html"
            if idx.exists():
                rel = idx.relative_to(root).as_posix()
                catalogs.append((_page_title(idx), rel))
    def link(name, rel):
        return (f"<li><a href='{_html.escape(rel, quote=True)}'>"
                f"{_html.escape(name)}</a></li>")
    rows = "".join(link(name, rel) for name, rel in charts)
    top = f"<h3>Pages</h3><ul class='plain'>{rows}</ul>" if charts else ""
    crows = "".join(link(name, rel) for name, rel in catalogs)
    cat = f"<h3>Setup catalogs</h3><ul class='plain'>{crows}</ul>" if crows else ""
    etitle, esub = _html.escape(title), _html.escape(subtitle)
    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        f"<title>{etitle}</title><style>"
        "body{background:#0e1117;color:#d1d4dc;font:13px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;"
        "padding:26px;max-width:980px;margin:0 auto}"
        "h1{color:#fff;font-size:20px;font-weight:600}"
        "h2{color:#787b86;font-size:13px;font-weight:400;margin:4px 0 18px}"
        "h3{color:#787b86;font-size:12px;text-transform:uppercase;letter-spacing:.4px;margin-bottom:6px}"
        "ul{list-style:none;padding:0;columns:2;column-gap:30px}"
        "li{margin:2px 0}a{color:#2962ff;text-decoration:none}a:hover{text-decoration:underline}"
        f"</style></head><body><h1>{etitle}</h1><h2>{esub}</h2>{top}{cat}</body></html>"
    )
    dest = root / "index.html"
    dest.write_text(html, encoding="utf-8")
    return dest


# --------------------------------------------------------------------------
# CSV convenience
# --------------------------------------------------------------------------
def _read_rows(path) -> list:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _first_present(fieldnames, *names):
    lower = {f.lower(): f for f in fieldnames}
    for n in names:
        if n in lower:
            return lower[n]
    return None


def _at(cols, index):
    return cols[index] if index < len(cols) else None


def bars_from_csv(path, time=None, open=None, high=None, low=None,
                  close=None, volume=None) -> dict:
    rows = _read_rows(path)
    if not rows:
        return {"time": [], "open": [], "high": [], "low": [], "close": []}
    cols = list(rows[0].keys())
    positional = len(cols) >= 5
    time = time or _first_present(cols, "time", "date", "datetime", "timestamp") or _at(cols, 0)
    open = open or _first_present(cols, "open", "o", "bid_open") or (_at(cols, 1) if positional else None)
    high = high or _first_present(cols, "high", "h", "bid_high") or (_at(cols, 2) if positional else None)
    low = low or _first_present(cols, "low", "l", "bid_low") or (_at(cols, 3) if positional else None)
    close = close or _first_present(cols, "close", "c", "bid_close") or (_at(cols, 4) if positional else None)
    volume = volume or _first_present(cols, "volume", "v", "bid_volume")
    missing = [name for name, col in (("time", time), ("open", open), ("high", high),
                                      ("low", low), ("close", close)) if col is None]
    if missing:
        raise ValueError(
            f"bars CSV {path} is missing columns for {', '.join(missing)}; "
            f"found {cols}")
    return bars_from_rows(rows, time=time, open=open, high=high,
                          low=low, close=close, volume=volume)


def trades_from_csv(path) -> list:
    return trades_from_rows(_read_rows(path))


def equity_from_csv(path) -> dict:
    rows = _read_rows(path)
    if not rows:
        return {"time": [], "value": [], "label": "Equity"}
    cols = list(rows[0].keys())
    time = _first_present(cols, "time", "date", "datetime") or cols[0]
    value = _first_present(cols, "equity", "value", "balance") or cols[-1]
    return {
        "time": [to_epoch(r[time]) for r in rows],
        "value": [float(r[value]) for r in rows],
        "label": "Equity",
    }


_IND_COLORS = ["#e5a93d", "#4fc3f7", "#ba68c8", "#aed581", "#ff8a65"]
_IND_RE = re.compile(r"^([A-Za-z]+)\s*(\d*)$")
_IND_KINDS = {"SMA": "sma", "MA": "sma", "EMA": "ema", "BB": "bb",
              "RSI": "rsi", "MACD": "macd"}
_IND_PERIODS = {"bb": 20, "ema": 20, "sma": 20, "rsi": 14}


def parse_indicators(text, colors=None) -> list:
    """Parse 'SMA50,EMA200,BB20,RSI14,MACD' into indicator definitions.

    A bare ``SMA``/``EMA``/``BB`` defaults to period 20 and ``RSI`` to 14;
    ``MA`` is an alias for ``SMA``; ``MACD`` takes no period. Unsupported
    names raise ``ValueError``.
    """
    if not text:
        return []
    palette = colors or _IND_COLORS
    out = []
    for i, tok in enumerate(x.strip() for x in text.split(",") if x.strip()):
        m = _IND_RE.match(tok)
        kind = _IND_KINDS.get(m.group(1).upper()) if m else None
        if kind is None:
            raise ValueError(
                f"unsupported indicator {tok!r}: use SMA, EMA, BB, RSI or MACD, "
                "optionally with a period (e.g. SMA50, EMA200, BB20, RSI14)")
        defn = {"name": tok, "type": kind, "color": palette[i % len(palette)]}
        if kind in _IND_PERIODS:
            defn["period"] = int(m.group(2)) if m.group(2) else _IND_PERIODS[kind]
        elif m.group(2):
            raise ValueError(f"{tok!r} does not take a period")
        out.append(defn)
    return out


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="chartlab-chart",
                                     description="Render a JSON chart spec to offline HTML.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("render", help="render spec.json -> out.html")
    p.add_argument("spec")
    p.add_argument("out")
    p.add_argument("--title", default=None)
    p.add_argument("--inline-lib", action="store_true",
                   help="embed the chart JS in the HTML (single shareable file)")
    p.add_argument("--compact", action="store_true",
                   help="base64-encode bars (~3x smaller page, not human-readable)")
    p.add_argument("--viewer", default=None)
    p.add_argument("--lib", default=None)

    p = sub.add_parser("loader",
                       help="write a page that fetches its spec JSON from a URL")
    p.add_argument("spec_url")
    p.add_argument("out")
    p.add_argument("--title", default=None)
    p.add_argument("--inline-lib", action="store_true")
    p.add_argument("--viewer", default=None)
    p.add_argument("--lib", default=None)

    p = sub.add_parser("from-csv", help="build a page from bars/trades/equity CSVs")
    p.add_argument("--bars", required=True)
    p.add_argument("--trades", default=None)
    p.add_argument("--equity", default=None)
    p.add_argument("--zones", default=None, help="zones JSON file (list of zone objects)")
    p.add_argument("--stats", default=None, help="stats JSON file (list or object)")
    p.add_argument("--inds", default=None, help='comma list e.g. "SMA50,EMA200,RSI14,MACD"')
    p.add_argument("--symbol", default="")
    p.add_argument("--exchange", default="")
    p.add_argument("--timeframe", default="D1")
    p.add_argument("--period-label", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--inline-lib", action="store_true")
    p.add_argument("--compact", action="store_true")

    p = sub.add_parser("validate", help="validate a spec file")
    p.add_argument("spec")

    args = parser.parse_args(argv)

    if args.cmd == "render":
        s = normalize(json.loads(Path(args.spec).read_text(encoding="utf-8")))
        problems = validate(s)
        if problems:
            print("invalid spec:", *problems, sep="\n  ", file=sys.stderr)
            return 2
        out = render(s, args.out, title=args.title, viewer=args.viewer,
                     lib=args.lib, inline_lib=args.inline_lib, compact=args.compact)
        print(out)
        return 0

    if args.cmd == "loader":
        out = render_loader(args.out, args.spec_url, title=args.title,
                            viewer=args.viewer, lib=args.lib,
                            inline_lib=args.inline_lib)
        print(out)
        return 0

    if args.cmd == "validate":
        s = normalize(json.loads(Path(args.spec).read_text(encoding="utf-8")))
        problems = validate(s)
        if problems:
            print("invalid:", *problems, sep="\n  ")
            return 2
        bars = sum(len(b.get("time", [])) for b in s.get("timeframes", {}).values())
        ov = s.get("overlay", {})
        print(f"ok: {len(s.get('timeframes', {}))} timeframes, {bars} bars, "
              f"{len(ov.get('trades', []))} trades, {len(ov.get('zones', []))} zones")
        return 0

    bars = bars_from_csv(args.bars)
    zones = (zones_from_rows(json.loads(Path(args.zones).read_text(encoding="utf-8")))
             if args.zones else None)
    stats = (stats_from_rows(json.loads(Path(args.stats).read_text(encoding="utf-8")))
             if args.stats else None)
    inds = parse_indicators(args.inds)
    s = spec(
        args.symbol or Path(args.bars).stem,
        {args.timeframe: bars},
        exchange=args.exchange,
        period_label=args.period_label,
        default_tf=args.timeframe,
        trades=trades_from_csv(args.trades) if args.trades else None,
        zones=zones,
        equity=equity_from_csv(args.equity) if args.equity else None,
        indicators=inds or None,
        stats=stats,
    )
    out = render(s, args.out, inline_lib=args.inline_lib, compact=args.compact)
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
