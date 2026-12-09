"""Alerts for the ChartLab Workstation: kept in the workspace, checked by the server on new priceData bars, and sent to
the page (a desktop notification), Telegram, e-mail or a webhook.

Data: priceData only (owner rule, 2026-09-26). Without a live feed an alert fires when new M1 bars land in priceData
(the engine re-checks every ``interval_s`` and the feed re-reads a frame when its file changes), i.e. when a refresh
runs. LIVE (``python run.py serve --live``, owner 2026-12-04): the feed carries priceData's live layer (the FTMO
terminal's closed M1, synced by priceData's ``LiveSync``) and the bar still forming, the engine checks every second, and
a price alert fires INTRABAR, as price touches (owner: "intrabar as it touches"): within about a second of the tick.
Every message names the BAR time that fired it, whether it fired intrabar, and the time it was detected. Live bars are
display and alerts only, never a tested or quoted number.

Rules (one implementation; tests/test_alerts.py, tests/test_round5_alerts.py):

* An alert reads only bars that OPEN at or after ``since`` (default: the moment it was created), never older ones.
* ARMING (2026-12-04): an alert is armed when it is created, resumed, moved or edited (its condition, geometry,
  timeframe, trigger, symbol or list changed). On the M1 bar that holds that moment only price seen AFTER arming
  counts: a high / low beyond the bar's high / low at the engine's first look after arming (live: within about a
  second) and the closes seen since; a cross is measured from the price at that first look. Without that look (no live
  layer, or the minute was already over) the bar is skipped. So an alert never fires on a touch made before it
  existed; at worst a touch inside that one minute is missed. A BAR-CLOSE alert (below) is first judged on the bar of
  its timeframe that holds the arming moment, at that bar's close (always after the arming). ``since`` given
  explicitly (tests, back-checks) arms nothing.

* Three families (``family``):

  ``m1``   price on M1 BID bars, intrabar (a bar's high / low) against the previous bar's close; ``trigger`` touch
           (default: also the M1 bar still forming) or close (complete M1 bars only):

           ========== ==========================================================================
           cross      the price moves through the level: crosses up or crosses down
           cross_up   previous close < level and high >= level
           cross_down previous close > level and low <= level
           above      high >= level (true already when made: fires on the first bar)
           below      low <= level
           enter      zone: previous close outside [low, high] and the bar reaches into it
           exit       zone: previous close inside [low, high] and the bar leaves it (high > high or low < low)
           inside     zone: the bar trades inside [low, high] (high >= its low and low <= its high)
           outside    zone: the bar is wholly outside [low, high]
           move_up    move: the bar's high minus the lowest low of the bars opening in the ``minutes`` before it
                      reaches ``amount`` (pips, or % of that low); the bar's own low is not used (its order inside
                      the bar is unknown)
           move_down  move: the highest high of that window minus the bar's low reaches ``amount``
           move       either
           ========== ==========================================================================

  ``bar``  judged at the CLOSE of a complete ``tf`` bar: ``close_above`` / ``close_below`` (the bar closes beyond the
           level after the one before it did not), every INDICATOR condition and every MULTI-CONDITION alert.
           Indicators (``indicators.py`` = core.js, bit for bit on the same bars): ``a`` against ``b``, each the
           close, a value or an indicator line: cross_up = a > b and a[-1] <= b[-1] (TradingView's crossover),
           cross_down = a < b and a[-1] >= b[-1], cross = either, above = a > b, below = a < b. An indicator is computed
           over the judged bar and at least ``indicators.warmup`` bars before it (the chart computes over the bars it
           loaded; the recursive averages agree to about 1e-9 of the price). A multi-condition alert (2 or 3 parts)
           fires on the first bar where every part holds. A bar is complete when the feed holds it (priceData's
           frames hold complete bars only); LIVE, a bar whose end has passed by ``CLOSE_GRACE_S`` while the live layer
           has been up for ``LIVE_SETTLE_S`` and its M1 data reaches within ``CLOSE_TAIL_S`` of the end is complete
           too ("closed by the clock": Friday's D1 / W1 bar on Friday night, not when Monday's first bar arrives).
  ``time`` a reminder: once at a time, or daily at HH:MM in a zone on chosen weekdays. A time ChartLab was not running
           at fires when it is next checked, marked LATE (one message for every missed time).

* Geometry: ``level`` (a price), ``line`` (two points; extended both ways, its value read at each bar's open time),
  ``zone`` (low, high; ``t1`` / ``t2``: only bars opening inside its time span, and it expires once that span is
  over), ``period`` (the previous complete D1 / W1 / MN bar's high, low, close or mid, or the current period's open:
  ``tf`` + ``level``; a cross is measured against the level in force during the bar, so a gap through it counts; the
  open is judged from the period's second M1 bar), ``indicator`` (``a``, ``b``), ``move`` (``amount``, ``unit`` pips /
  pct, ``minutes``), ``time`` (``at`` | ``daily`` + ``tz`` + ``days``), ``multi`` (``parts``: ``[{cond, geom}]``).
  An alert made from a drawing follows the drawing when it is moved (``AlertStore.sync_drawings``; a fib alert keeps its
  ratio, a position alert its entry / stop / target); a removed drawing leaves the alert on its last geometry, flagged.
* SCOPE: ``{"list": name}`` = one rule over every priceData symbol of a watchlist (period, move, indicator and
  multi-condition alerts), each symbol with its own state (cursor, arming, cooldown, once); a symbol added to the list
  later is armed when the engine first sees it.
* ``repeat``: ``once`` (then ``triggered``; for a list: once per symbol), ``every`` (again after ``cooldown_min``
  minutes of bar time), ``period`` (period levels: at most once per period, per symbol).
* ``hours``: fire only on bars whose open is inside ``from``-``to`` (local time in ``tz``, may wrap midnight) on
  ``days`` (0 = Monday).
* ``trigger`` (m1): a bar that fired intrabar is not fired again when it completes (``touch_bar``); a touch between two
  checks is not missed (the forming bar's high / low hold every tick so far, and a bar that completes is checked whole).
  ``last_t`` advances over COMPLETE bars only.
* LATE (live): a bar reported more than ``LATE_S`` after it ended is marked LATE; bars the live layer inserts or
  revises BEHIND the cursor are checked once and fire LATE (m1 alerts and M1 bar-close alerts).
* Feed health (live): the live layer going down or stale for ``HEALTH_GRACE_S`` sends one "live feed down" message and
  one "back" message, on the channels of the active alerts.
* ``expires``: a wall-clock UTC time; after it the alert is ``expired`` and no longer checked.

Messages: the alert's ``message`` takes placeholders ``{{symbol}} {{tf}} {{price}} {{close}} {{high}} {{low}}
{{level}} {{time}} {{name}} {{cond}} {{list}} {{link}}``; with the webhook format ``message`` the rendered message IS
the body (JSON when it parses, TradingView's way). Each message links to the chart at the bar (``?symbol&tf&t``).

Delivery (round 5 Phase 6): every message for Telegram / e-mail / webhook goes through an OUTBOX on disk
(``outbox.json``): it survives a restart, a failed send is tried again after ``BACKOFF_S`` (5 s, 30 s, 2 min, 10 min,
30 min) and then given up, and ``DIGEST_MIN`` or more messages due on Telegram or e-mail at once go as one digest
(Telegram's rate limits; a webhook gets each one). Quiet hours skip the channels they name (the page and the log still
get the alert). ``events.jsonl`` keeps every fired alert and each channel's result (rotated at ``ROTATE_BYTES``); the
Log reads it. A clean stop sends "ChartLab stopped"; a start after a gap sends "was not running from A to B"; an
optional daily heartbeat says ChartLab is alive.

Secrets (the Telegram token, the SMTP password) live in ``workspace/alerts/config.json`` (the workspace is
git-ignored) or in the environment (``CHARTLAB_TELEGRAM_TOKEN``, ``CHARTLAB_TELEGRAM_CHAT_ID``,
``CHARTLAB_SMTP_PASSWORD``); the page only ever sees whether one is set.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import indicators, pictures, sources, timeframes
from .feeds import seconds as tf_seconds

CONDITIONS = {
    "cross": "crossing", "cross_up": "crossing up", "cross_down": "crossing down", "above": "at or above",
    "below": "at or below", "enter": "entering", "exit": "exiting", "close_above": "closing above",
    "close_below": "closing below", "inside": "inside", "outside": "outside", "move_up": "moving up",
    "move_down": "moving down", "move": "moving", "time": "at", "all": "all of",
}
IND_WORDS = {"cross": "crossing", "cross_up": "crossing up", "cross_down": "crossing down", "above": "above",
             "below": "below"}
PRICE_CONDS = ("cross", "cross_up", "cross_down", "above", "below")
CLOSE_CONDS = ("close_above", "close_below")
FOR_GEOM = {
    "level": PRICE_CONDS + CLOSE_CONDS,
    "line": ("cross", "cross_up", "cross_down") + CLOSE_CONDS,
    "zone": ("enter", "exit", "inside", "outside"),
    "period": PRICE_CONDS + CLOSE_CONDS,
    "indicator": PRICE_CONDS,
    "move": ("move_up", "move_down", "move"),
    "time": ("time",),
    "multi": ("all",),
}
PART_KINDS = ("level", "line", "zone", "period", "indicator", "move")       # what a multi-condition alert combines
LIST_KINDS = ("period", "indicator", "move", "multi")                        # what a watchlist alert can be
PERIOD_TFS = ("D1", "W1", "MN")
PERIOD_LEVELS = {"high": "previous {tf} high", "low": "previous {tf} low", "close": "previous {tf} close",
                 "mid": "previous {tf} mid", "open": "{tf} open"}
CHANNELS = ("app", "telegram", "email", "webhook")
EXTERNAL = ("telegram", "email", "webhook")
DIGEST_CHANNELS = ("telegram", "email")
TRIGGERS = ("touch", "close")
REPEATS = ("once", "every", "period")
WEBHOOK_FORMATS = ("json", "message", "discord", "slack", "ntfy")
ZONES = {"MYT": "MYT", "UTC": "UTC", "server": "FTMO server", "Europe/London": "London",
         "America/New_York": "New York", "Europe/Berlin": "Frankfurt", "Asia/Tokyo": "Tokyo",
         "Australia/Sydney": "Sydney"}
SOUNDS = ("beep", "chime", "bell", "alarm")
PLACEHOLDERS = ("symbol", "tf", "price", "close", "high", "low", "level", "time", "name", "cond", "list", "link")
HEALTH_GRACE_S = 60
LATE_S = 90                     # live mode: a bar reported this long after it ended is marked LATE in the message
TIME_GRACE_S = 120              # a reminder noticed this long after its time is marked LATE
CLOSE_GRACE_S = 30              # live: a bar this long past its end, with no bar after it yet, is closed by the clock
CLOSE_TAIL_S = 15 * 60          # ... if its M1 data reaches within this of its end (a market shut early, not a gap)
LIVE_SETTLE_S = 120             # ... and the live layer has been up this long (a reopened terminal is repaired first)
ARM_LATE_S = 120                # a watchlist symbol first seen this long after the alert was armed is armed then
LEVEL_KINDS = ("horizontal-line", "horizontal-ray", "price-label", "price-note")
LINE_KINDS = ("trend-line", "ray", "extended-line", "info-line", "trend-angle")
ZONE_KINDS = ("rectangle",)
FIB_KINDS = ("fib-retracement",)
POSITION_KINDS = ("long-position", "short-position")
TZ_OFF = {"UTC": 0, "MYT": 8 * 3600}
MAX_EVENTS = 500
ROTATE_BYTES = 5_000_000        # events.jsonl is rotated to events.1.jsonl past this size (one old file kept)
BACKOFF_S = (5, 30, 120, 600, 1800)       # a failed send is tried again after these delays, then given up
DIGEST_MIN = 3                  # this many messages due on Telegram / e-mail at once go as one digest
GAP_S = 600                     # a start this long after the last sign of life reports the gap
ALIVE_EVERY_S = 60
STOP_SEND_S = 8                 # a clean stop waits at most this long for its "ChartLab stopped" messages
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_]+)\s*\}\}")
HHMM = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")
ARM_KEYS = ("symbol", "scope", "cond", "geom", "tf", "trigger")   # an edit of one of these re-arms the alert
SETTINGS = ("symbol", "scope", "cond", "geom", "tf", "trigger", "repeat", "cooldown_min", "message", "channels",
            "expires", "label", "hours", "sound", "chart_tf")
PICTURE_CHANNELS = ("telegram", "email")  # Q4 (round 6): the webhook stays text


class AlertError(ValueError):
    """A request the alert store refuses: the message says why."""


class SendError(RuntimeError):
    pass


def _now() -> float:
    return time.time()


def fmt_time(t, tz: str = "MYT") -> str:
    if t is None:
        return "-"
    off = TZ_OFF.get(tz, 0)
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(int(t) + off)) + (" " + tz)


def family(a: dict) -> str:
    """``m1`` (price on M1, touch or close), ``bar`` (at the close of a ``tf`` bar) or ``time``."""
    kind = a["geom"]["kind"]
    if kind == "time":
        return "time"
    if kind in ("indicator", "multi") or a["cond"] in CLOSE_CONDS:
        return "bar"
    return "m1"


def _rearm(a: dict, now: float | None = None) -> None:
    """Arm the alert at ``now`` (see ARMING in the module docstring): only bars from now on, and on the bar holding
    ``now`` only price seen after it. Every symbol's state starts again."""
    now = _now() if now is None else now
    a["armed"], a["arm"] = int(now), None
    a["since"] = max(a.get("since") or 0, int(now // 60 * 60))
    a["last_t"], a["touch_bar"], a["next_ok"], a["period_key"] = None, None, None, None
    a["per"] = {}
    a.pop("error", None)
    if a["geom"]["kind"] == "time":
        a["next_at"] = next_time(a["geom"], now)


# ---------------------------------------------------------------------------------------------------- clock helpers
def _hhmm(v, what: str) -> str:
    """``"8:5"`` / ``"08:05"`` -> ``"08:05"``; refuses anything else."""
    m = HHMM.match(str(v if v is not None else ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise AlertError(f"{what} must be HH:MM (24 h), got {v!r}")
    return "%02d:%02d" % (int(m.group(1)), int(m.group(2)))


def _mins(hhmm: str) -> int:
    hh, mm = hhmm.split(":")
    return int(hh) * 60 + int(mm)


def _zone(v) -> str:
    tz = str(v or "MYT")
    if tz not in ZONES:
        raise AlertError(f"time zone must be one of {', '.join(ZONES)}")
    return tz


def _days(v) -> list:
    if v in (None, ""):
        return list(range(7))
    try:
        out = sorted({int(x) for x in v})
    except (TypeError, ValueError):
        raise AlertError("days must be a list of weekday numbers (0 = Monday)") from None
    if not out or out[0] < 0 or out[-1] > 6:
        raise AlertError("days must be weekday numbers 0 (Monday) .. 6 (Sunday), at least one")
    return out


def local_fields(t, tz: str):
    """(weekday 0 = Monday, minute of the day, date) of UTC epoch second(s) ``t`` in zone ``tz``: arrays (the dates
    as a DatetimeIndex) for an array, plain values for a number."""
    arr = np.atleast_1d(np.asarray(t, dtype=np.int64))
    idx = pd.DatetimeIndex(pd.to_datetime(arr, unit="s"))
    if tz == "UTC":
        loc = idx
    elif tz == "MYT":
        loc = idx + pd.Timedelta(hours=8)
    elif tz == "server":
        loc = pd.DatetimeIndex(sources.utc_to_ftmo_server(idx))
    else:
        loc = idx.tz_localize("UTC").tz_convert(tz).tz_localize(None)
    wd, mins = np.asarray(loc.dayofweek), np.asarray(loc.hour * 60 + loc.minute)
    if np.ndim(t):
        return wd, mins, loc.normalize()
    return int(wd[0]), int(mins[0]), loc[0].date()


def utc_of(d: date, hhmm: str, tz: str) -> int:
    """UTC epoch seconds of the wall time ``d hh:mm`` in zone ``tz`` (in a DST jump: the reading before it)."""
    hh, mm = (int(x) for x in hhmm.split(":"))
    naive = int((datetime(d.year, d.month, d.day, hh, mm) - datetime(1970, 1, 1)).total_seconds())
    if tz == "UTC":
        return naive
    if tz == "MYT":
        return naive - 8 * 3600
    if tz == "server":                      # FTMO server time: priceData's clock rule (sources), never a hand offset
        u = sources.ftmo_server_to_utc(pd.DatetimeIndex([pd.Timestamp(naive, unit="s")]))
        return int(pd.DatetimeIndex(u).asi8[0] // 1_000_000_000)
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=ZoneInfo(tz)).timestamp())


def in_hours(hours: dict | None, t):
    """Whether bar opens ``t`` (UTC) fall inside a schedule (``from``-``to`` local, wrapping midnight, on ``days``)."""
    if not hours:
        return np.ones(np.shape(t), bool) if np.ndim(t) else True
    wd, mins, _ = local_fields(t, hours["tz"])
    f, to = _mins(hours["from"]), _mins(hours["to"])
    mins = np.asarray(mins)
    inside = (mins >= f) & (mins < to) if f < to else (mins >= f) | (mins < to)
    ok = inside & np.isin(wd, hours["days"])
    return ok if np.ndim(t) else bool(ok)


def next_time(g: dict, after: float):
    """The first time of a time geometry strictly after ``after`` (UTC seconds), or None (a single time passed)."""
    if "at" in g:
        return int(g["at"]) if g["at"] > after else None
    _, _, d0 = local_fields(int(after), g["tz"])
    for k in range(-1, 9):                                   # calendar dates, never "+24 h" (a DST day is 23 / 25 h)
        d = d0 + timedelta(days=k)
        if d.weekday() not in g["days"]:
            continue
        u = utc_of(d, g["daily"], g["tz"])
        if u > after:
            return u
    return None


# ---------------------------------------------------------------------------------------------------- geometry
def geom_from_drawing(d: dict, part: dict | None = None) -> dict:
    """A saved drawing (the plugin's JSON, times in UTC) -> an alert geometry; refuses kinds an alert cannot follow.
    ``part``: ``{"ratio": r}`` for a fib level (the plugin's own reading: level 0 at the second point, 1 at the
    first, ``reverse`` swaps them), ``{"which": "entry" | "stop" | "target"}`` for a long / short position (entry =
    its first point, stop / target at ``style.stopLevel`` / ``profitLevel`` from it), ``{"span": true}`` for a
    rectangle's own time span."""
    kind, pts, part = d.get("kind"), d.get("points") or [], part or {}
    try:
        if kind in LEVEL_KINDS and pts:
            return {"kind": "level", "price": float(pts[0]["price"])}
        if kind in LINE_KINDS and len(pts) >= 2:
            g = {"kind": "line", "t1": int(pts[0]["time"]), "p1": float(pts[0]["price"]),
                 "t2": int(pts[1]["time"]), "p2": float(pts[1]["price"])}
            return g if g["t1"] != g["t2"] else {"kind": "level", "price": g["p2"]}
        if kind in ZONE_KINDS and len(pts) >= 2:
            a, b = float(pts[0]["price"]), float(pts[1]["price"])
            g = {"kind": "zone", "low": min(a, b), "high": max(a, b)}
            if part.get("span"):
                t1, t2 = sorted((int(pts[0]["time"]), int(pts[1]["time"])))
                if t2 > t1:
                    g.update(t1=t1, t2=t2)
            return g
        if kind in FIB_KINDS and len(pts) >= 2 and "ratio" in part:
            r = float(part["ratio"])
            p0, p1 = float(pts[0]["price"]), float(pts[1]["price"])
            u, x = (p0, p1) if (d.get("style") or {}).get("reverse") else (p1, p0)
            return {"kind": "level", "price": u + r * (x - u)}
        if kind in POSITION_KINDS and pts and part.get("which") in ("entry", "stop", "target"):
            st = d.get("style") or {}
            entry, side = float(pts[0]["price"]), (1 if kind == "long-position" else -1)
            span = abs(float(pts[1]["price"]) - entry) if len(pts) > 1 else 0.0
            stop_d = float(st["stopLevel"]) if st.get("stopLevel") is not None else span
            prof_d = float(st["profitLevel"]) if st.get("profitLevel") is not None else span
            price = {"entry": entry, "stop": entry - side * stop_d, "target": entry + side * prof_d}[part["which"]]
            if price > 0:
                return {"kind": "level", "price": price}
    except (KeyError, TypeError, ValueError):
        pass
    raise AlertError(f"an alert can follow a horizontal line / ray, a trend line / ray, a rectangle, a fib level or a "
                     f"position's entry / stop / target, not {kind!r}" + (f" ({part})" if part else ""))


def _src(s) -> dict:
    if not isinstance(s, dict) or s.get("src") not in ("close", "value", "ind"):
        raise AlertError("an indicator side is {src: close} | {src: value, value} | {src: ind, id, params, key}")
    if s["src"] == "close":
        return {"src": "close"}
    if s["src"] == "value":
        try:
            v = float(s["value"])
        except (KeyError, TypeError, ValueError):
            raise AlertError("a value side needs a number") from None
        if not math.isfinite(v):
            raise AlertError("a value side needs a finite number")
        return {"src": "value", "value": v}
    try:
        return {"src": "ind", **indicators.check_spec(s)}
    except indicators.IndicatorError as exc:
        raise AlertError(str(exc)) from None


def check_geom(g, *, nested: bool = False) -> dict:
    if not isinstance(g, dict) or g.get("kind") not in FOR_GEOM:
        raise AlertError("geometry must be {kind: level | line | zone | period | indicator | move | time | multi, ...}")
    kind = g["kind"]
    if nested and kind not in PART_KINDS:
        raise AlertError(f"a multi-condition alert combines {', '.join(PART_KINDS)} conditions, not {kind}")
    try:
        if kind == "level":
            out = {"kind": "level", "price": float(g["price"])}
            ok = out["price"] > 0
        elif kind == "line":
            out = {"kind": "line", "t1": int(g["t1"]), "p1": float(g["p1"]), "t2": int(g["t2"]), "p2": float(g["p2"])}
            ok = out["t1"] != out["t2"] and out["p1"] > 0 and out["p2"] > 0
        elif kind == "zone":
            lo, hi = float(g["low"]), float(g["high"])
            out = {"kind": "zone", "low": min(lo, hi), "high": max(lo, hi)}
            ok = out["low"] > 0 and out["high"] > out["low"]
            if g.get("t1") not in (None, "") or g.get("t2") not in (None, ""):
                t1, t2 = int(g["t1"]), int(g["t2"])
                ok = ok and t2 > t1
                out.update(t1=t1, t2=t2)
        elif kind == "period":
            out = {"kind": "period", "tf": str(g.get("tf") or "D1").upper(), "level": str(g.get("level") or "high")}
            if out["tf"] not in PERIOD_TFS or out["level"] not in PERIOD_LEVELS:
                raise AlertError(f"a period level is tf {' / '.join(PERIOD_TFS)} + level "
                                 f"{' / '.join(PERIOD_LEVELS)}")
            ok = True
        elif kind == "indicator":
            out = {"kind": "indicator", "a": _src(g.get("a")), "b": _src(g.get("b"))}
            if "ind" not in (out["a"]["src"], out["b"]["src"]):
                raise AlertError("an indicator alert needs an indicator on one side (price against a level is a "
                                 "level alert)")
            ok = True
        elif kind == "move":
            out = {"kind": "move", "amount": float(g["amount"]), "unit": str(g.get("unit") or "pips"),
                   "minutes": int(g["minutes"])}
            ok = out["amount"] > 0 and out["unit"] in ("pips", "pct") and 1 <= out["minutes"] <= 7 * 1440
            if out["unit"] == "pct" and out["amount"] >= 100:
                ok = False
        elif kind == "time":
            if g.get("at") not in (None, ""):
                out = {"kind": "time", "at": int(g["at"])}
            else:
                out = {"kind": "time", "daily": _hhmm(g.get("daily"), "a daily time"), "tz": _zone(g.get("tz")),
                       "days": _days(g.get("days"))}
            ok = True
        else:
            parts = g.get("parts")
            if not isinstance(parts, list) or not 2 <= len(parts) <= 3:
                raise AlertError("a multi-condition alert has 2 or 3 parts")
            out = {"kind": "multi", "parts": []}
            for p in parts:
                if not isinstance(p, dict):
                    raise AlertError("each part is {cond, geom}")
                pg = check_geom(p.get("geom"), nested=True)
                pc = p.get("cond") or ("cross" if "cross" in FOR_GEOM[pg["kind"]] else "")
                if pc not in FOR_GEOM[pg["kind"]]:
                    raise AlertError(f"a {pg['kind']} part takes {', '.join(FOR_GEOM[pg['kind']])}, not {pc or '-'}")
                out["parts"].append({"cond": pc, "geom": pg})
            ok = True
    except AlertError:
        raise
    except (KeyError, TypeError, ValueError):
        raise AlertError(f"bad {kind} geometry: {g}") from None
    if not ok or not all(np.isfinite(v) for v in out.values() if isinstance(v, float)):
        raise AlertError(f"bad {kind} geometry: {g}")
    return out


def level_at(g: dict, t):
    """The geometry's level at UTC time(s) t (a level, or the line's value there)."""
    t = np.asarray(t, dtype=np.float64)
    if g["kind"] == "level":
        return np.full(t.shape, g["price"])
    return g["p1"] + (g["p2"] - g["p1"]) * (t - g["t1"]) / (g["t2"] - g["t1"])


def hits(cond: str, g: dict, t, h, l, c, prev_t, prev_c, *, lv=None, lp=None) -> np.ndarray:
    """Indices of the bars (arrays t, h, l, c; the bar before them closed at prev_c, opened at prev_t) that meet the
    condition. Price conditions read each bar's high / low; close conditions are handed the timeframe's bars.
    ``lv`` / ``lp``: the level at each bar / at the bar before it, when the caller knows it (a period level)."""
    t, h, l, c = (np.asarray(a, dtype=np.float64) for a in (t, h, l, c))
    if not len(t):
        return np.zeros(0, dtype=np.int64)
    pc = np.concatenate([[prev_c if prev_c is not None else np.nan], c[:-1]])
    if g["kind"] == "zone":
        lo, hi = g["low"], g["high"]
        with np.errstate(invalid="ignore"):
            inside_prev = (pc >= lo) & (pc <= hi)
            outside_prev = (pc < lo) | (pc > hi)
        if cond == "enter":
            m = outside_prev & (h >= lo) & (l <= hi)
        elif cond == "exit":
            m = inside_prev & ((h > hi) | (l < lo))
        elif cond == "inside":
            m = (h >= lo) & (l <= hi)
        elif cond == "outside":
            m = (h < lo) | (l > hi)
        else:
            raise AlertError(f"a zone takes enter / exit / inside / outside, not {cond}")
        if "t1" in g:
            m = m & (t >= g["t1"]) & (t < g["t2"])
        return np.flatnonzero(m)
    if lv is None:
        lv = level_at(g, t)
        pt = np.concatenate([[prev_t if prev_t is not None else t[0]], t[:-1]])
        lp = level_at(g, pt)
    lv = np.asarray(lv, dtype=np.float64)
    lp = lv if lp is None else np.asarray(lp, dtype=np.float64)
    with np.errstate(invalid="ignore"):
        up, dn = (pc < lp) & (h >= lv), (pc > lp) & (l <= lv)
        if cond == "cross":
            m = up | dn
        elif cond == "cross_up":
            m = up
        elif cond == "cross_down":
            m = dn
        elif cond == "above":
            m = h >= lv
        elif cond == "below":
            m = l <= lv
        elif cond == "close_above":
            m = (pc <= lp) & (c > lv)
        elif cond == "close_below":
            m = (pc >= lp) & (c < lv)
        else:
            raise AlertError(f"unknown condition {cond!r}")
    return np.flatnonzero(m)


def range_ext(x: np.ndarray, a: np.ndarray, b: np.ndarray, fn) -> np.ndarray:
    """``fn``-reduction (np.minimum / np.maximum) of ``x[a[k]:b[k]]`` for every k, nan where a window is empty: plain
    slices for a few windows, a sparse table over the part of ``x`` the windows touch for many."""
    a, b = np.asarray(a, dtype=np.int64), np.asarray(b, dtype=np.int64)
    out = np.full(len(a), np.nan)
    ok = b > a
    if not ok.any():
        return out
    if ok.sum() <= 16:
        for k in np.flatnonzero(ok):
            out[k] = fn.reduce(x[a[k]:b[k]])
        return out
    base, top = int(a[ok].min()), int(b[ok].max())
    xs = np.asarray(x[base:top], dtype=np.float64)
    aa, bb = a[ok] - base, b[ok] - base
    lens = bb - aa
    table, k = [xs], 1
    while (1 << k) <= int(lens.max()):
        prev, half = table[-1], 1 << (k - 1)
        table.append(fn(prev[:-half], prev[half:]))
        k += 1
    kk = np.floor(np.log2(lens)).astype(np.int64)
    res = np.empty(len(aa))
    for k in np.unique(kk):
        m = kk == k
        res[m] = fn(table[k][aa[m]], table[k][bb[m] - (1 << int(k))])
    out[ok] = res
    return out


def move_hits(cond: str, g: dict, fr, t, h, l, pip: float) -> np.ndarray:
    """Indices of the bars (times t, highs h, lows l; each judged against the bars of ``fr`` that open in the
    ``minutes`` before it) that meet a move condition. Up: high - the window's lowest low >= amount (pips, or % of
    that low); down: the window's highest high - low >= amount. An empty window (a gap) never fires."""
    t = np.asarray(t, dtype=np.int64)
    h, l = np.asarray(h, dtype=np.float64), np.asarray(l, dtype=np.float64)
    if not len(t):
        return np.zeros(0, dtype=np.int64)
    a = np.searchsorted(fr.t, t - 60 * g["minutes"], side="left")
    b = np.searchsorted(fr.t, t, side="left")                 # strictly before the judged bar
    lo_w, hi_w = range_ext(fr.l, a, b, np.minimum), range_ext(fr.h, a, b, np.maximum)
    with np.errstate(invalid="ignore"):
        up, dn = h - lo_w, hi_w - l
        if g["unit"] == "pct":
            up_ok, dn_ok = up >= g["amount"] / 100.0 * lo_w, dn >= g["amount"] / 100.0 * hi_w
        else:
            thr = g["amount"] * pip * (1 - 1e-12)                # 10 pips of 0.0001 is 0.001 even in binary
            up_ok, dn_ok = up >= thr, dn >= thr
    m = up_ok if cond == "move_up" else dn_ok if cond == "move_down" else (up_ok | dn_ok)
    return np.flatnonzero(m)


def _fmt(v, digits) -> str:
    return "" if v is None or not np.isfinite(v) else f"{v:.{digits}f}"


def _src_label(s: dict) -> str:
    if s["src"] == "close":
        return "close"
    if s["src"] == "value":
        return f"{s['value']:g}"
    return indicators.label(s)


def _what(cond: str, g: dict, digits: int) -> str:
    kind = g["kind"]
    if kind == "indicator":
        return f"{_src_label(g['a'])} {IND_WORDS.get(cond, cond)} {_src_label(g['b'])}"
    word = CONDITIONS.get(cond, cond)
    if kind == "level":
        return f"{word} {g['price']:.{digits}f}"
    if kind == "zone":
        return f"{word} {g['low']:.{digits}f} - {g['high']:.{digits}f}" + (" (its time span)" if "t1" in g else "")
    if kind == "line":
        return f"{word} trend line"
    if kind == "period":
        return f"{word} {PERIOD_LEVELS[g['level']].format(tf=g['tf'])}"
    if kind == "move":
        amt = f"{g['amount']:g}" + (" pips" if g["unit"] == "pips" else "%")
        return f"{word} {amt} within {g['minutes']} min"
    return word


def describe(a: dict, digits: int = 5) -> str:
    g, cond = a["geom"], a["cond"]
    src = f" ({a['label']})" if a.get("label") else ""
    if g["kind"] == "time":
        if "at" in g:
            return f"Reminder {fmt_time(g['at'], 'MYT')}{src}"
        dd = g["days"]
        days = ("every day" if len(dd) == 7 else "Mon-Fri" if dd == [0, 1, 2, 3, 4] else
                ",".join("Mon Tue Wed Thu Fri Sat Sun".split()[d] for d in dd))
        who = f" {a['symbol']}" if a.get("symbol") else ""
        return f"Reminder{who} {g['daily']} {ZONES.get(g['tz'], g['tz'])} {days}{src}"
    who = f"Watchlist {a['scope']['list']}" if a.get("scope") else a["symbol"]
    tf = f" {a.get('tf')}" if family(a) == "bar" else ""
    if g["kind"] == "multi":
        return f"{who}{tf}: all of ({'; '.join(_what(p['cond'], p['geom'], digits) for p in g['parts'])}){src}"
    return f"{who}{tf} {_what(cond, g, digits)}{src}"


def render(template: str, ctx: dict) -> str:
    """``{{name}}`` placeholders filled from ``ctx`` (an unknown one is left as it is)."""
    return PLACEHOLDER.sub(lambda m: str(ctx[m.group(1).lower()]) if m.group(1).lower() in ctx else m.group(0),
                           template or "")


# ---------------------------------------------------------------------------------------------------- senders
def _redact(msg: str, *secret_values) -> str:
    for s in secret_values:
        if s:
            msg = msg.replace(s, "***")
    return msg


def _post(url: str, body: bytes, headers: dict, timeout: float = 15.0) -> bytes:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - the owner's own configured endpoint
        return r.read()


def multipart(fields: dict, files: list) -> tuple:
    """(body, content type) of a multipart/form-data request: ``fields`` {name: text}, ``files`` [(name, filename,
    bytes, content type)]. Stdlib only."""
    boundary = "chartlab" + secrets.token_hex(12)
    out = []
    for k, v in fields.items():
        out += [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n".encode("utf-8"),
                str(v).encode("utf-8"), b"\r\n"]
    for name, fname, data, ctype in files:
        out += [f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{fname}\"\r\n"
                f"Content-Type: {ctype}\r\n\r\n".encode("utf-8"), bytes(data), b"\r\n"]
    out.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


class _PictureRefused(SendError):
    """Telegram answered a picture with an HTTP error (the text can still go)."""


def _telegram_call(base: str, token: str, method: str, body: bytes, ctype: str, timeout: float) -> dict:
    try:
        raw = _post(f"{base}/bot{token}/{method}", body, {"Content-Type": ctype}, timeout)
        out = json.loads(raw.decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = ""
        with exc:                                                # its response closed now, not by the garbage collector
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("description", "")
            except Exception:                                    # noqa: BLE001
                pass
        # a picture Telegram REFUSES (4xx: too big, bad photo) lets the text go alone; a 5xx is tried again later
        err = _PictureRefused if method != "sendMessage" and 400 <= exc.code < 500 else SendError
        raise err(_redact(f"Telegram HTTP {exc.code} {detail}".strip(), token)) from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SendError(_redact(f"Telegram: {exc}", token)) from None
    if not out.get("ok"):
        err = _PictureRefused if method != "sendMessage" else SendError
        raise err(_redact(f"Telegram: {out.get('description') or out}", token))
    return out


def _pictures_word(n: int) -> str:
    return "picture" if n == 1 else f"{n} pictures"


def send_telegram(cfg: dict, text: str, timeout: float = 15.0, pictures=None, captions=None) -> str:
    """The message; with ``pictures`` (PNG paths, round 6) also the chart picture(s): one picture with the message
    as its caption when it fits Telegram's 1,024 characters, else the text first and then the picture (or an album of
    up to 10). A refused picture never stops the text: the result says so ("sent; picture refused: ...")."""
    token, chat = cfg.get("token"), str(cfg.get("chat_id") or "").strip()
    if not token or not chat:
        raise SendError("Telegram needs a bot token and a chat id (Alerts > Channels)")
    base = (cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
    pics = [Path(x) for x in (pictures or [])][:pictures_max()]
    caps = list(captions or [])

    def message():
        _telegram_call(base, token, "sendMessage",
                       json.dumps({"chat_id": chat, "text": text[:4096], "disable_web_page_preview": True}).encode("utf-8"),
                       "application/json", timeout)

    if not pics:
        message()
        return "sent"
    try:
        datas = [x.read_bytes() for x in pics]
    except OSError as exc:
        message()
        return f"sent; picture not read: {exc}"
    if len(datas) == 1 and len(text) <= 1024:
        body, ctype = multipart({"chat_id": chat, "caption": text}, [("photo", "chart.png", datas[0], "image/png")])
        try:
            _telegram_call(base, token, "sendPhoto", body, ctype, timeout)
            return "sent + picture"
        except _PictureRefused as exc:
            message()
            return f"sent; picture refused: {exc}"
    message()
    try:
        if len(datas) == 1:
            cap = (caps[0] if caps else text.split("\n", 1)[0])[:1024]
            body, ctype = multipart({"chat_id": chat, "caption": cap}, [("photo", "chart.png", datas[0], "image/png")])
            _telegram_call(base, token, "sendPhoto", body, ctype, timeout)
        else:
            media = [{"type": "photo", "media": f"attach://p{i}", **({"caption": caps[i][:1024]} if i < len(caps) else {})}
                     for i in range(len(datas))]
            body, ctype = multipart({"chat_id": chat, "media": json.dumps(media)},
                                    [(f"p{i}", f"chart{i}.png", d, "image/png") for i, d in enumerate(datas)])
            _telegram_call(base, token, "sendMediaGroup", body, ctype, timeout)
    except SendError as exc:                                     # the text went: never sent twice by a retry
        return f"sent; {_pictures_word(len(datas))} failed: {exc}"
    return f"sent + {_pictures_word(len(datas))}"


def pictures_max() -> int:
    return pictures.MAX_PER_MESSAGE


def telegram_chats(cfg: dict) -> list:
    """The chats that recently messaged the bot (getUpdates): send your bot any message first, then pick yours."""
    token = cfg.get("token")
    if not token:
        raise SendError("set the bot token first")
    base = (cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/bot{token}/getUpdates", timeout=15) as r:   # noqa: S310
            body = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        if isinstance(exc, urllib.error.HTTPError):             # a 401 for a wrong token: its response closed now
            exc.close()
        raise SendError(_redact(f"Telegram: {exc}", token)) from None
    if not body.get("ok"):
        raise SendError(_redact(f"Telegram: {body.get('description') or body}", token))
    chats = {}
    for u in body.get("result") or []:
        m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        ch = m.get("chat") or {}
        if "id" in ch:
            name = ch.get("title") or " ".join(x for x in (ch.get("first_name"), ch.get("last_name")) if x) or \
                ch.get("username") or str(ch["id"])
            chats[ch["id"]] = {"id": ch["id"], "name": name, "type": ch.get("type")}
    return list(chats.values())


def send_email(cfg: dict, subject: str, text: str, timeout: float = 20.0, pictures=None) -> str:
    host, to = cfg.get("host"), cfg.get("to")
    if not host or not to:
        raise SendError("e-mail needs an SMTP host and a recipient (Alerts > Channels)")
    port, sec = int(cfg.get("port") or 587), (cfg.get("security") or "starttls").lower()
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, cfg.get("from") or cfg.get("user") or "chartlab@localhost", to
    msg.set_content(text)
    attached, note = 0, ""
    for i, x in enumerate(list(pictures or [])[:pictures_max()]):      # the chart picture(s) attached (round 6)
        try:
            msg.add_attachment(Path(x).read_bytes(), maintype="image", subtype="png", filename=f"chartlab_chart{i + 1}.png")
            attached += 1
        except OSError as exc:
            note = f"; picture not read: {exc}"
    try:
        if sec == "ssl":
            s = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(host, port, timeout=timeout)
            if sec == "starttls":
                s.starttls(context=ssl.create_default_context())
        try:
            if cfg.get("user"):
                s.login(cfg["user"], cfg.get("password") or "")
            s.send_message(msg)
        finally:
            try:
                s.quit()
            except Exception:                                    # noqa: BLE001
                pass
    except (smtplib.SMTPException, OSError, ssl.SSLError) as exc:
        raise SendError(_redact(f"e-mail: {exc}", cfg.get("password"))) from None
    return (f"sent + {_pictures_word(attached)}" if attached else "sent") + note


def send_webhook(cfg: dict, text: str, payload: dict, timeout: float = 15.0) -> str:
    url = cfg.get("url")
    if not url or not str(url).startswith(("http://", "https://")):
        raise SendError("the webhook needs an http(s) URL (Alerts > Channels)")
    fmt = (cfg.get("format") or "json").lower()
    if fmt == "discord":
        body, headers = json.dumps({"content": text}).encode("utf-8"), {"Content-Type": "application/json"}
    elif fmt == "slack":
        body, headers = json.dumps({"text": text}).encode("utf-8"), {"Content-Type": "application/json"}
    elif fmt == "ntfy":
        body, headers = text.encode("utf-8"), {"Title": "ChartLab alert", "Content-Type": "text/plain; charset=utf-8"}
    elif fmt == "message":                    # TradingView's way: the alert's own message is the body
        raw = str(payload.get("message") or text)
        try:
            json.loads(raw)
            ctype = "application/json"
        except ValueError:
            ctype = "text/plain; charset=utf-8"
        body, headers = raw.encode("utf-8"), {"Content-Type": ctype}
    else:
        body = json.dumps({"text": text, "content": text, "alert": payload}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    try:
        _post(url, body, headers, timeout)
    except urllib.error.HTTPError as exc:
        exc.close()                                              # its response closed now, not by the garbage collector
        raise SendError(f"webhook HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise SendError(f"webhook: {exc}") from None
    return "sent"


def send(channel: str, conf: dict, subject: str, text: str, payload: dict | None = None,
         timeout: float | None = None, pictures=None, captions=None) -> str:
    """One message on one channel. ``pictures``: PNG paths for Telegram and e-mail (round 6); the webhook ignores
    them."""
    kw = {} if timeout is None else {"timeout": timeout}
    if channel == "telegram":
        return send_telegram(conf, text, pictures=pictures, captions=captions, **kw)
    if channel == "email":
        return send_email(conf, subject, text, pictures=pictures, **kw)
    if channel == "webhook":
        return send_webhook(conf, text, payload or {}, **kw)
    raise SendError(f"unknown channel {channel!r}")


# ---------------------------------------------------------------------------------------------------- store
DEFAULT_CONFIG = {
    "tz": "MYT", "interval_s": 15, "link": True, "notify_stop": True,
    "telegram": {"enabled": False, "token": "", "chat_id": "", "api_base": ""},
    "email": {"enabled": False, "host": "", "port": 587, "security": "starttls", "user": "", "password": "",
              "from": "", "to": ""},
    "webhook": {"enabled": False, "url": "", "format": "json"},
    "pictures": {"telegram": True, "email": True},     # a chart picture when a browser is found (round 6)
    "quiet": {"enabled": False, "from": "23:00", "to": "07:00", "tz": "MYT", "channels": ["telegram", "email"]},
    "heartbeat": {"enabled": False, "at": "08:00", "tz": "MYT", "channels": ["telegram"]},
    "presets": [],
}
SECRETS = (("telegram", "token"), ("email", "password"))
ENV = {("telegram", "token"): "CHARTLAB_TELEGRAM_TOKEN", ("telegram", "chat_id"): "CHARTLAB_TELEGRAM_CHAT_ID",
       ("email", "password"): "CHARTLAB_SMTP_PASSWORD"}


def _channels(v, allowed=CHANNELS, default=("app",)) -> list:
    if v is None:
        return list(default)
    if not isinstance(v, (list, tuple)):
        raise AlertError("channels must be a list")
    out = [c for c in allowed if c in v]
    return out or list(default)


def _hours(v):
    if v in (None, "", {}):
        return None
    if not isinstance(v, dict):
        raise AlertError("hours must be {from, to, tz, days}")
    f, to = _hhmm(v.get("from"), "the schedule's start"), _hhmm(v.get("to"), "the schedule's end")
    if f == to:
        raise AlertError("the schedule's start and end must differ")
    return {"from": f, "to": to, "tz": _zone(v.get("tz")), "days": _days(v.get("days"))}


def meta() -> dict:
    """What the page's alert dialog offers (one source: this module and indicators.py)."""
    return {"conditions": CONDITIONS, "for_geom": FOR_GEOM, "part_kinds": PART_KINDS, "list_kinds": LIST_KINDS,
            "period_tfs": PERIOD_TFS, "period_levels": PERIOD_LEVELS, "indicators": indicators.INDICATORS,
            "zones": ZONES, "sounds": SOUNDS, "webhook_formats": WEBHOOK_FORMATS, "placeholders": PLACEHOLDERS,
            "repeats": REPEATS, "backoff_s": BACKOFF_S, "digest_min": DIGEST_MIN}


class AlertStore:
    """Alerts, their fired events and the channel settings, in ``<workspace>/alerts/``."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.alerts: list = self._read("alerts.json", [])
        self.seq = 0
        self.listeners: list = []                  # called after each new event (the push stream sends it at once)
        self._cfg_key, self._cfg_saved = None, {}
        self._log_key, self._log_cache = None, []
        byseq: dict = {}
        for name in ("events.1.jsonl", "events.jsonl"):           # the newest MAX_EVENTS, the seq across a rotation
            for rec in self._read_lines(self.folder / name, tail=MAX_EVENTS * 4):
                s = rec.get("seq")
                if s is None:
                    continue
                self.seq = max(self.seq, int(s))
                if "delivery" in rec:
                    if s in byseq:
                        byseq[s]["sent"] = {**(byseq[s].get("sent") or {}), **rec["delivery"]}
                else:
                    byseq[s] = rec
        self.events: list = sorted(byseq.values(), key=lambda e: int(e["seq"]))[-MAX_EVENTS:]

    # ----------------------------------------------------------- files
    @staticmethod
    def _read_lines(p: Path, tail: int | None = None) -> list:
        if not p.exists():
            return []
        lines = p.read_text(encoding="utf-8").splitlines()
        out = []
        for line in lines[-tail:] if tail else lines:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
        return out

    def _read(self, name: str, default):
        p = self.folder / name
        if not p.exists():
            return default
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return default

    def _write(self, name: str, data) -> None:
        p = self.folder / name
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(p)

    def save(self) -> None:
        with self.lock:
            self._write("alerts.json", self.alerts)

    # ----------------------------------------------------------- config
    def _saved_config(self) -> dict:
        """config.json, parsed again only when the file changes (the engine asks several times a second live)."""
        p = self.folder / "config.json"
        try:
            st = p.stat()
            key = (st.st_mtime_ns, st.st_size)
        except FileNotFoundError:
            key = None
        if key != self._cfg_key:
            self._cfg_saved = self._read("config.json", {}) if key else {}
            self._cfg_key = key
        return self._cfg_saved

    def config(self, *, raw: bool = False) -> dict:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        for k, v in self._saved_config().items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
        for (sec, key), env in ENV.items():
            if not cfg[sec].get(key) and os.environ.get(env):
                cfg[sec][key] = os.environ[env]
                cfg[sec][f"{key}_from_env"] = True
        if raw:
            return cfg
        out = json.loads(json.dumps(cfg))
        for sec, key in SECRETS:                                # the page sees only whether a secret is set
            v = out[sec].pop(key, "")
            out[sec][f"{key}_set"] = bool(v)
            out[sec][f"{key}_hint"] = ("..." + v[-4:]) if v and len(v) > 8 else ""
        return out

    def set_config(self, body: dict) -> dict:
        if not isinstance(body, dict):
            raise AlertError("send the channel settings as a JSON object")
        with self.lock:
            saved = json.loads(json.dumps(self._read("config.json", {})))
            if body.get("tz") in TZ_OFF:
                saved["tz"] = body["tz"]
            if body.get("interval_s") not in (None, ""):
                try:
                    saved["interval_s"] = max(5, min(3600, int(body["interval_s"])))
                except (TypeError, ValueError):
                    raise AlertError("interval_s must be a number of seconds") from None
            for key in ("link", "notify_stop"):
                if key in body:
                    saved[key] = bool(body[key])
            if isinstance(body.get("pictures"), dict):
                saved["pictures"] = {ch: bool(body["pictures"].get(ch, (saved.get("pictures") or {}).get(ch, True)))
                                     for ch in PICTURE_CHANNELS}
            for sec in ("telegram", "email", "webhook"):
                if not isinstance(body.get(sec), dict):
                    continue
                cur = saved.setdefault(sec, {})
                for key, v in body[sec].items():
                    if key not in DEFAULT_CONFIG[sec]:
                        continue
                    if (sec, key) in SECRETS:
                        if v is None:
                            cur.pop(key, None)                  # null = forget the stored secret
                        elif v != "":                           # "" = keep it (the page never sees it)
                            cur[key] = str(v).strip()
                        continue
                    if key == "port":
                        try:
                            v = int(v)
                        except (TypeError, ValueError):
                            raise AlertError("the SMTP port must be a number") from None
                    elif key == "enabled":
                        v = bool(v)
                    elif key == "format":
                        if v not in WEBHOOK_FORMATS:
                            raise AlertError(f"the webhook format is one of {', '.join(WEBHOOK_FORMATS)}")
                    elif isinstance(v, str):
                        v = v.strip()
                    cur[key] = v
            if isinstance(body.get("quiet"), dict):
                q = {**DEFAULT_CONFIG["quiet"], **saved.get("quiet", {}), **body["quiet"]}
                saved["quiet"] = {"enabled": bool(q.get("enabled")), "from": _hhmm(q.get("from"), "quiet hours' start"),
                                  "to": _hhmm(q.get("to"), "quiet hours' end"), "tz": _zone(q.get("tz")),
                                  "channels": _channels(q.get("channels"), EXTERNAL, ())}
                if saved["quiet"]["from"] == saved["quiet"]["to"]:
                    raise AlertError("quiet hours' start and end must differ")
            if isinstance(body.get("heartbeat"), dict):
                hb = {**DEFAULT_CONFIG["heartbeat"], **saved.get("heartbeat", {}), **body["heartbeat"]}
                saved["heartbeat"] = {"enabled": bool(hb.get("enabled")), "at": _hhmm(hb.get("at"), "the heartbeat's time"),
                                      "tz": _zone(hb.get("tz")),
                                      "channels": _channels(hb.get("channels"), EXTERNAL, ("telegram",))}
            if "presets" in body:
                ps = body["presets"]
                if not isinstance(ps, list) or len(ps) > 30:
                    raise AlertError("presets: a list of up to 30 {name, message, channels}")
                out = []
                for p in ps:
                    if not isinstance(p, dict) or not str(p.get("name") or "").strip():
                        raise AlertError("a preset needs a name")
                    out.append({"name": str(p["name"]).strip()[:40], "message": str(p.get("message") or "")[:500],
                                "channels": _channels(p.get("channels"))})
                saved["presets"] = out
            self._write("config.json", saved)
            self._cfg_key = None
        return self.config()

    # ----------------------------------------------------------- alerts
    def get(self, aid: str) -> dict:
        for a in self.alerts:
            if a["id"] == aid:
                return a
        raise AlertError(f"no alert {aid!r}")

    def normalize(self, body: dict, *, symbol_info=None, drawings_of=None, lists=None, current: dict | None = None,
                  now: float | None = None) -> dict:
        """The one validator of an alert's settings, for a new alert and for an edit (``current``: the alert being
        edited; what ``body`` leaves out is kept). ``symbol_info`` None (a caller without the symbol list): the
        alert keeps its symbol. Returns the settings; refuses with AlertError."""
        if not isinstance(body, dict):
            raise AlertError("send the alert as a JSON object")
        cur = current or {}
        src = {k: cur.get(k) for k in SETTINGS}
        src.update({k: v for k, v in body.items() if k in SETTINGS})
        now = _now() if now is None else now
        hint = (body.get("geom") if isinstance(body.get("geom"), dict) else None) or cur.get("geom") or {}
        scope, info, sym = None, None, ""
        if isinstance(src.get("scope"), dict) and src["scope"].get("list"):
            name = str(src["scope"]["list"]).strip()
            if lists is not None and lists(name) is None:
                raise AlertError(f"no watchlist {name!r}")
            scope = {"list": name}
        elif hint.get("kind") == "time" and not src.get("symbol"):
            pass                                                 # a reminder needs no symbol
        elif symbol_info is not None:
            info = symbol_info(src.get("symbol"))
            sym = info["symbol"]
        elif cur.get("symbol") and str(src.get("symbol") or "").upper() == cur["symbol"]:
            sym = cur["symbol"]
        else:
            raise AlertError("symbols are not available")
        # the geometry: from a drawing, given, or kept (an edit that leaves it out)
        drawing, label = None, str(src.get("label") or "")[:80]
        if body.get("drawing_id"):
            if scope:
                raise AlertError("a watchlist alert cannot follow a drawing")
            if drawings_of is None:
                raise AlertError("drawings are not available")
            d = next((x for x in drawings_of(sym) if x.get("id") == body["drawing_id"]), None)
            if d is None:
                raise AlertError(f"no saved drawing {body['drawing_id']!r} on {sym} (save it first)")
            part = body.get("part") if isinstance(body.get("part"), dict) else None
            geom = geom_from_drawing(d, part)
            drawing = {"id": d["id"], "kind": d.get("kind")}
            extra = ""
            if part:
                drawing["part"] = {k: part[k] for k in ("ratio", "which", "span") if k in part}
                extra = (f"fib {float(part['ratio']):g}" if "ratio" in part else
                         str(part["which"]) if "which" in part else "")
            base = str(d.get("name") or d.get("text") or d.get("kind"))
            label = str(body.get("label") or (f"{base} {extra}".strip()))[:80]
        elif "geom" in body:
            geom = check_geom(body["geom"])
        elif cur.get("geom"):
            geom, drawing = cur["geom"], cur.get("drawing")
        else:
            raise AlertError("an alert needs a geometry or a drawing")
        kind = geom["kind"]
        cond = src.get("cond") or ("cross" if "cross" in FOR_GEOM[kind] else
                                   FOR_GEOM[kind][0] if kind in ("time", "multi") else "")
        if cond not in FOR_GEOM[kind]:
            raise AlertError(f"a {kind} alert takes {', '.join(FOR_GEOM[kind])}, not {cond or '-'}")
        if scope and kind not in LIST_KINDS:
            raise AlertError(f"a watchlist alert is a {', '.join(LIST_KINDS)} alert (a price is one symbol's)")
        if scope and kind == "multi" and any(p["geom"]["kind"] not in LIST_KINDS for p in geom["parts"]):
            raise AlertError("a watchlist alert's parts are period, indicator or move conditions")
        if kind == "time" and "at" in geom and geom["at"] <= now and (not cur or "geom" in body):
            raise AlertError("the reminder's time is in the past")
        fam = family({"geom": geom, "cond": cond})
        chart_tf = None                          # the chart it was made on: the picture's timeframe (round 6)
        if src.get("chart_tf") not in (None, ""):
            try:
                chart_tf = timeframes.canonical(str(src["chart_tf"]).upper())
            except timeframes.TimeframeError as exc:
                raise AlertError(f"chart_tf: {exc}") from None
        tf = "M1"
        if fam == "bar":
            raw = str(src.get("tf") or "M1").upper()
            if info is not None and raw in info["timeframes"]:
                tf = raw
            else:
                try:
                    tf = timeframes.canonical(raw)
                except timeframes.TimeframeError as exc:
                    raise AlertError(str(exc)) from None
                if info is not None and tf not in info["timeframes"] and \
                        timeframes.split(tf)[0] not in info.get("units", ()):
                    raise AlertError(f"{sym} has no timeframe {raw}")
        for g in [geom] + [p["geom"] for p in geom.get("parts", [])]:
            if g["kind"] == "period" and info is not None and g["tf"] not in info["timeframes"]:
                raise AlertError(f"{sym} has no {g['tf']} bars for a period level")
        if kind == "time":
            repeat = "once" if "at" in geom else "every"
        else:
            repeat = src.get("repeat") or ("period" if kind == "period" and scope else
                                           "every" if scope else "once")
            if repeat not in REPEATS:
                raise AlertError(f"repeat must be one of {', '.join(REPEATS)}")
            if repeat == "period" and kind != "period":
                raise AlertError("once per period is for period-level alerts")
        trigger = src.get("trigger") or "touch"
        if trigger not in TRIGGERS:
            raise AlertError(f"trigger must be one of {', '.join(TRIGGERS)}")
        if fam != "m1":
            trigger = "close" if fam == "bar" else "time"
        try:
            cooldown = max(1, int(src.get("cooldown_min") or 60))
        except (TypeError, ValueError):
            raise AlertError("cooldown_min must be a number of minutes") from None
        expires = src.get("expires")
        if expires not in (None, ""):
            try:
                expires = int(expires)
            except (TypeError, ValueError):
                raise AlertError("expires must be UTC epoch seconds") from None
            if expires <= now and (not cur or "expires" in body):
                raise AlertError("the expiry is in the past")
        else:
            expires = None
        sound = src.get("sound") or ""
        if sound not in SOUNDS + ("off", ""):
            raise AlertError(f"sound must be one of {', '.join(SOUNDS)}, off or empty (the page's default)")
        channels = src.get("channels")
        if channels is not None and not isinstance(channels, (list, tuple)):
            raise AlertError("channels must be a list")
        return {"symbol": sym, "scope": scope, "cond": cond, "geom": geom, "tf": tf, "trigger": trigger,
                "repeat": repeat, "cooldown_min": cooldown, "message": str(src.get("message") or "")[:500],
                "channels": _channels(channels), "expires": expires, "label": label,
                "hours": _hours(src.get("hours")) if kind != "time" else None, "drawing": drawing, "sound": sound,
                "chart_tf": chart_tf,
                "digits": int((info or {}).get("digits") or cur.get("digits") or 5),
                "pip": (info or {}).get("pip") or cur.get("pip")}

    def create(self, body: dict, *, symbol_info, drawings_of=None, lists=None) -> dict:
        now = _now()
        s = self.normalize(body, symbol_info=symbol_info, drawings_of=drawings_of, lists=lists, now=now)
        explicit = isinstance(body, dict) and body.get("since") not in (None, "")
        try:
            since = int(body["since"]) if explicit else int(now // 60 * 60)
        except (TypeError, ValueError):
            raise AlertError("since must be UTC epoch seconds") from None
        a = {"id": secrets.token_hex(5), **s, "since": since, "armed": None if explicit else int(now), "arm": None,
             "touch_bar": None, "status": "active", "drawing_missing": False, "created": int(now), "fired": 0,
             "last_fired": None, "last_t": None, "next_ok": None, "period_key": None, "per": {}}
        if s["geom"]["kind"] == "time":
            a["next_at"] = next_time(s["geom"], now)
        a["name"] = describe(a, a["digits"])
        with self.lock:
            self.alerts.append(a)
            self.save()
        return a

    def update(self, aid: str, body: dict, *, symbol_info=None, drawings_of=None, lists=None) -> dict:
        """Pause / resume (``status``) and edit: the same checks as ``create``. An edit of the condition, geometry,
        timeframe, trigger, symbol or list RE-ARMS the alert (only price from now on counts)."""
        if not isinstance(body, dict):
            raise AlertError("send the change as a JSON object")
        if "status" in body and body["status"] not in ("active", "paused"):
            raise AlertError("status can be set to active or paused")
        with self.lock:
            a = self.get(aid)
            if any(k in body for k in SETTINGS + ("drawing_id",)):
                s = self.normalize(body, symbol_info=symbol_info, drawings_of=drawings_of, lists=lists, current=a)
                moved = any(s[k] != a.get(k) for k in ARM_KEYS)
                a.update(s)
                if moved:
                    _rearm(a)                                    # edited / moved: from now on
                    if s["drawing"] is None:
                        a["drawing_missing"] = False
            if "status" in body:
                if body["status"] == "active" and a["status"] != "active":
                    _rearm(a)                                    # resumed: from now on
                a["status"] = body["status"]
            a["name"] = describe(a, a.get("digits") or 5)
            self.save()
            return a

    def clone(self, aid: str) -> dict:
        """A copy of an alert, armed now, its counters at zero."""
        with self.lock:
            a = json.loads(json.dumps(self.get(aid)))
            now = _now()
            a.update(id=secrets.token_hex(5), status="active", created=int(now), fired=0, last_fired=None, since=0)
            _rearm(a, now)
            a["name"] = describe(a, a.get("digits") or 5)
            self.alerts.append(a)
            self.save()
            return a

    def bulk(self, action: str, ids=None) -> dict:
        """``pause`` / ``resume`` / ``delete`` the alerts ``ids`` (every alert when None), or ``delete_triggered``
        (the triggered and expired ones among them). Returns {action, count}."""
        if action not in ("pause", "resume", "delete", "delete_triggered"):
            raise AlertError("action must be pause, resume, delete or delete_triggered")
        if ids is not None and (not isinstance(ids, list) or not all(isinstance(x, str) for x in ids)):
            raise AlertError("ids must be a list of alert ids")
        with self.lock:
            want = None if ids is None else set(ids)
            sel = [a for a in self.alerts if want is None or a["id"] in want]
            n = 0
            if action == "pause":
                for a in sel:
                    if a["status"] == "active":
                        a["status"], n = "paused", n + 1
            elif action == "resume":
                for a in sel:
                    if a["status"] == "paused":
                        _rearm(a)
                        a["status"], n = "active", n + 1
            else:
                gone = {a["id"] for a in sel if action == "delete" or a["status"] in ("triggered", "expired")}
                n = len(gone)
                self.alerts = [a for a in self.alerts if a["id"] not in gone]
            self.save()
        return {"action": action, "count": n}

    def delete(self, aid: str) -> None:
        with self.lock:
            self.get(aid)
            self.alerts = [a for a in self.alerts if a["id"] != aid]
            self.save()

    def sync_drawings(self, symbol: str, drawings: list) -> int:
        """Alerts made from a drawing follow it: a moved drawing moves the alert; a removed one is flagged."""
        changed = 0
        with self.lock:
            byid = {d.get("id"): d for d in drawings if isinstance(d, dict)}
            for a in self.alerts:
                if a["symbol"] != symbol or not a.get("drawing"):
                    continue
                d = byid.get(a["drawing"]["id"])
                if d is None:
                    if not a.get("drawing_missing"):
                        a["drawing_missing"], changed = True, changed + 1
                    continue
                try:
                    g = geom_from_drawing(d, a["drawing"].get("part"))
                except AlertError:
                    continue
                if a.get("drawing_missing"):
                    a["drawing_missing"], changed = False, changed + 1
                if g != a["geom"] and g["kind"] == a["geom"]["kind"]:
                    a["geom"] = g
                    _rearm(a)                                                        # moved: from now on
                    a["name"] = describe(a, a.get("digits") or 5)
                    changed += 1
            if changed:
                self.save()
        return changed

    # ----------------------------------------------------------- events and the log
    def add_event(self, ev: dict) -> dict:
        with self.lock:
            self.seq += 1
            ev["seq"] = self.seq
            self.events.append(ev)
            del self.events[:-MAX_EVENTS]
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:                      # noqa: BLE001 - a listener never stops an alert
                pass
        return ev

    def _append(self, recs: list) -> None:
        """Lines onto events.jsonl, one open for a whole pass; past ROTATE_BYTES the file becomes events.1.jsonl first
        (the one before it is dropped: the Log keeps two files at most)."""
        if not recs:
            return
        p = self.folder / "events.jsonl"
        with self.lock:
            try:
                if p.stat().st_size > ROTATE_BYTES:
                    p.replace(self.folder / "events.1.jsonl")
            except FileNotFoundError:
                pass
            with p.open("a", encoding="utf-8") as f:
                f.write("".join(json.dumps(r) + "\n" for r in recs))

    def log_event(self, ev: dict) -> None:
        self.log_events([ev])

    def log_events(self, evs: list) -> None:
        self._append([{k: v for k, v in ev.items() if not k.startswith("_")} for ev in evs])

    def log_delivery(self, seq: int, results: dict) -> None:
        self._append([{"seq": int(seq), "delivery": dict(results), "t": int(_now())}])

    def events_since(self, seq: int) -> list:
        with self.lock:
            return [e for e in self.events if e["seq"] > seq]

    def _log(self) -> list:
        """Every logged event (``events.1.jsonl`` + ``events.jsonl``), newest first, each channel's last result merged
        in; parsed again only when a file changed."""
        files = [self.folder / "events.1.jsonl", self.folder / "events.jsonl"]
        key = []
        for p in files:
            try:
                st = p.stat()
                key.append((st.st_mtime_ns, st.st_size))
            except FileNotFoundError:
                key.append(None)
        key = tuple(key)
        with self.lock:
            if key == self._log_key:
                return self._log_cache
            evs: dict = {}
            for p in files:
                for rec in self._read_lines(p):
                    s = rec.get("seq")
                    if s is None:
                        continue
                    if "delivery" in rec:
                        if s in evs:
                            evs[s]["sent"] = {**(evs[s].get("sent") or {}), **rec["delivery"]}
                    else:
                        evs[s] = rec
            self._log_cache, self._log_key = sorted(evs.values(), key=lambda e: -int(e["seq"])), key
            return self._log_cache

    def read_log(self, *, before: int | None = None, limit: int = 100, q: str = "", symbol: str = "",
                 alert: str = "", failed: bool = False) -> dict:
        """The Log: logged alerts newest first; ``before`` = a seq (paging), ``q`` = words in the name / text,
        ``failed`` = a channel failed or is being retried."""
        words = [w for w in str(q or "").lower().split() if w]
        limit = max(1, min(int(limit), 1000))
        log = self._log()
        out, more = [], False
        for ev in log:
            if before is not None and ev["seq"] >= before:
                continue
            if symbol and ev.get("symbol") != symbol.upper():
                continue
            if alert and ev.get("alert") != alert:
                continue
            if failed and not any(str(v).startswith(("error", "failed", "retry")) for v in
                                  (ev.get("sent") or {}).values()):
                continue
            if words and not all(w in (str(ev.get("name", "")) + " " + str(ev.get("text", ""))).lower() for w in words):
                continue
            if len(out) >= limit:
                more = True
                break
            out.append(ev)
        return {"events": out, "more": more, "total": len(log)}

    def logged(self, seq: int) -> dict | None:
        with self.lock:
            for ev in self.events:
                if ev.get("seq") == seq:
                    return ev
        for ev in self._log():
            if ev.get("seq") == seq:
                return ev
        return None

    # ----------------------------------------------------------- the outbox
    def outbox(self) -> list:
        out = self._read("outbox.json", [])
        if not isinstance(out, list):
            return []
        return [it for it in out if isinstance(it, dict) and {"seq", "ch", "text", "next", "tries"} <= set(it)]

    def save_outbox(self, items: list) -> None:
        self._write("outbox.json", items)


# ---------------------------------------------------------------------------------------------------- engine
class AlertEngine:
    """Checks the active alerts against new bars from the feed, and sends what fires through the outbox."""

    def __init__(self, feed, store: AlertStore, interval: float | None = None, lists=None, link_base: str = ""):
        self.feed, self.store = feed, store
        self.interval = interval
        self.lists = lists                       # watchlist name -> its symbols (None: no such list)
        self.link_base = link_base               # http://127.0.0.1:<port>/ once the server listens
        self.last_check, self.last_error, self.data_last = None, None, {}
        self.health = {"state": None, "since": None, "reported": None}
        self._chg_seq = None    # the live layer's change log: bars inserted / revised behind the cursor are checked
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._threads = []
        self._tl = threading.local()             # per-thread frame / indicator caches (the check, the page's views)
        self._check_lock = threading.Lock()      # one pass at a time (the loop and POST /api/alerts/check)
        self._bins: dict = {}                    # (symbol, tf) -> (open, end) of the last bin looked up
        self._out_lock = threading.Lock()
        self._outbox: list = store.outbox()
        self._alive_at = 0.0
        self.hb_next = None
        self.sent_count = 0
        self._pic_fail: dict = {}                # seq -> why its picture could not be made (not tried again)
        self._pic_clean_at = 0.0                 # the last clean-up of old pictures
        self.pictures_made = 0

    def start(self) -> None:
        self._report_gap()
        for target in (self._loop, self._sender):
            th = threading.Thread(target=target, daemon=True, name=f"chartlab-alerts-{target.__name__}")
            th.start()
            self._threads.append(th)

    def stop(self, notify: bool = True) -> None:
        """Stop the threads; with active alerts on outside channels, say so first ("ChartLab stopped", at most
        STOP_SEND_S)."""
        if notify and self._threads and not self._stop.is_set():
            th = threading.Thread(target=self._report_stop, daemon=True, name="chartlab-alerts-stop")
            th.start()
            th.join(STOP_SEND_S)
        self._stop.set()
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:                                    # noqa: BLE001 - keep the engine alive
                self.last_error = traceback.format_exc(limit=3)
            try:
                self._alive()
            except OSError:
                pass
            live = getattr(self.feed, "live", None) is not None
            self._stop.wait(max(0.5 if live else 2.0, float(self._interval())))

    def _interval(self) -> float:
        """Seconds between checks: 1 with the live layer (intrabar), else the configured ``interval_s``."""
        if self.interval:
            return self.interval
        return 1.0 if getattr(self.feed, "live", None) is not None else (self._cfg().get("interval_s") or 15)

    def status(self) -> dict:
        with self._out_lock:
            out = len(self._outbox)
        return {"running": any(t.is_alive() for t in self._threads), "last_check": self.last_check,
                "interval_s": self._interval(),
                "last_error": self.last_error, "data_last": self.data_last, "feed": getattr(self.feed, "name", ""),
                "live": self._live_status(), "health": dict(self.health), "outbox": out, "sent": self.sent_count,
                "heartbeat_next": self.hb_next, "pictures": {**pictures.status(), "made": self.pictures_made}}

    def _live_status(self):
        fn = getattr(self.feed, "live_status", None)
        return fn() if fn else None

    # ----------------------------------------------------------- frames, bins and symbols
    def _cache(self) -> dict:
        c = getattr(self._tl, "c", None)
        if c is None:
            c = self._tl.c = {"fr": {}, "ind": {}, "held": None}
        return c

    def _frame(self, sym: str, tf: str):
        c = self._cache()["fr"]
        fr = c.get((sym, tf))
        if fr is None:
            fr = c[(sym, tf)] = self.feed.frame(sym, tf)
        return fr

    def _held(self):
        c = self._cache()
        if c["held"] is None:
            c["held"] = {s["symbol"] for s in self.feed.symbols()} if hasattr(self.feed, "symbols") else False
        return c["held"] or None

    def _symbols_of(self, a: dict) -> list:
        """The symbols an alert watches: its own, or the priceData symbols of its watchlist (in the list's order)."""
        if not a.get("scope"):
            return [a["symbol"]]
        syms = self.lists(a["scope"]["list"]) if self.lists else None
        if syms is None:
            raise AlertError(f"the watchlist {a['scope']['list']!r} is gone")
        held = self._held()
        return [s for s in dict.fromkeys(syms) if held is None or s in held]

    def watched_symbols(self) -> list:
        """Every symbol an active alert watches (the live set keeps them live: watchlist alerts included)."""
        with self.store.lock:
            active = [a for a in self.store.alerts if a.get("status") == "active" and a["geom"]["kind"] != "time"]
        out = []
        try:
            for a in active:
                try:
                    out += self._symbols_of(a)
                except AlertError:
                    continue
        finally:
            self._tl.c = None
        return list(dict.fromkeys(out))

    def _needs(self, a: dict) -> list:
        """The timeframes one alert reads."""
        fam, g = family(a), a["geom"]
        if fam == "time":
            return []
        tfs = ["M1"] if fam == "m1" else [a["tf"], "M1"]
        for x in [g] + [p["geom"] for p in g.get("parts", [])]:
            if x["kind"] == "period":
                tfs.append(x["tf"])
        return list(dict.fromkeys(tfs))

    def _info(self, sym: str, a: dict) -> tuple:
        """(digits, pip) of a symbol: the alert's own for a one-symbol alert, else the feed's."""
        if not a.get("scope"):
            return int(a.get("digits") or 5), a.get("pip")
        try:
            info = self.feed.symbol_info(sym)
            return int(info.get("digits") or 5), info.get("pip")
        except Exception:                                        # noqa: BLE001
            return 5, None

    def _bin_opens(self, sym: str, tf: str, t) -> np.ndarray:
        """UTC opens of the ``tf`` bins (the feed's own server-clock bins) holding UTC times ``t``."""
        arr = np.asarray(t, dtype=np.int64)
        fn = getattr(self.feed, "bin_open", None)
        if fn is not None and len(arr):
            try:
                return np.asarray(fn(sym, tf, arr), dtype=np.int64)
            except Exception:                                    # noqa: BLE001 - an odd timeframe: the plain grid
                pass
        step = tf_seconds(tf)
        return arr // step * step

    def _bin(self, sym: str, tf: str, t: int) -> tuple:
        """(open, end) of the ``tf`` bin holding UTC time ``t`` (the last one looked up is kept per symbol)."""
        t = int(t)
        hit = self._bins.get((sym, tf))
        if hit is not None and hit[0] <= t < hit[1]:
            return hit
        o = int(self._bin_opens(sym, tf, [t])[0])
        hit = self._bins[(sym, tf)] = (o, max(self._bar_end(sym, tf, o), o + 60))
        return hit

    def _bin_open(self, sym: str, tf: str, t: int) -> int:
        return self._bin(sym, tf, t)[0]

    def _bar_end(self, sym: str, tf: str, t: int) -> int:
        fn = getattr(self.feed, "bar_end", None)
        if fn is not None:
            try:
                return int(fn(sym, tf, int(t)))
            except Exception:                                    # noqa: BLE001
                pass
        return int(t) + tf_seconds(tf)

    def _settled(self, now: float) -> bool:
        """The live layer has been up for LIVE_SETTLE_S (the engine's own record of the feed's health)."""
        h = self.health
        return (getattr(self.feed, "live", None) is not None and h["state"] == "ok" and h["since"] is not None
                and now - h["since"] >= LIVE_SETTLE_S)

    def _closed_frame(self, sym: str, tf: str, m1, now: float):
        """The complete ``tf`` bars. priceData's frames hold complete bars only (``complete_frames``); LIVE, the bar
        after the frame's last one is added when the clock has closed it (module docstring: Friday's bar on Friday
        night). A feed that does not say so (tests) is cut at the M1 data's end by nominal bar lengths."""
        key = (sym, tf, "closed")
        c = self._cache()["fr"]
        if key in c:
            return c[key]
        fr = self._frame(sym, tf)
        if tf != "M1" and not getattr(self.feed, "complete_frames", False):
            data_end = int(m1.t[-1]) + 60 if len(m1.t) else 0
            hi = int(np.searchsorted(fr.t, data_end - tf_seconds(tf), side="right"))
            if hi < len(fr.t):
                fr = SimpleNamespace(t=fr.t[:hi], o=fr.o[:hi], h=fr.h[:hi], l=fr.l[:hi], c=fr.c[:hi],
                                     v=getattr(fr, "v", np.zeros(len(fr.t)))[:hi])
        elif tf != "M1" and len(m1.t) and self._settled(now):
            tail = self._clock_closed(sym, tf, fr, m1, now)
            if tail is not None:
                v = getattr(fr, "v", None)
                fr = SimpleNamespace(t=np.append(fr.t, tail[0]), o=np.append(fr.o, tail[1]),
                                     h=np.append(fr.h, tail[2]), l=np.append(fr.l, tail[3]),
                                     c=np.append(fr.c, tail[4]),
                                     v=np.append(v if v is not None else np.zeros(len(fr.t)), tail[5]),
                                     clock_closed=int(tail[0]))
        c[key] = fr
        return fr

    def _clock_closed(self, sym: str, tf: str, fr, m1, now: float):
        """(t, o, h, l, c, v) of the bin after the frame's last bar when its end is CLOSE_GRACE_S past and the M1 data
        stops within CLOSE_TAIL_S before that end (no M1 bar after it yet), else None."""
        after = self._bar_end(sym, tf, int(fr.t[-1])) if len(fr.t) else int(m1.t[0])
        j = int(np.searchsorted(m1.t, after, side="left"))
        if j >= len(m1.t):
            return None
        t0, end = self._bin(sym, tf, int(m1.t[j]))
        data_end = int(m1.t[-1]) + 60
        if now < end + CLOSE_GRACE_S or data_end > end or data_end < end - CLOSE_TAIL_S:
            return None
        k = len(m1.t)
        v = getattr(m1, "v", None)
        return (t0, float(m1.o[j]), float(m1.h[j:k].max()), float(m1.l[j:k].min()), float(m1.c[k - 1]),
                float(v[j:k].sum()) if v is not None else 0.0)

    def _state(self, a: dict, sym: str, now: float) -> dict:
        """The alert's state for one symbol: the alert itself for a one-symbol alert, ``per[symbol]`` for a list."""
        if not a.get("scope"):
            return a
        per = a.setdefault("per", {})
        st = per.get(sym)
        if st is None:
            armed = a.get("armed")
            if armed is not None and now - armed > ARM_LATE_S:   # a symbol added to the list later: armed now
                armed = int(now)
            st = per[sym] = {"since": int(armed // 60 * 60) if armed is not None else int(a["since"]),
                             "armed": armed, "arm": None, "last_t": None, "touch_bar": None, "next_ok": None,
                             "period_key": None, "fired": 0, "last_fired": None}
            a["_moved"] = True
        return st

    # ----------------------------------------------------------- checking
    def check(self, now: float | None = None) -> list:
        """One pass over every active alert; returns the events fired (also put in the outbox for sending)."""
        with self._check_lock:
            self._tl.now = _now() if now is None else now
            self._tl.cfg = self.store.config(raw=True)
            try:
                return self._check(self._tl.now)
            finally:
                self._tl.c = self._tl.now = self._tl.cfg = None

    def _clock(self) -> float:
        """The time of the pass in progress on this thread (``check(now)``: detection times and LATE are measured
        against it), else the wall clock."""
        t = getattr(self._tl, "now", None)
        return _now() if t is None else t

    def _cfg(self) -> dict:
        """The settings: read once for the pass in progress on this thread (a burst of fires reads config.json once),
        else read now."""
        c = getattr(self._tl, "cfg", None)
        return self.store.config(raw=True) if c is None else c

    def _check(self, now: float) -> list:
        fired = []
        late = self._late_bars()
        self._tl.c = {"fr": {}, "ind": {}, "held": None}
        with self.store.lock:
            plan = []
            for a in self.store.alerts:
                if a["status"] != "active" or family(a) == "time":
                    continue
                try:
                    plan.append((self._symbols_of(a), self._needs(a)))
                except AlertError:
                    continue
        # frames are read OUTSIDE the store lock: a first load can take seconds, and the page's alert API must not
        # wait for it (round 5 §3.3); the walk below finds them in the pass's cache
        for syms, tfs in plan:
            for s in syms:
                for tf in tfs:
                    try:
                        self._frame(s, tf)
                    except Exception:                            # noqa: BLE001 - reported by the walk
                        pass
        with self.store.lock:
            dirty = False
            for a in self.store.alerts:
                if a["status"] != "active":
                    continue
                if a.get("expires") and now >= a["expires"]:
                    a["status"], dirty = "expired", True
                    continue
                try:
                    evs = self._check_alert(a, now, late)
                    err = self._list_errors(a) if a.get("scope") else None
                except Exception as exc:                         # noqa: BLE001 - one bad alert does not stop the rest
                    evs, err = [], f"{type(exc).__name__}: {exc}"
                if a.get("error") != err:
                    if err:
                        a["error"] = err
                    else:
                        a.pop("error", None)
                    dirty = True
                if a.pop("_moved", None) or evs:
                    dirty = True
                fired += evs
            if dirty:
                self.store.save()
        self.last_check = int(now)
        fired += self._check_health(now)
        fired += self._check_heartbeat(now)
        self._dispatch_all(fired)
        return fired

    @staticmethod
    def _list_errors(a: dict):
        errs = [f"{s}: {st['error']}" for s, st in (a.get("per") or {}).items() if st.get("error")]
        return ("; ".join(errs[:3]) + (f" (+{len(errs) - 3} more)" if len(errs) > 3 else "")) if errs else None

    def _check_alert(self, a: dict, now: float, late: dict) -> list:
        fam = family(a)
        if fam == "time":
            return self._check_time(a, now)
        events = []
        for sym in self._symbols_of(a):
            st = self._state(a, sym, now)
            if not self._active(a, st):
                continue
            try:
                evs = self._check_m1(a, st, sym) if fam == "m1" else self._check_bar(a, st, sym, now)
                if late.get(sym) and self._active(a, st):
                    evs += self._check_late(a, st, sym, late[sym])
                if st is not a and st.pop("error", None):
                    a["_moved"] = True
            except Exception as exc:                             # noqa: BLE001
                if st is a:
                    raise
                msg = f"{type(exc).__name__}: {exc}"
                if st.get("error") != msg:
                    st["error"], a["_moved"] = msg, True
                continue
            finally:
                if st is not a and st.pop("_moved", None):
                    a["_moved"] = True
            events += evs
            if a["status"] != "active":
                break
        g = a["geom"]
        if (g["kind"] == "zone" and "t2" in g and a["status"] == "active" and a.get("last_t") is not None
                and a["last_t"] + 60 >= g["t2"]):
            a["status"], a["_moved"] = "expired", True           # the rectangle's time span is over
        return events

    @staticmethod
    def _active(a: dict, st: dict) -> bool:
        return a["status"] == "active" and not st.get("done")

    def _may_fire(self, a: dict, st: dict, sym: str, bt: int, *, sched: bool = True, pkey=None) -> bool:
        """The cooldown, once per period and the schedule (``hours``)."""
        if st.get("next_ok") and bt < st["next_ok"]:
            return False
        if a.get("repeat") == "period" and st.get("period_key") is not None:
            key = pkey if pkey is not None else self._bin_open(sym, a["geom"]["tf"], bt)
            if key == st["period_key"]:
                return False
        if sched and a.get("hours") and not in_hours(a["hours"], int(bt)):
            return False
        return True

    def _after_fire(self, a: dict, st: dict, sym: str, bt: int, pkey=None) -> None:
        if a["repeat"] == "once":
            if a.get("scope"):
                st["done"] = True
            else:
                a["status"] = "triggered"
        elif a["repeat"] == "period":
            st["period_key"] = int(pkey) if pkey is not None else self._bin_open(sym, a["geom"]["tf"], bt)
        else:
            st["next_ok"] = max(int(st.get("next_ok") or 0), int(bt) + 60 * int(a.get("cooldown_min") or 60))

    def _filter(self, a: dict, sym: str, t: np.ndarray, idx: np.ndarray) -> tuple:
        """The hits ``idx`` (into bar opens ``t``) inside the schedule, and their period keys (once per period)."""
        if a.get("hours") and len(idx):
            idx = idx[in_hours(a["hours"], t[idx])]
        keys = None
        if a.get("repeat") == "period" and len(idx):
            keys = self._bin_opens(sym, a["geom"]["tf"], t[idx])
        return idx, keys

    # ----------------------------------------------------------- m1: price, zones, period levels, moves
    def _period_level(self, sym: str, g: dict, t) -> np.ndarray:
        """The period level in force at each bar opening at UTC t: the previous COMPLETE D1 / W1 / MN bar's high, low,
        close or mid (the last one opening before the period that holds t), or the period's open (its first M1 bar's
        open; nan on that first bar itself, which opens the level)."""
        t = np.atleast_1d(np.asarray(t, dtype=np.int64))
        if not len(t):
            return np.zeros(0)
        bins = self._bin_opens(sym, g["tf"], t) if len(t) > 2 else \
            np.array([self._bin_open(sym, g["tf"], int(x)) for x in t], dtype=np.int64)
        if g["level"] == "open":
            m1 = self._frame(sym, "M1")
            if not len(m1.t):
                return np.full(len(t), np.nan)
            j = np.searchsorted(m1.t, bins, side="left")
            jj = np.minimum(j, len(m1.t) - 1)
            ok = j < len(m1.t)
            return np.where(ok & (t > m1.t[jj]), m1.o[jj], np.nan)
        P = self._frame(sym, g["tf"])
        if not len(P.t):
            return np.full(len(t), np.nan)
        k = np.searchsorted(P.t, bins, side="left") - 1
        kk = np.maximum(k, 0)
        v = (P.h[kk] + P.l[kk]) / 2 if g["level"] == "mid" else {"high": P.h, "low": P.l, "close": P.c}[g["level"]][kk]
        return np.where(k >= 0, v, np.nan)

    def _hits_m1(self, a: dict, sym: str, fr, t, h, l, c, prev_t, prev_c) -> np.ndarray:
        """Indices of bars (arrays) meeting an m1 alert's condition; the bars' history is ``fr``."""
        g, cond = a["geom"], a["cond"]
        if g["kind"] == "move":
            return move_hits(cond, g, fr, t, h, l, self._info(sym, a)[1] or 0.0001)
        if g["kind"] == "period":
            lv = self._period_level(sym, g, t)
            return hits(cond, g, t, h, l, c, prev_t, prev_c, lv=lv, lp=lv)
        return hits(cond, g, t, h, l, c, prev_t, prev_c)

    def _hit1(self, a, sym, fr, t, h, l, c, prev_t, prev_c) -> bool:
        return bool(len(self._hits_m1(a, sym, fr, [t], [h], [l], [c], prev_t, prev_c)))

    def _check_m1(self, a: dict, st: dict, sym: str) -> list:
        fr = self._frame(sym, "M1")
        if len(fr.t):
            self.data_last[sym] = int(fr.t[-1])
        start = st["since"] if st.get("last_t") is None else st["last_t"] + 1
        events = []
        arm = self._arm(a, st, sym)
        if arm is not None and start <= arm["t"]:
            start = arm["t"]
            i = int(np.searchsorted(fr.t, arm["t"], side="left"))
            if arm.get("skip"):
                start = arm["t"] + 60
            elif i < len(fr.t) and int(fr.t[i]) == arm["t"]:          # the arm bar is complete: price after arming
                h, l, c = float(fr.h[i]), float(fr.l[i]), float(fr.c[i])
                ph, pl = self._after_arm(arm, h, l, c)
                if (self._hit1(a, sym, fr, arm["t"], ph, pl, c, arm["t"], arm["c"])
                        and st.get("touch_bar") != arm["t"] and self._may_fire(a, st, sym, arm["t"])):
                    events.append(self._fire(a, st, sym, arm["t"], c, h, l))
                    self._after_fire(a, st, sym, arm["t"])
                st["last_t"], st["_moved"], start = arm["t"], True, arm["t"] + 60
                if not self._active(a, st):
                    return events
        lo = int(np.searchsorted(fr.t, start, side="left"))
        hi = len(fr.t)
        if hi <= lo:
            return events + (self._check_forming(a, st, sym, fr) if self._touch(a) else [])
        prev_t = int(fr.t[lo - 1]) if lo > 0 else None
        prev_c = float(fr.c[lo - 1]) if lo > 0 else None
        t = fr.t[lo:hi]
        idx, keys = self._filter(a, sym, t, self._hits_m1(a, sym, fr, t, fr.h[lo:hi], fr.l[lo:hi], fr.c[lo:hi],
                                                          prev_t, prev_c))
        for j, k in enumerate(idx):
            i = lo + int(k)
            bt = int(fr.t[i])
            pkey = int(keys[j]) if keys is not None else None
            if not self._may_fire(a, st, sym, bt, sched=False, pkey=pkey):
                continue
            if st.get("touch_bar") == bt:                 # fired on this bar while it was forming
                continue
            events.append(self._fire(a, st, sym, bt, float(fr.c[i]), float(fr.h[i]), float(fr.l[i])))
            self._after_fire(a, st, sym, bt, pkey)
            if not self._active(a, st):
                break
        if self._active(a, st):
            st["last_t"] = int(fr.t[hi - 1])
        st["_moved"] = True
        if self._touch(a) and self._active(a, st):
            events += self._check_forming(a, st, sym, fr)
        return events

    def _check_forming(self, a: dict, st: dict, sym: str, fr) -> list:
        """A touch alert on the M1 bar still forming: fires once per bar, as soon as the bar's high / low so far meet
        the condition (against the close of the complete bar before it)."""
        f = self.feed.forming(sym, "M1") if hasattr(self.feed, "forming") else None
        if not f or not self._active(a, st) or st.get("touch_bar") == f["t"]:
            return []
        if f["t"] < st["since"] or (st.get("last_t") is not None and f["t"] <= st["last_t"]):
            return []
        if not self._may_fire(a, st, sym, f["t"]):
            return []
        arm, fh, fl = self._arm(a, st, sym), f["h"], f["l"]
        if arm is not None and f["t"] == arm["t"]:       # the bar it was armed in: only price after arming
            if arm.get("skip"):
                return []
            fh, fl = self._after_arm(arm, f["h"], f["l"], f["c"])
            prev_t, prev_c = arm["t"], arm["c"]
        elif f.get("prev_t") is not None:                # the sync's own previous closed bar (no file-timing race)
            prev_t, prev_c = int(f["prev_t"]), float(f["prev_c"])
        else:
            j = int(np.searchsorted(fr.t, f["t"], side="left"))
            prev_t = int(fr.t[j - 1]) if j > 0 else None
            prev_c = float(fr.c[j - 1]) if j > 0 else None
        if not self._hit1(a, sym, fr, f["t"], fh, fl, f["c"], prev_t, prev_c):
            return []
        st["touch_bar"], st["_moved"] = int(f["t"]), True
        ev = self._fire(a, st, sym, int(f["t"]), float(f["c"]), float(f["h"]), float(f["l"]), intrabar=True)
        self._after_fire(a, st, sym, int(f["t"]))
        return [ev]

    def _arm(self, a: dict, st: dict, sym: str) -> dict | None:
        """The arm bar of an m1 alert (ARMING, module docstring), taken at the engine's first look after arming:
        ``{t, h, l, c}`` of the M1 bar forming then, or ``{t, skip}`` when that bar was not seen forming."""
        if st.get("armed") is None or family(a) != "m1":
            return None
        if st.get("arm") is None:
            t = int(st["armed"]) // 60 * 60
            f = self.feed.forming(sym, "M1") if hasattr(self.feed, "forming") else None
            st["arm"] = ({"t": t, "h": float(f["h"]), "l": float(f["l"]), "c": float(f["c"])}
                         if f and int(f["t"]) == t else {"t": t, "skip": True})
            st["_moved"] = True
        return st["arm"]

    @staticmethod
    def _after_arm(arm: dict, h: float, l: float, c: float) -> tuple:
        """The arm bar's high / low as seen AFTER arming: a new extreme, else the range of the closes seen since."""
        return (h if h > arm["h"] else max(arm["c"], c)), (l if l < arm["l"] else min(arm["c"], c))

    @staticmethod
    def _touch(a: dict) -> bool:
        return family(a) == "m1" and (a.get("trigger") or "touch") == "touch"

    # ----------------------------------------------------------- bar: close conditions, indicators, multi
    def _bar_since(self, a: dict, st: dict, sym: str) -> int:
        """Where a bar-close alert's walk starts: ``since`` given explicitly, else the bar of its timeframe that holds
        the arming moment (judged at its close, which is after the arming)."""
        if st.get("armed") is None:
            return int(st["since"])
        if st.get("arm") is None:
            st["arm"] = {"t": self._bin_open(sym, a["tf"], int(st["armed"])), "bar": True}
            st["_moved"] = True
        return int(st["arm"]["t"])

    def _src_values(self, s: dict, fr, a0: int, hi: int) -> np.ndarray:
        if s["src"] == "close":
            return np.asarray(fr.c[a0:hi], dtype=np.float64)
        if s["src"] == "value":
            return np.full(hi - a0, float(s["value"]))
        key = (id(fr), a0, hi, s["id"], json.dumps(s["params"], sort_keys=True), s["key"])
        c = self._cache()["ind"]
        hit = c.get(key)
        if hit is None:
            v = getattr(fr, "v", None)
            hit = c[key] = indicators.calc(s, fr.o[a0:hi], fr.h[a0:hi], fr.l[a0:hi], fr.c[a0:hi],
                                           v[a0:hi] if v is not None else None)
        return hit

    def _ind_mask(self, cond: str, g: dict, fr, lo: int, hi: int) -> np.ndarray:
        """Bars [lo, hi) of ``fr`` where an indicator condition holds at the bar's close (a against b)."""
        warm = max([indicators.warmup(s) for s in (g["a"], g["b"]) if s["src"] == "ind"] or [0])
        a0 = max(0, lo - 1 - warm)
        A, B = self._src_values(g["a"], fr, a0, hi), self._src_values(g["b"], fr, a0, hi)
        off = lo - a0
        ca, cb = A[off:], B[off:]
        if off >= 1:
            pa, pb = A[off - 1:len(A) - 1], B[off - 1:len(B) - 1]
        else:
            pa, pb = np.concatenate([[np.nan], A[:-1]]), np.concatenate([[np.nan], B[:-1]])
        with np.errstate(invalid="ignore"):
            up, dn = (ca > cb) & (pa <= pb), (ca < cb) & (pa >= pb)
            return {"cross": up | dn, "cross_up": up, "cross_down": dn, "above": ca > cb, "below": ca < cb}[cond]

    def _part_mask(self, a: dict, sym: str, cond: str, g: dict, fr, lo: int, hi: int) -> np.ndarray:
        if g["kind"] == "indicator":
            return self._ind_mask(cond, g, fr, lo, hi)
        t, h, l, c = fr.t[lo:hi], fr.h[lo:hi], fr.l[lo:hi], fr.c[lo:hi]
        if g["kind"] == "move":
            idx = move_hits(cond, g, fr, t, h, l, self._info(sym, a)[1] or 0.0001)
        else:
            prev_t = int(fr.t[lo - 1]) if lo > 0 else None
            prev_c = float(fr.c[lo - 1]) if lo > 0 else None
            if g["kind"] == "period":
                lv = self._period_level(sym, g, t)
                idx = hits(cond, g, t, h, l, c, prev_t, prev_c, lv=lv, lp=lv)
            else:
                idx = hits(cond, g, t, h, l, c, prev_t, prev_c)
        m = np.zeros(hi - lo, bool)
        m[idx] = True
        return m

    def _bar_mask(self, a: dict, sym: str, fr, lo: int, hi: int) -> np.ndarray:
        g = a["geom"]
        if g["kind"] == "multi":
            m = np.ones(hi - lo, bool)
            for p in g["parts"]:
                m &= self._part_mask(a, sym, p["cond"], p["geom"], fr, lo, hi)
            return m
        return self._part_mask(a, sym, a["cond"], g, fr, lo, hi)

    def _check_bar(self, a: dict, st: dict, sym: str, now: float) -> list:
        tf = a["tf"]
        m1 = self._frame(sym, "M1")
        fr = self._closed_frame(sym, tf, m1, now)
        if len(m1.t):
            self.data_last[sym] = int(m1.t[-1])
        start = st["last_t"] + 1 if st.get("last_t") is not None else self._bar_since(a, st, sym)
        lo = int(np.searchsorted(fr.t, start, side="left"))
        hi = len(fr.t)
        if hi <= lo:
            return []
        t = fr.t[lo:hi]
        idx, keys = self._filter(a, sym, t, np.flatnonzero(self._bar_mask(a, sym, fr, lo, hi)))
        events = []
        clock = getattr(fr, "clock_closed", None)
        for j, k in enumerate(idx):
            i = lo + int(k)
            bt = int(fr.t[i])
            pkey = int(keys[j]) if keys is not None else None
            if not self._may_fire(a, st, sym, bt, sched=False, pkey=pkey):
                continue
            note = ("closed by the clock: its end has passed and no bar after it has arrived yet (the market is shut)"
                    if clock == bt else "")
            events.append(self._fire(a, st, sym, bt, float(fr.c[i]), float(fr.h[i]), float(fr.l[i]), note=note))
            self._after_fire(a, st, sym, bt, pkey)
            if not self._active(a, st):
                break
        if self._active(a, st):
            st["last_t"] = int(fr.t[hi - 1])
        st["_moved"] = True
        return events

    # ----------------------------------------------------------- late bars (the live layer's repair)
    def _late_bars(self) -> dict:
        """{symbol: [UTC seconds]} of M1 bars the live layer inserted or revised since the last pass, behind bars it
        had already written: priceData's REPAIR (minutes a reopened terminal downloaded late) and its re-check (a bar
        whose terminal copy changed, e.g. the minute the terminal closed in, which a reopened terminal first serves
        without its last seconds). Changes from before the engine's first look are skipped (walked normally)."""
        if not hasattr(self.feed, "live_changes"):
            return {}
        if self._chg_seq is None:
            self._chg_seq = self.feed.live_changes(1 << 62)[0]
            return {}
        seq, changes = self.feed.live_changes(self._chg_seq)
        self._chg_seq = seq
        out: dict = {}
        for c in changes:
            if c["kind"] in ("insert", "revise"):
                out.setdefault(c["symbol"], set()).update(c["times"])
        return {s: sorted(v) for s, v in out.items()}

    def _check_late(self, a: dict, st: dict, sym: str, times: list) -> list:
        """Bars inserted or revised BEHIND the alert's cursor (``last_t``): each is checked as a complete M1 bar against
        the bar before it, and fires LATE. A bar the alert already fired on (``touch_bar``, or inside its cooldown) is
        not fired again. A bar-close condition on a higher timeframe is not re-judged (its bar was judged when it
        completed: a documented limit)."""
        if not self._active(a, st) or st.get("last_t") is None:
            return []
        fam = family(a)
        if fam == "bar" and a["tf"] != "M1":
            return []
        fr = self._frame(sym, "M1")
        arm = self._arm(a, st, sym)
        lo = max(int(st["since"]), int(arm["t"]) + 60 if arm is not None else 0)
        events = []
        for t in times:
            if t < lo or t > st["last_t"]:                 # ahead of the cursor: the normal walk takes it
                continue
            if st.get("touch_bar") == t or not self._may_fire(a, st, sym, t):
                continue
            i = int(np.searchsorted(fr.t, t, side="left"))
            if i >= len(fr.t) or int(fr.t[i]) != t:
                continue
            if fam == "bar":
                ok = bool(self._bar_mask(a, sym, fr, i, i + 1)[0])
            else:
                prev_t, prev_c = (int(fr.t[i - 1]), float(fr.c[i - 1])) if i > 0 else (None, None)
                ok = self._hit1(a, sym, fr, t, float(fr.h[i]), float(fr.l[i]), float(fr.c[i]), prev_t, prev_c)
            if not ok:
                continue
            events.append(self._fire(a, st, sym, int(t), float(fr.c[i]), float(fr.h[i]), float(fr.l[i])))
            st["_moved"] = True
            self._after_fire(a, st, sym, int(t))
            if not self._active(a, st):
                break
        return events

    # ----------------------------------------------------------- time
    def _check_time(self, a: dict, now: float) -> list:
        g = a["geom"]
        nxt = a.get("next_at")
        if nxt is None:
            if "at" in g:                       # its time passed while the alert was paused: nothing to remind
                a["status"], a["_moved"] = "expired", True
                return []
            nxt = a["next_at"] = next_time(g, a.get("armed") or a.get("created") or now)
            a["_moved"] = True
        if nxt is None or now < nxt:
            return []
        due, missed = nxt, 0
        if "daily" in g:                                         # every time passed since: one message
            while True:
                y = next_time(g, due)
                if y is None or y > now:
                    break
                missed, due = missed + 1, y
        ev = self._fire_time(a, due, now, missed)
        if "at" in g:
            a["status"] = "triggered"
        else:
            a["next_at"] = next_time(g, now)
        a["_moved"] = True
        return [ev]

    def _fire_time(self, a: dict, due: int, now: float, missed: int) -> dict:
        cfg = self._cfg()
        tz = cfg.get("tz") or "MYT"
        a["fired"] = int(a.get("fired") or 0) + 1
        a["last_fired"] = int(due)
        late = now - due > TIME_GRACE_S
        what = f"Due {fmt_time(due, tz)}"
        if late:
            what += (f"\nLATE: ChartLab noticed it at {fmt_time(now, tz)} (it was not running at the time)"
                     + (f"; {missed} earlier time(s) were missed too" if missed else ""))
        sym = a.get("symbol") or ""
        link = self._link(sym, "H1", due) if cfg.get("link", True) else ""
        ctx = {k: "" for k in PLACEHOLDERS}
        ctx.update(symbol=sym, time=fmt_time(due, tz), name=a["name"], cond="at", link=link)
        msg = render(a.get("message") or "", ctx)
        text = (f"ChartLab reminder: {a['name']}\n{what}\n" + (f"{msg}\n" if msg else "")
                + f"Detected {fmt_time(now, tz)}" + (f"\nChart: {link}" if link else ""))
        ev = {"alert": a["id"], "symbol": sym, "name": a["name"], "tf": "", "bar_t": int(due),
              "price": None, "level": None, "text": text, "message": msg,
              "channels": list(a["channels"]), "detected": int(now), "sent": {},
              "intrabar": False, "late": bool(late), "link": link, "reminder": True,
              "sound": a.get("sound") or ""}
        if sym and any(c in PICTURE_CHANNELS for c in a["channels"]):
            ev["pic"] = self._pic_recipe(a, sym, int(due), "M1", name=a["name"], digits=int(a.get("digits") or 5),
                                         tz=tz)
        return self.store.add_event(ev)

    # ----------------------------------------------------------- firing
    def _link(self, sym: str, tf: str, bar_t: int) -> str:
        if not self.link_base or not sym:
            return ""
        return f"{self.link_base}?{urlencode({'symbol': sym, 'tf': tf, 't': int(bar_t)})}"

    def _level_of(self, a: dict, sym: str, t: int):
        """The level of an alert's geometry at bar t (the message's {{level}}), or None."""
        g = a["geom"]
        try:
            if g["kind"] in ("level", "line"):
                return float(level_at(g, [t])[0])
            if g["kind"] == "period":
                v = float(self._period_level(sym, g, [t])[0])
                return v if np.isfinite(v) else None
        except Exception:                                        # noqa: BLE001
            return None
        return None

    def _fire(self, a: dict, st: dict, sym: str, bar_t: int, close: float, high: float, low: float,
              intrabar: bool = False, note: str = "") -> dict:
        cfg = self._cfg()
        tz = cfg.get("tz") or "MYT"
        d = self._info(sym, a)[0]
        a["fired"] = int(a.get("fired") or 0) + 1
        a["last_fired"] = int(bar_t)
        if st is not a:
            st["fired"] = int(st.get("fired") or 0) + 1
            st["last_fired"] = int(bar_t)
        bar_tf = a["tf"] if family(a) == "bar" else "M1"
        live = getattr(self.feed, "live", None) is not None
        what = (f"touched intrabar, M1 bar {fmt_time(bar_t, tz)} still forming: now {close:.{d}f} (high {high:.{d}f}, "
                f"low {low:.{d}f} so far)" if intrabar else
                f"{bar_tf} bar {fmt_time(bar_t, tz)}: close {close:.{d}f} (high {high:.{d}f}, low {low:.{d}f})")
        if note:
            what += f"\n{note}"
        end = self._bar_end(sym, bar_tf, int(bar_t)) if bar_tf != "M1" else int(bar_t) + 60
        now = self._clock()
        late = live and not intrabar and now - end > LATE_S
        if late:
            what += (f"\nLATE: this bar ended {int((now - end) // 60)} min before ChartLab "
                     "saw it (the FTMO terminal was closed or the bar arrived late)")
        level = self._level_of(a, sym, bar_t)
        name = f"{sym}: {a['name']}" if a.get("scope") else a["name"]
        link = self._link(sym, bar_tf if bar_tf != "M1" else "M5", bar_t) if cfg.get("link", True) else ""
        ctx = {"symbol": sym, "tf": bar_tf, "price": f"{close:.{d}f}", "close": f"{close:.{d}f}",
               "high": f"{high:.{d}f}", "low": f"{low:.{d}f}", "level": _fmt(level, d),
               "time": fmt_time(bar_t, tz), "name": name, "cond": CONDITIONS.get(a["cond"], a["cond"]),
               "list": (a.get("scope") or {}).get("list", ""), "link": link}
        msg = render(a.get("message") or "", ctx)
        text = (f"ChartLab alert: {name}\n{what}\n"
                + (f"{msg}\n" if msg else "")
                + f"Detected {fmt_time(now, tz)} - priceData (FTMO BID)" + (" + live layer" if live else "")
                + (f"\nChart: {link}" if link else ""))
        ev = {"alert": a["id"], "symbol": sym, "name": name, "tf": bar_tf, "bar_t": int(bar_t), "price": close,
              "level": level, "text": text, "message": msg, "channels": list(a["channels"]),
              "detected": int(now), "sent": {}, "intrabar": bool(intrabar), "late": bool(late), "link": link,
              "sound": a.get("sound") or ""}
        if any(c in PICTURE_CHANNELS for c in a["channels"]):
            ev["pic"] = self._pic_recipe(a, sym, int(bar_t), bar_tf, intrabar=intrabar, close=close, high=high,
                                         low=low, name=name, digits=d, tz=tz)
        return self.store.add_event(ev)

    # ----------------------------------------------------------- chart pictures (round 6)
    def _pic_recipe(self, a: dict, sym: str, bar_t: int, bar_tf: str, *, intrabar: bool = False, close=None,
                    high=None, low=None, name: str = "", digits: int = 5, tz: str = "MYT") -> dict | None:
        """What the picture of this fire shows, fixed NOW (a later edit or delete of the alert does not change it):
        the symbol, the picture's timeframe (a bar alert's own; else the chart it was made on, else M15), the end of
        the complete M1 minutes that count (``upto``), the M1 bar still forming at an intrabar fire (``part``), the
        alert's geometry and condition. No bar after ``upto`` (+ ``part``) is ever drawn."""
        if not sym:
            return None
        fam = family(a)
        tf = a["tf"] if fam == "bar" else (a.get("chart_tf") or pictures.DEFAULT_TF)
        part = None
        if fam == "bar":
            upto = self._bar_end(sym, bar_tf, bar_t)
        elif fam == "time":
            upto = int(bar_t) // 60 * 60
        elif intrabar:
            upto = int(bar_t)
            f = None
            try:
                f = self.feed.forming(sym, "M1") if getattr(self.feed, "live", None) is not None else None
            except Exception:                                    # noqa: BLE001
                f = None
            o = float(f["o"]) if f and int(f.get("t", -1)) == int(bar_t) else float(close)
            part = {"t": int(bar_t), "o": o, "h": float(high), "l": float(low), "c": float(close)}
        else:
            upto = int(bar_t) + 60
        price = f" · {close:.{digits}f}" if close is not None else ""
        return {"symbol": sym, "tf": tf, "upto": int(upto), "part": part, "geom": json.loads(json.dumps(a["geom"])),
                "cond": a.get("cond") or "", "digits": int(digits), "bar_t": int(bar_t), "tz": tz,
                "title": f"{name} · {sym} {tf}{price} · {fmt_time(bar_t, tz)}"}

    def _pic_warm(self, g: dict) -> int:
        if g.get("kind") == "multi":
            return max([self._pic_warm(x["geom"]) for x in g["parts"]] or [0])
        if g.get("kind") == "indicator":
            return min(pictures.WARM_MAX, max([indicators.warmup(x) for x in (g["a"], g["b"]) if x["src"] == "ind"]
                                              or [0]))
        return 0

    def _pic_marks(self, rec: dict, rows: dict, cut: int, t_end: int) -> dict:
        """The alert's marks on the picture: a level / zone as zones, a line / period level / indicator as lines
        (values per drawn bar; an oscillator and its threshold on their own scale)."""
        sym, d = rec["symbol"], int(rec.get("digits") or 5)
        times = np.asarray(rows["t"][cut:], dtype=np.int64)
        t0 = int(times[0])
        o, h, lo, c, v = (np.asarray(rows[k], dtype=np.float64) for k in ("o", "h", "l", "c", "v"))
        zones, lines = [], []

        def add(g, cond):
            k = g["kind"]
            if k == "level":
                zones.append(pictures.level_zone(g["price"], t0, t_end, f"alert {g['price']:.{d}f}"))
            elif k == "zone":
                zones.append({"start": int(g.get("t1") or t0), "end": int(g.get("t2") or t_end), "low": g["low"],
                              "high": g["high"], "label": "alert zone", "color": pictures.MARK_COLOR, "opacity": 0.14})
            elif k == "line":
                lines.append({"name": "alert line", "values": level_at(g, times), "color": pictures.MARK_COLOR})
            elif k == "period":
                vals = self._period_level(sym, g, times)
                lines.append({"name": PERIOD_LEVELS[g["level"]].format(tf=g["tf"]), "values": vals,
                              "color": pictures.MARK_COLOR})
            elif k == "indicator":
                osc = any(x["src"] == "ind" and x["id"] in pictures.OSCILLATORS for x in (g["a"], g["b"]))
                for i, x in enumerate((g["a"], g["b"])):
                    if x["src"] == "ind":
                        mine = x["id"] in pictures.OSCILLATORS
                        prec = 2 if x["id"] in ("RSI", "STOCH") else 0 if x["id"] == "VOL" else d
                        vals = indicators.calc(x, o, h, lo, c, v)[cut:]
                        lines.append({"name": indicators.label(x), "values": vals,
                                      "color": (pictures.LINE_COLOR, "#00bcd4")[i], "scale": "osc" if mine else None,
                                      "precision": prec if mine else None})
                    elif x["src"] == "value":
                        if osc:
                            lines.append({"name": f"{x['value']:g}", "values": np.full(len(times), x["value"]),
                                          "color": pictures.MARK_COLOR, "width": 1, "scale": "osc", "precision": 2})
                        else:
                            zones.append(pictures.level_zone(x["value"], t0, t_end, f"{x['value']:.{d}f}"))
            elif k == "multi":
                for part in g["parts"]:
                    add(part["geom"], part["cond"])

        add(rec["geom"], rec.get("cond") or "")
        return {"zones": zones, "lines": lines}

    def picture_spec(self, rec: dict) -> dict:
        """The chart spec of one picture (``pictures.make_spec``): bars cut at the fire, the alert's marks."""
        sym, tf = rec["symbol"], rec["tf"]
        old = getattr(self._tl, "c", None)
        self._tl.c = {"fr": {}, "ind": {}, "held": None}
        try:
            fr, m1 = self._frame(sym, tf), self._frame(sym, "M1")
            rows = pictures.cut_bars(fr, m1, upto=int(rec["upto"]), part=rec.get("part"),
                                     bin_open=lambda t: self._bin_open(sym, tf, int(t)), n=pictures.PIC_BARS,
                                     warm=self._pic_warm(rec["geom"]))
            if not rows["t"]:
                raise pictures.PictureError(f"no {sym} {tf} bars before the fire")
            cut = max(0, len(rows["t"]) - pictures.PIC_BARS)
            t_end = self._bar_end(sym, tf, int(rows["t"][-1]))
            marks = self._pic_marks(rec, rows, cut, t_end)
            drawn = {k: rows[k][cut:] for k in ("t", "o", "h", "l", "c", "v")}
            drawn["fired"] = None if rows["fired"] is None else rows["fired"] - cut
            return pictures.make_spec(rec, drawn, marks=marks, bar_end=t_end, tz=rec.get("tz") or "MYT")
        finally:
            self._tl.c = old

    def _pictures_for(self, cfg: dict, ch: str, recs: list) -> tuple:
        """``(paths, captions, note)`` for one message on ``ch``: ``recs`` = [(seq, recipe)]. Nothing (and no note)
        when the channel takes no picture, the owner turned it off, or no browser is found: the text goes as before.
        Each picture is made once (``<alerts>/pictures/<seq>.png``) and reused by retries, the other channel and the
        Log's re-send; one that failed is not tried again."""
        if ch not in PICTURE_CHANNELS or not (cfg.get("pictures") or {}).get(ch, True):
            return [], [], ""
        recs = [(seq, r) for seq, r in recs if r][:pictures.MAX_PER_MESSAGE]
        if not recs or not pictures.status()["ok"]:
            return [], [], ""
        folder = self.store.folder / "pictures"
        paths, caps, fails = [], [], []
        if time.time() - self._pic_clean_at > 86400:
            self._pic_clean_at = time.time()
            pictures.clean_old(folder)
        todo = [(seq, r) for seq, r in recs if not pictures.picture_path(folder, seq).exists()
                and seq not in self._pic_fail]
        if todo:
            with pictures.Renderer(folder) as rd:
                for seq, r in todo:
                    try:
                        rd.render(seq, self.picture_spec(r))
                        self.pictures_made += 1
                    except Exception as exc:                     # noqa: BLE001 - the text goes anyway
                        self._pic_fail[seq] = str(exc)[:300]
        for seq, r in recs:
            pth = pictures.picture_path(folder, seq)
            if pth.exists():
                paths.append(pth)
                caps.append(r.get("title") or "")
            else:
                fails.append(self._pic_fail.get(seq) or "not made")
        note = ""
        if fails:
            note = (f"picture failed: {fails[0]}" if len(fails) == 1 else f"{len(fails)} pictures failed: {fails[0]}")
        return paths, caps, note

    def send_test(self, ch: str, picture: bool = False) -> str:
        """The Channels panel's test message; with ``picture`` a chart picture too (the last 120 M15 bars of EURUSD,
        or the first symbol, with a level at the last close)."""
        cfg = self.store.config(raw=True)
        text = f"ChartLab test message: alerts can reach you here. ({fmt_time(_now(), cfg.get('tz') or 'MYT')})"
        if not picture:
            return send(ch, cfg[ch], "ChartLab test message", text, {"test": True})
        if ch not in PICTURE_CHANNELS:
            raise AlertError(f"{ch} messages carry no picture (Telegram and e-mail do)")
        st = pictures.status(force=True)
        if not st["ok"]:
            raise AlertError(f"no chart picture on this PC: {st['why']}")
        syms = [x["symbol"] for x in self.feed.symbols()] if hasattr(self.feed, "symbols") else ["EURUSD"]
        sym = "EURUSD" if "EURUSD" in syms else syms[0]
        m1 = self.feed.frame(sym, "M1")
        if not len(m1.t):
            raise AlertError(f"{sym} has no bars")
        try:
            digits = int(self.feed.symbol_info(sym).get("digits") or 5)
        except Exception:                                        # noqa: BLE001
            digits = 5
        last = float(m1.c[-1])
        a = {"tf": "M1", "geom": {"kind": "level", "price": last}, "cond": "touch", "chart_tf": "M15"}
        rec = self._pic_recipe(a, sym, int(m1.t[-1]), "M1", close=last, name="ChartLab test picture", digits=digits,
                               tz=cfg.get("tz") or "MYT")
        folder = self.store.folder / "pictures"
        try:
            with pictures.Renderer(folder) as rd:
                pth = rd.render("test", self.picture_spec(rec))
        except Exception as exc:                                 # noqa: BLE001
            raise AlertError(f"the test picture failed: {exc}") from None
        self.pictures_made += 1
        return send(ch, cfg[ch], "ChartLab test message", text + "\nWith a chart picture of " + sym + " M15.",
                    {"test": True}, pictures=[pth], captions=[rec["title"]])

    def _system_event(self, name: str, body: str, channels: list, **extra) -> dict:
        tz, now = self._cfg().get("tz") or "MYT", self._clock()
        return self.store.add_event({"alert": None, "symbol": "", "name": name, "bar_t": None, "price": None,
                                     "text": f"{name}\n{body}\nDetected {fmt_time(now, tz)}",
                                     "channels": channels, "detected": int(now), "sent": {}, **extra})

    def _active_channels(self) -> list:
        with self.store.lock:
            return sorted({c for a in self.store.alerts if a["status"] == "active" for c in a["channels"]} | {"app"})

    def _check_health(self, now: float) -> list:
        """One "live feed down" message once the live layer has been down / stale for HEALTH_GRACE_S, one "back"."""
        st = self._live_status()
        if st is None:
            return []
        state = "ok" if st.get("state") == "live" else "down"
        h = self.health
        if state != h["state"]:
            h["state"], h["since"] = state, now
        ev = None
        if state == "down" and h["reported"] != "down" and now - h["since"] >= HEALTH_GRACE_S:
            h["reported"] = "down"
            # "paused": a priceData job runs its own MT5 sessions and its why says to keep the terminal CLOSED
            paused = st.get("state") == "paused"
            ev = ("ChartLab: live feed DOWN", f"The FTMO terminal feed is {st.get('state')}: {st.get('why')}. "
                  + ("ChartLab carries on by itself when you open the terminal after that. " if paused
                     else "Open the FTMO terminal again; ChartLab carries on by itself. "
                     if st.get("terminal_open") is False else "")
                  + "Alerts fire again when it is back (the missed minutes are caught up and checked; a touch made "
                    "meanwhile is reported, marked LATE).")
        elif state == "ok" and h["reported"] == "down":
            h["reported"] = "ok"
            ev = ("ChartLab: live feed back", f"The FTMO terminal feed is live again (server {st.get('server_now')}).")
        if ev is None:
            return []
        return [self._system_event(ev[0], ev[1], self._active_channels(), health=state)]

    def _check_heartbeat(self, now: float) -> list:
        """The optional daily "ChartLab alive" message (config ``heartbeat``)."""
        hb = self._cfg().get("heartbeat") or {}
        if not hb.get("enabled"):
            self.hb_next = None
            return []
        try:
            g = {"daily": _hhmm(hb.get("at"), "the heartbeat's time"), "tz": _zone(hb.get("tz")), "days": list(range(7))}
        except AlertError:
            return []
        if self.hb_next is None:
            self.hb_next = next_time(g, now)
            return []
        if now < self.hb_next:
            return []
        self.hb_next = next_time(g, now)
        with self.store.lock:
            n = sum(1 for a in self.store.alerts if a["status"] == "active")
        live = self._live_status()
        body = (f"{n} active alert(s); " + (f"live feed {live.get('state')}" if live else "no live feed (alerts fire "
                                                                                          "when priceData gets bars)")
                + (f"; data to {fmt_time(max(self.data_last.values()), 'MYT')}" if self.data_last else ""))
        chans = ["app"] + [c for c in hb.get("channels") or [] if c in EXTERNAL]
        return [self._system_event("ChartLab alive", body, chans, heartbeat=True)]

    # ----------------------------------------------------------- life signs
    def _alive(self, force: bool = False, stopped: bool = False) -> None:
        now = _now()
        if not force and now - self._alive_at < ALIVE_EVERY_S:
            return
        self._alive_at = now
        self.store._write("alive.json", {"t": int(now), "pid": os.getpid(), "stopped": bool(stopped)})

    def _report_gap(self) -> None:
        """At start: a message when ChartLab was not running for more than GAP_S while alerts were active."""
        prev = self.store._read("alive.json", None)
        now = _now()
        try:
            self._alive(force=True)
        except OSError:
            pass
        if not isinstance(prev, dict) or not prev.get("t") or now - prev["t"] < GAP_S:
            return
        with self.store.lock:
            n = sum(1 for a in self.store.alerts if a["status"] == "active")
        if not n:
            return
        tz = self._cfg().get("tz") or "MYT"
        how = "was stopped" if prev.get("stopped") else "was not running (no clean stop)"
        ev = self._system_event("ChartLab is running again",
                                f"ChartLab {how} from {fmt_time(prev['t'], tz)} to {fmt_time(now, tz)} "
                                f"({int((now - prev['t']) // 60)} min); {n} active alert(s) were not checked then. "
                                "Bars from that time are checked now (a touch then is reported, marked LATE).",
                                self._active_channels(), gap=True)
        self._dispatch(ev)

    def _report_stop(self) -> None:
        """A clean stop: one "ChartLab stopped" message on the active alerts' outside channels, sent at once."""
        try:
            cfg = self._cfg()
            self._alive(force=True, stopped=True)
            chans = [c for c in self._active_channels() if c in EXTERNAL and (cfg.get(c) or {}).get("enabled")]
            if not cfg.get("notify_stop", True) or not chans:
                return
            with self.store.lock:
                n = sum(1 for a in self.store.alerts if a["status"] == "active")
            ev = self._system_event("ChartLab stopped",
                                    f"{n} active alert(s) are not checked until ChartLab runs again.",
                                    ["app"] + chans, stopped=True)
            ev["sent"] = {"app": "shown in the page"}
            self.store.log_event(ev)
            res = {}
            for ch in chans:
                try:
                    res[ch] = send(ch, cfg[ch], ev["name"], ev["text"], self._payload(ev), timeout=5)
                except SendError as exc:
                    res[ch] = f"error: {exc}"
            self._mark(ev["seq"], res)
        except Exception:                                        # noqa: BLE001 - a stop never fails on it
            self.last_error = traceback.format_exc(limit=3)

    # ----------------------------------------------------------- sending: the outbox
    def _quiet(self, cfg: dict, ch: str, now: float) -> bool:
        q = cfg.get("quiet") or {}
        if not q.get("enabled") or ch not in (q.get("channels") or []):
            return False
        try:
            hours = _hours({"from": q.get("from"), "to": q.get("to"), "tz": q.get("tz"), "days": None})
        except AlertError:
            return False
        return bool(in_hours(hours, int(now)))

    def _dispatch(self, ev: dict) -> None:
        self._dispatch_all([ev])

    def _dispatch_all(self, evs: list) -> None:
        """Fired events: shown in the page at once; each outside channel gets an outbox entry (or is skipped: off,
        quiet hours). The events go into the log now (one append for a pass); each channel's result is appended when
        it is settled."""
        if not evs:
            return
        cfg, now = self._cfg(), self._clock()
        skip = {}
        for ch in EXTERNAL:
            if not (cfg.get(ch) or {}).get("enabled"):
                skip[ch] = "skipped: channel off"
            elif self._quiet(cfg, ch, now):
                skip[ch] = "skipped: quiet hours"
        items = []
        for ev in evs:
            sent = dict(ev.get("sent") or {})
            for ch in ev.get("channels") or []:
                if ch == "app":
                    sent["app"] = "shown in the page"
                elif ch in EXTERNAL:
                    sent[ch] = skip.get(ch, "queued")
                    if ch not in skip:
                        items.append({"seq": ev["seq"], "ch": ch, "tries": 0, "next": now,
                                      "name": ev.get("name", ""), "text": ev["text"], "payload": self._payload(ev),
                                      "pic": ev.get("pic")})
            ev["sent"] = sent
        self.store.log_events(evs)
        if items:
            with self._out_lock:
                self._outbox += items
                self.store.save_outbox(self._outbox)
            self._wake.set()

    @staticmethod
    def _payload(ev: dict) -> dict:
        return {k: ev.get(k) for k in ("alert", "symbol", "name", "tf", "bar_t", "price", "level", "link", "message")}

    def _mark(self, seq: int, results: dict) -> None:
        """Each channel's result onto the event in memory (copy on write: the page may be reading it) and the log."""
        if not results:
            return
        with self.store.lock:
            for ev in self.store.events:
                if ev.get("seq") == seq:
                    ev["sent"] = {**(ev.get("sent") or {}), **results}
        self.store.log_delivery(seq, results)

    def _sender(self) -> None:
        while not self._stop.is_set():
            try:
                self.pump()
            except Exception:                                    # noqa: BLE001 - keep the sender alive
                self.last_error = traceback.format_exc(limit=3)
            with self._out_lock:
                wait = min([max(0.2, it["next"] - _now()) for it in self._outbox] or [30.0])
            self._wake.wait(min(wait, 30.0))
            self._wake.clear()

    def pump(self, now: float | None = None) -> int:
        """Send what is due in the outbox: on Telegram / e-mail one digest when DIGEST_MIN or more are due at once,
        else one by one. A failure is tried again after BACKOFF_S, then given up. Returns the messages sent."""
        now = _now() if now is None else now
        cfg = self._cfg()
        with self._out_lock:
            due = [it for it in self._outbox if it["next"] <= now]
        if not due:
            return 0
        done, sent_n = [], 0
        by_ch: dict = {}
        for it in due:
            by_ch.setdefault(it["ch"], []).append(it)
        for ch, items in by_ch.items():
            conf = cfg.get(ch) or {}
            if not conf.get("enabled"):
                for it in items:
                    self._mark(it["seq"], {ch: "skipped: channel off"})
                    done.append(it)
                continue
            digest = len(items) >= DIGEST_MIN and ch in DIGEST_CHANNELS
            for grp in ([items] if digest else [[it] for it in items]):
                if len(grp) == 1:
                    it = grp[0]
                    subject, text, payload = f"ChartLab alert: {it['name']}", it["text"], it["payload"]
                else:
                    subject = f"ChartLab: {len(grp)} alerts"
                    text = f"ChartLab: {len(grp)} alerts\n\n" + "\n\n".join(
                        f"{k + 1}) {x['text'][:600]}" for k, x in enumerate(grp))
                    payload = {"digest": [x["payload"] for x in grp]}
                pics, caps, pnote = self._pictures_for(cfg, ch, [(it["seq"], it.get("pic")) for it in grp])
                try:
                    res = send(ch, conf, subject, text, payload, pictures=pics, captions=caps)
                    if len(grp) > 1:
                        res = f"{res} (digest of {len(grp)})"
                    if pnote:
                        res = f"{res}; {pnote}"
                    for it in grp:
                        self._mark(it["seq"], {ch: res})
                        done.append(it)
                    sent_n += 1
                    self.sent_count += 1
                except SendError as exc:
                    for it in grp:
                        it["tries"] += 1
                        if it["tries"] > len(BACKOFF_S):
                            self._mark(it["seq"], {ch: f"failed after {it['tries']} tries: {exc}"})
                            done.append(it)
                        else:
                            delay = BACKOFF_S[it["tries"] - 1]
                            it["next"] = now + delay
                            self._mark(it["seq"], {ch: f"retry {it['tries']}/{len(BACKOFF_S)} in {delay} s: {exc}"})
        with self._out_lock:
            gone = {id(x) for x in done}
            self._outbox = [it for it in self._outbox if id(it) not in gone]
            self.store.save_outbox(self._outbox)
        return sent_n

    def deliver(self, ev: dict, channels=None) -> dict:
        """Send one event NOW on its channels (or ``channels``), two tries each: the Log's re-send, and tests. Its
        outbox entries for those channels are taken out first, so nothing goes twice."""
        cfg = self._cfg()
        subject = f"ChartLab alert: {ev.get('name', '')}"
        chans = list(channels if channels is not None else ev.get("channels") or [])
        with self._out_lock:
            keep = [it for it in self._outbox if not (it["seq"] == ev.get("seq") and it["ch"] in chans)]
            if len(keep) != len(self._outbox):
                self._outbox = keep
                self.store.save_outbox(self._outbox)
        results = {}

        def mark(ch, result):                                   # copy on write: the page may be reading `sent`
            results[ch] = result
            ev["sent"] = {**(ev.get("sent") or {}), ch: result}

        for ch in chans:
            if ch == "app":
                mark("app", "shown in the page")
                continue
            conf = cfg.get(ch) or {}
            if not conf.get("enabled"):
                mark(ch, "skipped: channel off")
                continue
            pics, caps, pnote = self._pictures_for(cfg, ch, [(ev.get("seq"), ev.get("pic"))])
            for attempt in (1, 2):
                try:
                    res = send(ch, conf, subject, ev["text"], self._payload(ev), pictures=pics, captions=caps)
                    mark(ch, f"{res}; {pnote}" if pnote else res)
                    self.sent_count += 1
                    break
                except SendError as exc:
                    mark(ch, f"error: {exc}")
                    if attempt == 1:
                        self._stop.wait(5)
        if ev.get("seq") is not None:
            self._mark(ev["seq"], results)
        return ev

    def resend(self, seq: int, channels=None) -> dict:
        """The Log's re-send: one logged event again, now, on its outside channels (or those given)."""
        ev = self.store.logged(int(seq))
        if ev is None:
            raise AlertError(f"no logged alert #{seq}")
        ev = json.loads(json.dumps(ev))
        chans = [c for c in (channels or ev.get("channels") or []) if c in EXTERNAL]
        if not chans:
            raise AlertError("nothing to re-send: the alert went to this page only (pick a channel)")
        out = self.deliver(ev, chans)
        return {"seq": ev["seq"], "sent": {c: out["sent"].get(c) for c in chans}}

    # ----------------------------------------------------------- the page's view: distance to the trigger
    def snapshot(self) -> dict:
        """{alert id: {price, level, dist_pips}} for the active / paused one-symbol price alerts: the last price (the
        forming minute's close in live mode, else the last M1 close) and the level now (a zone: its nearer edge, none
        inside; a period level: the one in force now)."""
        with self.store.lock:
            al = [json.loads(json.dumps(a)) for a in self.store.alerts
                  if a["status"] in ("active", "paused") and not a.get("scope")
                  and a["geom"]["kind"] in ("level", "line", "zone", "period")]
        out, prices = {}, {}
        self._tl.c = {"fr": {}, "ind": {}, "held": None}
        try:
            for a in al:
                sym = a["symbol"]
                try:
                    if sym not in prices:
                        f = self.feed.forming(sym, "M1") if getattr(self.feed, "live", None) is not None else None
                        if f:
                            prices[sym] = (float(f["c"]), int(f["t"]))
                        else:
                            m1 = self._frame(sym, "M1")
                            prices[sym] = (float(m1.c[-1]), int(m1.t[-1]) + 60) if len(m1.t) else (None, None)
                    px, t = prices[sym]
                    if px is None:
                        continue
                    g = a["geom"]
                    if g["kind"] == "zone":
                        lv = None if g["low"] <= px <= g["high"] else (g["low"] if px < g["low"] else g["high"])
                        dist = 0.0 if lv is None else lv - px
                    elif g["kind"] == "period":
                        v = float(self._period_level(sym, g, [t])[0])
                        lv, dist = (v, v - px) if np.isfinite(v) else (None, None)
                    else:
                        lv = float(level_at(g, [t])[0])
                        dist = lv - px
                    pip = a.get("pip") or 0.0001
                    out[a["id"]] = {"price": px, "level": lv,
                                    "dist_pips": None if dist is None else round(dist / pip, 1)}
                except Exception:                                # noqa: BLE001 - the list shows no distance then
                    continue
        finally:
            self._tl.c = None
        return out
