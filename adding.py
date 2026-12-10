"""Adding a symbol to priceData, from ChartLab's side (round 5 Phase 5, owner 2026-12-07).

Owner: "a symbol that priceData does not have is downloaded, through priceData" (Q3: queued additions run "as soon as
you close it", the FTMO terminal; ChartLab tells you, it never closes it).

ChartLab only ASKS and READS. ``request`` writes the request through priceData's own ``additions.request_add`` and
starts priceData's runner (``scripts/add_symbol.py --queue``); priceData's job does every step - spec probe, dump from
2019, the audits as gates, build, a second session, costs PREPARED for review - and records its progress in
``data/additions/<SYM>.json``, which ``summary`` reads. Nothing here touches priceData's data.

While an addition waits or runs, and while any priceData job holds its maintenance lock (the 06:30 refresh too), the
FTMO terminal must stay closed: ``busy_text`` is what the page's banner, ``/api/terminal/open`` and the
terminal-closed popup (``terminal.TerminalWatch``) say instead of offering to open it.
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import pricedata


# The steps an addition goes through (priceData's ``additions.STATES`` up to ``built``) and about how long each takes.
# Measured on priceData's first real addition (US100, 2026-12-09; its ``result.seconds``): probe 14 s, gates 7 s,
# build + promote 190 s, second session 640 s, costs 53 s. Its download took 26 min, but the download itself ended
# after 2 min: the terminal then hung on exit for 24 min, which priceData's dump now ends after 60 s
# (``run_dump_incremental.ps1``, 2026-12-09), so about 3 min is expected.
STEPS = ("queued", "waiting", "probing", "dumping", "verifying", "building", "second_session", "costs", "built")
EXPECTED_S = {"probing": 15, "dumping": 180, "verifying": 10, "building": 190, "second_session": 640, "costs": 55}
STEP_LOG = {"dumping": "dump.log", "second_session": "second_session.log"}
STALL_S = 20.0                     # a queued request with no runner and no job for this long has nothing running it


def _when(text) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def _tail(path: Path, n: int = 5, max_bytes: int = 16384) -> list:
    """The last ``n`` non-empty lines of a text file (read from its end; a log is never read whole)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    lines = [x.strip() for x in data.decode("utf-8", errors="replace").splitlines() if x.strip()]
    return lines[-n:]


class Unavailable(RuntimeError):
    """The priceData at this root cannot add symbols (it predates its symbol registry, 2026-12-08)."""


