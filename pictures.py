"""Chart pictures for alert messages (round 6, F1; owner 2026-12-09: "prepare to send chart picture if browser exists ...
or else no no need send pic auto detect please").

A Telegram or e-mail alert carries a PNG of the chart at the moment it fired, when a headless browser (Microsoft Edge,
else Google Chrome) is found on this PC; otherwise the message goes as text only, as before. Nothing to set up.

* ``status()``: is a browser there (cached ``STATUS_TTL_S``, so a browser installed later is found).
* ``cut_bars(...)``: the bars of the picture, **ending at the fire**. The fired bar is drawn as it stood at the fire
  minute: built from M1 up to that minute (``upto``, exclusive) plus, for an intrabar touch, the M1 bar still forming
  then (``part``). No bar after the fire time is drawn (``tests/test_round6_pictures.py`` proves it with a planted
  builder that reads the frame to its end).
* ``make_spec(...)``: a ChartLab chart spec (candles, the alert's marks, the fired bar boxed, a caption).
* ``Renderer``: one headless browser session for a batch of pictures, ``RENDER_TIMEOUT_S`` each, pictures saved as
  ``<folder>/<seq>.png`` (atomic) and kept ``KEEP_DAYS``.

The alert engine (``alerts.py``) builds the recipe when an alert fires (``ev["pic"]``) and asks for pictures in its
SENDER thread, never in its check pass, so detection timing does not change. A picture is a picture, not evidence.
"""
from __future__ import annotations

import math
import os
import shutil
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

from . import browser, chart

PIC_BARS = 120                 # Q3: 120 bars ending at the fired bar
PIC_W, PIC_H = 1000, 560       # pixels
WARM_MAX = 3000                # at most this many bars before the picture for an indicator's warm-up
DEFAULT_TF = "M15"             # Q1: a price alert made before chart_tf was stored
RENDER_TIMEOUT_S = 20.0        # one picture: load, paint, screenshot
STATUS_TTL_S = 600.0           # the browser check is repeated after this
KEEP_DAYS = 30                 # pictures older than this are deleted
MAX_PER_MESSAGE = 10           # Q5: a digest carries up to 10 pictures (Telegram's album limit)
OSCILLATORS = ("RSI", "MACD", "ATR", "STOCH", "VOL")     # drawn on their own scale, not over the candles
FIRE_COLOR, MARK_COLOR, LINE_COLOR = "#f5a623", "#2962ff", "#e040fb"

_status_lock = threading.Lock()
_status_cache: dict = {"at": 0.0, "value": None}
_render_lock = threading.Lock()                          # one browser at a time on this PC


class PictureError(RuntimeError):
    pass


# ---------------------------------------------------------------------------------------------------- detection
def status(force: bool = False) -> dict:
    """``{ok, browser, name, why}``: whether alert pictures can be made here. Cached ``STATUS_TTL_S``."""
    now = time.monotonic()
    with _status_lock:
        v = _status_cache["value"]
        if v is not None and not force and now - _status_cache["at"] < STATUS_TTL_S:
            return dict(v)
        path, why = browser.find_browser()
        v = {"ok": path is not None, "browser": path or "", "name": browser.browser_name(path), "why": why}
        _status_cache.update(at=now, value=v)
        return dict(v)


def reset_status() -> None:
    with _status_lock:
        _status_cache.update(at=0.0, value=None)


# ---------------------------------------------------------------------------------------------------- the bars
def _agg(t0: int, o, h, l, c, v) -> tuple:
    return (int(t0), float(o[0]), float(np.max(h)), float(np.min(l)), float(c[-1]),
            float(np.nansum(v)) if v is not None and len(v) else 0.0)


