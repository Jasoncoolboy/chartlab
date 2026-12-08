"""Publish a system's setups to ChartLab's Workstation (round 5 Phase 7, owner request 12; guide: docs/SETUPS_GUIDE.md).

One inbox per system, one format, one helper:

    import sys; sys.path.insert(0, r"C:\\personalCode\\tradingProjects")      # the folder that CONTAINS chartlab
    from chartlab import setups_io
    path = setups_io.publish(system="engulfingCore", study="s8e", rows=rows, clock="ftmo",
                             symbol="EURUSD", timeframe="M15",
                             meta={"commit": "abc1234", "data_end": "2026-12-08 23:59", "notes": "book D"})

writes ``<workspace>/setups/<system>/<YYYY-MM-DD>_<study>.json`` (the date is the Malaysian day it was generated,
as ChartLab shows MYT; ``meta.generated_at`` is UTC):

    {"meta":  {"system", "study", "generated_at" (UTC, ISO), "commit", "data_end", "notes", ...},
     "clock": "ftmo" | "utc" | "myt",     # the clock of every bare time in the rows: REQUIRED, never guessed
     "symbol": "EURUSD", "timeframe": "M15",
     "rows":  [{dir, entry_time, entry_price, stop, target, zone, label, id, symbol, exit_time, exit_price, net,
                net_unit, reason, ...}]}     # exactly what setups.setups_from_rows takes (a row's symbol wins)

* The rows get the page's own checks (``setups.setups_from_rows``) BEFORE anything is written, on the very text that is
  written: a bad row is refused with its number and id (``PublishError``), and nothing reaches the inbox.
* The write is atomic (a temp file in the same folder, then one rename), so ChartLab never reads half a file; a re-run
  of the same study on the same day replaces the file, and the review marks beside it (``<file>.review.json``) stay.
* The workspace is git-ignored: never commit it. A system keeps its own outputs wherever it likes; this folder is the
  one place ChartLab reads. A page is a picture, not evidence.

CLI twin: ``python run.py publish-setups --system S --study X --rows rows.json --clock ftmo --symbol EURUSD
--timeframe M15`` (``--rows`` may also hold a whole ``{clock, symbol, timeframe, rows, meta}`` document).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path

from . import setups, sources, timeframes

ROOT = Path(__file__).resolve().parent
DEFAULT_WORKSPACE = ROOT / "workspace"           # the server's default (server.DEFAULT_WORKSPACE)
# 1-61 characters, not ending in a dot (Windows drops a trailing dot: "abc." would be the folder "abc")
NAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,59}[A-Za-z0-9_-])?$")
RESERVED = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\..*)?$", re.I)   # Windows device names
FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(.+)$")  # <YYYY-MM-DD>_<study>
REVIEW_SUFFIX = ".review"                         # <file>.review.json beside each setups file
MAX_ROWS = 200_000


class PublishError(ValueError):
    """A setups document ChartLab would refuse; the message names the row (number and id) or the field."""


def inbox(workspace=None) -> Path:
    """The folder ChartLab reads setups from: ``<workspace>/setups`` (default ``chartlab/workspace``)."""
    return Path(workspace if workspace else DEFAULT_WORKSPACE) / "setups"


def _name(kind: str, value) -> str:
    v = str(value or "").strip()
    if not NAME.match(v) or v.endswith(REVIEW_SUFFIX) or ".." in v or RESERVED.match(v):
        raise PublishError(f"bad {kind} {value!r}: 1-61 letters, digits, '.', '_' or '-', starting with a letter or "
                           f"digit, not ending in '.' or {REVIEW_SUFFIX!r}, not a Windows device name (CON, NUL, ...)")
    return v


def _plain(o):
    """JSON for what a system's rows usually hold: numpy numbers, pandas / datetime times (a naive time stays bare,
    so it is read in ``clock``; an aware one keeps its offset), NaN, NaT and pd.NA -> null (an open trade's exit)."""
    if type(o).__name__ in ("NaTType", "NAType"):  # pandas: NaT.isoformat() is the text "NaT"
        return None
    if hasattr(o, "isoformat"):                   # datetime, date, pandas Timestamp
        return o.isoformat()
    if type(o).__name__ == "datetime64":          # numpy: .item() would give integer NANOSECONDS (read as seconds)
        import pandas as pd
        ts = pd.Timestamp(o)
        return None if ts is pd.NaT else ts.isoformat()
    if hasattr(o, "item"):                        # numpy scalars
        o = o.item()
        if isinstance(o, float) and not math.isfinite(o):
            return None
        return o
    if hasattr(o, "tolist"):                      # numpy arrays
        return o.tolist()
    raise TypeError(f"not JSON: {type(o).__name__}")


def _clean_nan(x):
    if isinstance(x, float) and not math.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _clean_nan(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clean_nan(v) for v in x]
    return x


def check(rows, *, clock, symbol: str = "", timeframe: str = "M15") -> list:
    """The page's own checks on ``rows`` (``setups.setups_from_rows``); returns the setups in UTC. Raises
    ``PublishError`` naming the row: ``row 3 (id 'eg-0042'): a long stop must be on the losing side ...``."""
    if not isinstance(rows, list):
        raise PublishError("rows must be a list of dicts")
    if len(rows) > MAX_ROWS:
        raise PublishError(f"{len(rows):,} rows: at most {MAX_ROWS:,} in one file (split the study)")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise PublishError(f"row {i}: not a dict ({type(r).__name__})")
    try:
        tf = timeframes.canonical(timeframe)
    except timeframes.TimeframeError as exc:
        raise PublishError(str(exc)) from None
    try:
        sources._need_clock(clock, "setup rows")
    except sources.ClockError as exc:
        raise PublishError(str(exc)) from None
    sym = str(symbol or "").strip().upper()
    if not sym:
        missing = [i for i, r in enumerate(rows) if not str(r.get("symbol") or "").strip()]
        if missing:
            raise PublishError(f"row {missing[0]}: no symbol (give symbol=, or a 'symbol' in every row)")
    try:
        return setups.setups_from_rows(rows, tf, clock=clock, symbol=sym, kind="setup")
    except (ValueError, TypeError, sources.ClockError) as exc:
        msg = str(exc)
        m = re.match(r"row (\d+): (.*)", msg, re.S)
        if m and int(m.group(1)) < len(rows):
            rid = rows[int(m.group(1))].get("id") or rows[int(m.group(1))].get("ref")
            if rid not in (None, ""):
                msg = f"row {m.group(1)} (id {str(rid)!r}): {m.group(2)}"
        raise PublishError(msg) from None


def document(system: str, study: str, rows, *, clock, symbol: str = "", timeframe: str, meta: dict | None = None,
             now: _dt.datetime | None = None) -> dict:
    """The document ``publish`` writes, checked: what is checked is exactly what is written (the rows go through JSON
    first, then the page's checks run on that)."""
    system, study = _name("system", system), _name("study", study)
    now = (now or _dt.datetime.now(_dt.timezone.utc)).astimezone(_dt.timezone.utc).replace(microsecond=0)
    m = dict(meta or {})
    for k, want in (("system", system), ("study", study)):
        if k in m and str(m[k]) != want:
            raise PublishError(f"meta.{k} {m[k]!r} differs from {k}={want!r}")
    m["system"], m["study"] = system, study
    m.setdefault("generated_at", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    for k in ("commit", "data_end", "notes"):
        m.setdefault(k, None)
    try:
        tf = timeframes.canonical(timeframe)
    except timeframes.TimeframeError as exc:
        raise PublishError(str(exc)) from None
    doc = {"meta": m, "clock": clock, "symbol": str(symbol or "").strip().upper(), "timeframe": tf, "rows": rows}
    try:
        text = json.dumps(doc, default=_plain, allow_nan=True)
    except (TypeError, ValueError) as exc:
        raise PublishError(f"not JSON: {exc}") from None
    doc = _clean_nan(json.loads(text))
    check(doc["rows"], clock=clock, symbol=doc["symbol"], timeframe=tf)
    return doc


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")   # one per writer
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def publish(system: str, study: str, rows, *, clock, symbol: str = "", timeframe: str, meta: dict | None = None,
            date: str | None = None, workspace=None, now: _dt.datetime | None = None) -> Path:
    """Check ``rows`` as ChartLab will and write them, atomically, to ``<workspace>/setups/<system>/<date>_<study>.json``
    (``date``: ``YYYY-MM-DD``, default the MYT day of ``meta.generated_at``). Returns the path. Raises ``PublishError``
    (nothing written) for a bad row, clock, timeframe, name or date."""
    doc = document(system, study, rows, clock=clock, symbol=symbol, timeframe=timeframe, meta=meta, now=now)
    day = date or myt_day(doc["meta"]["generated_at"])
    try:
        _dt.date.fromisoformat(day)
    except ValueError:
        raise PublishError(f"bad date {day!r}: YYYY-MM-DD") from None
    path = inbox(workspace) / doc["meta"]["system"] / f"{day}_{doc['meta']['study']}.json"
    _write_atomic(path, json.dumps(doc, ensure_ascii=False, indent=1, allow_nan=False))
    return path


def myt_day(generated_at: str) -> str:
    """``2026-12-08T17:50:00Z`` -> ``2026-12-09``: the day in Malaysia (UTC+8, no DST), the day ChartLab shows."""
    try:
        t = _dt.datetime.fromisoformat(str(generated_at).replace("Z", "+00:00"))
    except ValueError:
        raise PublishError(f"meta.generated_at {generated_at!r} is not an ISO time") from None
    if t.tzinfo is None:
        raise PublishError(f"meta.generated_at {generated_at!r} has no zone (write it in UTC, ...Z)")
    return (t.astimezone(_dt.timezone.utc) + _dt.timedelta(hours=8)).date().isoformat()


def split_name(rel: str) -> dict:
    """``"engulfingCore/2026-12-09_s8e"`` -> ``{system, date, study}``; a file directly in the inbox (the old flat
    layout) has no system, and a name without a date has none."""
    parts = rel.split("/")
    stem = parts[-1]
    m = FILE.match(stem)
    return {"system": parts[0] if len(parts) == 2 else "", "date": m.group(1) if m else "",
            "study": m.group(2) if m else stem}


def files(workspace=None) -> list:
    """Every setups file of the inbox as ``(rel, path)``: ``<name>.json`` (flat, the old layout) and
    ``<system>/<name>.json``; review files, temp files and names ChartLab would refuse are skipped."""
    return files_in(inbox(workspace))


def files_in(root: Path) -> list:
    out = []
    if not root.is_dir():
        return out
    for p in sorted(root.glob("*.json")) + sorted(root.glob("*/*.json")):
        rel = p.relative_to(root).with_suffix("").as_posix()
        if rel.endswith(REVIEW_SUFFIX) or not all(NAME.match(x) for x in rel.split("/")):
            continue
        out.append((rel, p))
    return out


# ---------------------------------------------------------------------------------------------- the server's view
MARKS = ("good", "bad", "maybe")
NOTE_MAX = 2000
SETUP_ID = re.compile(r"^[A-Za-z0-9._-]{1,200}$")        # setups.setups_from_rows makes every id fit this


class Inbox:
    """The Workstation's view of the inbox (``server.py``): the listing, cached per file by (mtime, size) so a poll
    costs one ``stat`` a file; one file's path, checked to stay inside the inbox; the review marks and notes beside
    each file (``<file>.review.json``, with a revision: a stale write gets the saved review back). Thread-safe."""

    def __init__(self, workspace=None):
        self.root = inbox(workspace)
        self._lock = threading.Lock()
        self._write = threading.Lock()
        self._cache: dict = {}                              # rel -> ((mtime_ns, size), summary)

    def resolve(self, rel: str) -> Path:
        parts = str(rel or "").split("/")
        if (not 1 <= len(parts) <= 2 or not all(NAME.match(x) and not RESERVED.match(x) for x in parts)
                or parts[-1].endswith(REVIEW_SUFFIX)):
            raise PublishError(f"bad setups file name {rel!r}: <name> or <system>/<name>; letters, digits, '.', '_' "
                               "and '-' only")
        p = self.root.joinpath(*parts[:-1], parts[-1] + ".json")
        root = self.root.resolve()
        if root not in p.resolve().parents:
            raise PublishError(f"bad setups file name {rel!r}")
        return p

    @staticmethod
    def _summary(p: Path) -> dict:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return {"error": f"not JSON: {exc}"[:300], "count": 0, "symbols": {}, "meta": {}}
        if isinstance(doc, list):
            doc = {"rows": doc}
        if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
            return {"error": "not a setups document: {clock, symbol, timeframe, rows: [...]}", "count": 0,
                    "symbols": {}, "meta": {}}
        sym, counts = str(doc.get("symbol") or "").upper(), {}
        for r in doc["rows"]:
            s = str((r.get("symbol") if isinstance(r, dict) else "") or sym).upper()
            counts[s] = counts.get(s, 0) + 1
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        return {"count": len(doc["rows"]), "symbols": counts, "timeframe": str(doc.get("timeframe") or ""),
                "clock": doc.get("clock"), "label": str(doc.get("label") or ""),
                "meta": {k: meta[k] for k in ("system", "study", "generated_at", "data_end", "commit", "notes")
                         if meta.get(k) is not None}}

    def listing(self) -> dict:
        """Every file with its system / study / date, rows, rows per symbol and meta, newest first within a system;
        ``stamp`` changes when any file is added, rewritten or removed (the page polls it)."""
        items, keys = [], []
        for rel, p in files_in(self.root):
            try:
                st = p.stat()
            except OSError:
                continue
            key = (st.st_mtime_ns, st.st_size)
            with self._lock:
                hit = self._cache.get(rel)
            if hit is None or hit[0] != key:
                hit = (key, self._summary(p))
                with self._lock:
                    self._cache[rel] = hit
            keys.append(f"{rel}|{key[0]}|{key[1]}")
            items.append({"name": rel, **split_name(rel), "mtime": st.st_mtime, "size": st.st_size, **hit[1]})
        with self._lock:
            for gone in set(self._cache) - {it["name"] for it in items}:
                del self._cache[gone]
        items.sort(key=lambda it: (it["system"] == "", it["system"].lower(), it["date"] == "",
                                   [-ord(c) for c in it["date"]], it["study"].lower()))
        return {"items": items, "files": [it["name"] for it in items], "folder": str(self.root),
                "stamp": hashlib.sha1("\n".join(sorted(keys)).encode()).hexdigest()[:16]}

    def review_path(self, rel: str) -> Path:
        p = self.resolve(rel)
        return p.with_name(p.name[:-len(".json")] + REVIEW_SUFFIX + ".json")

    def review(self, rel: str) -> dict:
        p = self.review_path(rel)
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            doc = {}
        except (OSError, ValueError) as exc:
            raise PublishError(f"{p.name} is damaged ({exc}); move it away to start a new review") from None
        try:
            return {"marks": dict(doc.get("marks") or {}), "notes": dict(doc.get("notes") or {}),
                    "rev": int(doc.get("rev") or 0), "saved_at": doc.get("saved_at")}
        except (TypeError, ValueError, AttributeError) as exc:
            raise PublishError(f"{p.name} is damaged ({exc}); move it away to start a new review") from None

    def put_review(self, rel: str, body: dict):
        """Save the whole review (``{marks: {id: good|bad|maybe}, notes: {id: text}, base: rev}``). Returns ``(True,
        saved)`` or, when ``base`` is not the saved revision, ``(False, the saved review)`` and nothing is written."""
        if not self.resolve(rel).exists():
            raise FileNotFoundError(rel)
        if not isinstance(body, dict):
            raise PublishError("a review is {marks, notes, base}")
        marks, notes = body.get("marks") or {}, body.get("notes") or {}
        if not isinstance(marks, dict) or not isinstance(notes, dict) or len(marks) + len(notes) > 2 * MAX_ROWS:
            raise PublishError("marks and notes are {setup id: value} maps")
        for k, v in marks.items():
            if not SETUP_ID.match(str(k)) or v not in MARKS:
                raise PublishError(f"mark {k!r}: {v!r} is not one of {', '.join(MARKS)}")
        for k, v in notes.items():
            if not SETUP_ID.match(str(k)) or not isinstance(v, str) or len(v) > NOTE_MAX:
                raise PublishError(f"note {k!r}: text of at most {NOTE_MAX} characters")
        base = body.get("base")
        if base is not None:
            try:
                base = int(base)
            except (TypeError, ValueError):
                raise PublishError(f"base {base!r}: the revision the review was loaded at (an integer)") from None
        with self._write:
            cur = self.review(rel)
            if base is not None and base != cur["rev"]:
                return False, cur
            now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            new = {"marks": marks, "notes": {k: v for k, v in notes.items() if v.strip()}, "rev": cur["rev"] + 1,
                   "saved_at": now}
            _write_atomic(self.review_path(rel), json.dumps(new, ensure_ascii=False, indent=1))
            return True, new