class Additions:
    """priceData's additions at ``root`` (``data_root``: where the requests live, tests point it at a scratch folder;
    ``spawn``: how the runner starts, tests never start a real one)."""

    def __init__(self, root=None, *, data_root=None, spawn: Callable = None, ttl: float = 1.0):
        self.root = Path(root or pricedata.DEFAULT_ROOT)
        self.data_root = Path(data_root) if data_root else self.root
        self.spawn, self.ttl = spawn, float(ttl)
        self._cache = (0.0, None)

    # ------------------------------------------------------------------ priceData's modules
    def _mods(self):
        add = pricedata.additions_module(self.root)
        if add is None:
            raise Unavailable("this priceData cannot add symbols yet (no price_data/additions.py): update priceData")
        return add, pricedata.jobs_module(self.root)

    @property
    def available(self) -> bool:
        try:
            self._mods()
            return True
        except Unavailable:
            return False

    # ------------------------------------------------------------------ reading
    def summary(self, fresh: bool = False) -> dict:
        """``{available, requests, job, runner, terminals, about_min}`` (priceData's ``additions.summary``), cached
        for ``ttl`` seconds: the page polls it, the popup looks every second."""
        t, doc = self._cache
        if doc is not None and not fresh and time.monotonic() - t < self.ttl:
            return doc
        try:
            add, _ = self._mods()
        except Unavailable as exc:
            doc = {"available": False, "why": str(exc), "requests": [], "job": None, "runner": None, "terminals": 0}
        else:
            doc = {"available": True, **add.summary(self.data_root)}
            doc["active"] = [r["symbol"] for r in doc["requests"] if r.get("state") in add.ACTIVE]
        self._cache = (time.monotonic(), doc)
        return doc

    def states(self) -> dict:
        """symbol -> its latest request (``state``, ``label``, ``why``, ...)."""
        return {r["symbol"]: r for r in self.summary().get("requests") or []}

    def busy_text(self, summary: Optional[dict] = None) -> Optional[str]:
        """Why the FTMO terminal must stay closed right now, or None: a priceData job holds the maintenance lock, or
        an addition waits for the terminal to close."""
        s = summary or self.summary()
        job = s.get("job")
        if job:
            step = f" ({job['step']})" if job.get("step") else ""
            what = job.get("what") or job.get("job") or "a priceData job"
            if job.get("job") == "add_symbol":
                return f"priceData is {what}{step}: keep the FTMO terminal closed until it finishes."
            return f"priceData is busy: {what}{step}. Keep the FTMO terminal closed until it finishes."
        active = s.get("active") or []
        if active:
            n = s.get("about_min") or 20
            return (f"priceData will add {', '.join(active)} as soon as the FTMO terminal is closed (about {n} min "
                    "each): keep it closed until it finishes.")
        return None

    def check(self, symbol: str, catalog: Optional[dict] = None) -> dict:
        """Can priceData's job add ``symbol``? priceData's own ``check_request`` (read-only): ``{ok: True, symbol,
        broker, class, ...}`` or ``{ok: False, why}``."""
        add, _ = self._mods()
        try:
            return {"ok": True, **add.check_request(self.data_root, symbol, catalog)}
        except add.AdditionError as exc:
            return {"ok": False, "why": str(exc)}

    def cannot_add(self) -> Callable[[dict], Optional[str]]:
        """A function: FTMO catalogue row -> why priceData's job cannot add it, or None (its class is one the job
        adds; the card runs the full check). priceData's own ``classify``."""
        try:
            add, _ = self._mods()
        except Unavailable as exc:
            why = str(exc)
            return lambda row: why

        def why_not(row: dict) -> Optional[str]:
            cls, why = add.classify(row.get("folder", ""), base=row.get("currency_base", ""),
                                    profit=row.get("currency_profit", ""), desc=row.get("description", ""))
            return None if cls else (why or "priceData's job has no audit rules for it")
        return why_not

    def progress(self, symbol: str, now: Optional[datetime] = None) -> dict:
        """What the card shows while ``symbol`` is added (priceData's name or FTMO's): the request; every step with
        its state (done / running / next / skipped), when it started, how long it took or has run, and about how long
        it takes; the job's last log lines and the running step's own; the files the job has staged; why it waits;
        ``stalled`` when a queued request has nothing running it (no runner, no job, for ``STALL_S``)."""
        add, _ = self._mods()
        name = str(symbol or "").strip().upper()
        req = add.read_request(self.data_root, name)
        if req is None:
            for r in add.read_requests(self.data_root):
                if str(r.get("broker") or "").upper() == name:
                    req = r
                    break
        if req is None:
            raise ValueError(f"no request for {symbol}")
        now = now or datetime.now()
        s = self.summary(fresh=True)
        state = req.get("state")
        hist = req.get("history") or []
        seq = [(h.get("state"), _when(h.get("t")), h.get("why") or "") for h in hist]
        info = {}
        for k, (st, t, why) in enumerate(seq):
            if st not in info:
                info[st] = (t, seq[k + 1][1] if k + 1 < len(seq) else None, why)
        cur = STEPS.index(state) if state in STEPS else None
        order = [x for x in STEPS if x in info or STEPS.index(x) >= 2]
        reached = [x for x in order if x in info]
        steps = []
        for st in order:
            t0, end, why = info.get(st, (None, None, ""))
            if st not in info:
                kind = "not_run" if state in add.DONE else (
                    "skipped" if cur is not None and STEPS.index(st) < cur else "next")
            elif st == state and state in add.ACTIVE:
                kind = "running"
            elif state in ("failed", "cancelled") and reached and st == reached[-1]:
                kind = state                                   # the step it ended in
            else:
                kind = "done"
            if kind == "running" and t0 is not None:
                secs = max(0.0, (now - t0).total_seconds())
            elif t0 is not None and end is not None:
                secs = max(0.0, (end - t0).total_seconds())
            else:
                secs = None
            steps.append({"state": st, "label": add.LABEL.get(st, st), "kind": kind,
                          "at": t0.isoformat(timespec="seconds") if t0 else None, "why": why,
                          "secs": None if secs is None else round(secs, 1), "expected_s": EXPECTED_S.get(st)})
        run = Path(self.data_root) / req["run"] if req.get("run") else None
        log = _tail(run / "job.log") if run else []
        step_log = _tail(run / STEP_LOG[state], 3) if run and state in STEP_LOG else []
        staged = []
        if run and (run / "stage").is_dir():
            for f in sorted((run / "stage").rglob("*")):
                if f.is_file() and f.suffix.lower() in (".csv", ".parquet"):
                    try:
                        staged.append({"name": f.name, "mb": round(f.stat().st_size / 1e6, 1)})
                    except OSError:
                        pass
        waits = []
        job = s.get("job")
        if state in ("queued", "waiting"):
            if job and job.get("job") != "add_symbol":
                what = job.get("what") or job.get("job") or "a priceData job"
                waits.append(f"priceData is busy: {what}" + (f" ({job['step']})" if job.get("step") else "")
                             + ". The addition starts when it ends.")
            if s.get("terminals"):
                n = s["terminals"]
                waits.append(f"{n} MT5 terminal{'s are' if n != 1 else ' is'} open: close the FTMO terminal and the "
                             "addition starts by itself.")
            if req.get("why") and state == "waiting":
                waits.append(str(req["why"]))
        upd = _when(req.get("updated_at"))
        idle = (now - upd).total_seconds() if upd else None
        stalled = (state in ("queued", "waiting") and not s.get("runner") and not job
                   and idle is not None and idle >= STALL_S)
        total_expected = sum(EXPECTED_S.values())
        left = sum(EXPECTED_S.get(x["state"], 0) for x in steps if x["kind"] == "next")
        if steps and any(x["kind"] == "running" for x in steps):
            r = next(x for x in steps if x["kind"] == "running")
            left += max(0.0, (r["expected_s"] or 0) - (r["secs"] or 0))
        return {"symbol": req.get("symbol"), "broker": req.get("broker"), "state": state,
                "label": req.get("label") or add.LABEL.get(state, state), "why": req.get("why") or "",
                "requested_at": req.get("requested_at"), "requested_by": req.get("requested_by"),
                "updated_at": req.get("updated_at"), "idle_s": None if idle is None else round(idle, 1),
                "active": state in add.ACTIVE, "steps": steps, "log": log, "step_log": step_log, "staged": staged,
                "waits": waits, "stalled": stalled, "runner": s.get("runner"), "job": job,
                "terminals": s.get("terminals", 0), "expected_total_s": total_expected,
                "left_s": round(left) if state in add.ACTIVE else 0, "result": req.get("result"), "run": req.get("run")}

    # ------------------------------------------------------------------ asking
    def start(self) -> dict:
        """Start priceData's runner again for a request that waits with nothing running it ("Start again"):
        priceData's own ``ensure_runner`` (it starts nothing when the runner runs, or when nothing is queued)."""
        add, _ = self._mods()
        out = add.ensure_runner(self.data_root, spawn=self.spawn)
        self._cache = (0.0, None)
        return out

    def request(self, symbol: str, catalog: Optional[dict] = None, by: str = "ChartLab") -> dict:
        """Queue ``symbol`` (FTMO's name or the priceData name it gets) and start priceData's runner. Raises
        ``ValueError`` with priceData's reason when it cannot be added (an asset class without audit rules, ...)."""
        add, _ = self._mods()
        try:
            req = add.request_add(self.data_root, symbol, by=by, catalog=catalog)
        except add.AdditionError as exc:
            raise ValueError(str(exc)) from None
        runner = add.ensure_runner(self.data_root, spawn=self.spawn)
        self._cache = (0.0, None)
        return {"request": req, "runner": runner}

    def cancel(self, symbol: str) -> dict:
        add, _ = self._mods()
        try:
            req = add.cancel(self.data_root, str(symbol or "").upper())
        except add.AdditionError as exc:
            raise ValueError(str(exc)) from None
        self._cache = (0.0, None)
        return {"request": req}