def cut_bars(tf_frame, m1_frame, *, upto: int, part: dict | None, bin_open, n: int = PIC_BARS,
             warm: int = 0) -> dict:
    """The picture's bars, ending at the fire. ``tf_frame`` / ``m1_frame``: objects with ``t o h l c`` (+ ``v``)
    arrays, UTC seconds, complete bars only. ``upto``: UTC end (exclusive) of the complete M1 minutes that count.
    ``part``: the M1 bar forming at an intrabar fire (``{t, o, h, l, c}``, ``t`` = ``upto``), else None.
    ``bin_open(t)``: the open of the picture timeframe's bin holding UTC time t.

    The bins before the fired one come from ``tf_frame`` (only those opening before the fired bin); the fired bin is
    built from M1 minutes in [its open, ``upto``) plus ``part``. Returns ``{t, o, h, l, c, v}`` lists of up to
    ``n + warm`` bars, oldest first, and ``fired`` = the index of the fired bar (the last) or None."""
    last_min = int(part["t"]) if part else int(upto) - 60
    bo = int(bin_open(last_min))
    tt = np.asarray(tf_frame.t, dtype=np.int64)
    k = int(np.searchsorted(tt, bo, side="left"))           # bars opening before the fired bin
    a = max(0, k - (n + warm - 1))
    rows = {key: list(np.asarray(getattr(tf_frame, key), dtype=np.float64)[a:k]) for key in ("o", "h", "l", "c")}
    rows["t"] = [int(x) for x in tt[a:k]]
    fv = getattr(tf_frame, "v", None)
    rows["v"] = list(np.asarray(fv, dtype=np.float64)[a:k]) if fv is not None else [0.0] * (k - a)
    mt = np.asarray(m1_frame.t, dtype=np.int64)
    i0, i1 = int(np.searchsorted(mt, bo, side="left")), int(np.searchsorted(mt, int(upto), side="left"))
    o = list(np.asarray(m1_frame.o[i0:i1], dtype=np.float64))
    h = list(np.asarray(m1_frame.h[i0:i1], dtype=np.float64))
    lo = list(np.asarray(m1_frame.l[i0:i1], dtype=np.float64))
    c = list(np.asarray(m1_frame.c[i0:i1], dtype=np.float64))
    mv = getattr(m1_frame, "v", None)
    v = list(np.asarray(mv[i0:i1], dtype=np.float64)) if mv is not None else [0.0] * (i1 - i0)
    if part:
        o.append(float(part["o"])); h.append(float(part["h"])); lo.append(float(part["l"])); c.append(float(part["c"]))
        v.append(float(part.get("v") or 0.0))
    fired = None
    if o:
        bar = _agg(bo, o, h, lo, c, v)
        for key, x in zip(("t", "o", "h", "l", "c", "v"), bar):
            rows[key].append(x)
        fired = len(rows["t"]) - 1
    keep = n + warm
    if len(rows["t"]) > keep:
        rows = {key: vals[-keep:] for key, vals in rows.items()}
        fired = None if fired is None else len(rows["t"]) - 1
    rows["fired"] = fired
    return rows


# ---------------------------------------------------------------------------------------------------- the spec
def _clean(vals) -> list:
    out = []
    for x in vals:
        x = float(x)
        out.append(x if math.isfinite(x) else None)
    return out


def make_spec(rec: dict, rows: dict, *, marks: dict, bar_end: int, tz: str = "MYT") -> dict:
    """A ChartLab spec for one picture. ``rows``: from ``cut_bars`` (already cut to the drawn bars). ``marks``:
    ``{zones: [...], lines: [{name, values, scale?, color?}]}`` from the engine. ``bar_end``: the fired bin's end."""
    t = rows["t"]
    if not t:
        raise PictureError("no bars before the fire")
    tf, d = rec["tf"], int(rec.get("digits") or 5)
    block = {"time": t, "open": rows["o"], "high": rows["h"], "low": rows["l"], "close": rows["c"]}
    zones = list(marks.get("zones") or [])
    if rows.get("fired") is not None:          # the fired bar: an amber band over the whole picture's height
        i = rows["fired"]
        zones.append({"start": t[i], "end": int(bar_end), "low": float(min(rows["l"])), "high": float(max(rows["h"])),
                      "color": FIRE_COLOR, "opacity": 0.18})
    inds = []
    for ln in marks.get("lines") or []:
        inds.append({k: v for k, v in {"name": ln["name"], "values": _clean(ln["values"]), "color": ln.get("color"),
                                       "width": ln.get("width", 2), "scale": ln.get("scale"),
                                       "precision": ln.get("precision")}.items() if v is not None})
    return chart.spec(rec["symbol"], {tf: block}, default_tf=tf, zones=zones or None,
                      indicators={tf: inds} if inds else None, title=rec.get("title") or rec["symbol"],
                      precision=d, source="ftmo", tz=tz, exchange="FTMO", period_label=f"{tf} · {rec['symbol']}",
                      magnet_px=0)


def level_zone(price: float, t0: int, t1: int, label: str, color: str = MARK_COLOR) -> dict:
    """A horizontal level across the picture (a zone drawn as one line)."""
    return {"start": int(t0), "end": int(t1), "low": float(price), "high": float(price), "label": label,
            "color": color, "style": "line", "width": 2}


# ---------------------------------------------------------------------------------------------------- rendering
def picture_path(folder: Path, seq) -> Path:
    return Path(folder) / f"{seq}.png"


def clean_old(folder: Path, days: float = KEEP_DAYS, now: float | None = None) -> int:
    """Delete pictures older than ``days``; returns how many."""
    folder, now = Path(folder), time.time() if now is None else now
    n = 0
    if not folder.is_dir():
        return 0
    for p in folder.glob("*.png"):
        try:
            if now - p.stat().st_mtime > days * 86400:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


class Renderer:
    """Renders specs to PNGs with ONE headless browser session (started at the first picture, closed by ``close``).
    ``render(seq, spec)`` -> the PNG's path; raises PictureError (with the reason) when it cannot."""

    def __init__(self, folder: Path, *, exe: str | None = None, timeout: float = RENDER_TIMEOUT_S,
                 width: int = PIC_W, height: int = PIC_H):
        self.folder = Path(folder)
        self.exe, self.timeout, self.width, self.height = exe, float(timeout), width, height
        self._b = None
        self._tmp = None
        self.count = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _browser(self):
        if self._b is None:
            st = status()
            exe = self.exe or st["browser"]
            if not exe:
                raise PictureError(st["why"] or "no browser")
            _render_lock.acquire()
            try:
                self._b = browser.Browser(width=self.width, height=self.height, timeout=self.timeout, exe=exe)
                self._b.__enter__()
            except Exception as exc:                             # noqa: BLE001
                self._b = None
                _render_lock.release()
                raise PictureError(f"the browser did not start: {exc}") from None
            self._tmp = Path(tempfile.mkdtemp(prefix="chartlab_pic_"))
        return self._b

    def render(self, seq, spec: dict) -> Path:
        problems = chart.validate(spec)
        if problems:
            raise PictureError("bad picture spec: " + "; ".join(problems[:3]))
        b = self._browser()
        self.folder.mkdir(parents=True, exist_ok=True)
        page = chart.render(spec, self._tmp / f"p{seq}.html", inline_lib=True)
        b.errors.clear()
        try:
            b.goto(Path(page).resolve().as_uri() + "?shot=1")
            b.wait("window.__chartlabSettled === true", timeout=self.timeout)
            b.eval("ChartLab.frame().then(function () { return ChartLab.frame(); })", timeout=self.timeout)
            bad = [e for e in b.errors if e.startswith("exception")]
            if bad:
                raise PictureError(f"the page failed: {bad[0][:200]}")
            out = picture_path(self.folder, seq)
            tmp = out.with_suffix(".png.tmp")
            b.screenshot(tmp)
            os.replace(tmp, out)
        except PictureError:
            raise
        except Exception as exc:                                 # noqa: BLE001 - a timeout, a closed browser
            self.close()                                         # a fresh browser for the next picture
            raise PictureError(f"{type(exc).__name__}: {exc}") from None
        finally:
            try:
                Path(page).unlink()
            except OSError:
                pass
        self.count += 1
        return out

    def close(self) -> None:
        if self._b is not None:
            try:
                self._b.close()
            finally:
                self._b = None
                _render_lock.release()
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None
