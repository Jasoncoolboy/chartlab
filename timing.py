"""How long the server takes, and whether the whole process stalls (round 7, owner 2026-12-10: "when changing time frame
taking few seconds to reflect changes compared to prior was faster").

The switch could not be made slow on this PC (docs/ROUND7_PLAN.md §2). One cause cannot be tested without the FTMO terminal:
priceData's live layer runs inside this process and calls the terminal for every live symbol each second. If such a call
holds Python's lock (the GIL) while a freshly started terminal is slow to answer, every request of the server waits with it.
These instruments show it on the next live run:

* ``Timings``: per API path the number of requests, the median and the maximum time (``/api/info`` ``timing``), the
  requests still running, and every request over ``SLOW_S`` appended to ``workspace/logs/slow.jsonl``.
* ``StallMonitor``: a thread that sleeps 100 ms at a time. If it wakes more than ``STALL_S`` late, nothing in this process
  could run meanwhile (the GIL was held, or the PC was busy): it records how late, the requests that were running, and
  where every other thread is right then (the thread that held the lock is usually still on the line after its call).

Nothing here changes what the server answers. The page keeps its own switch times (``WS.debug().switches``).
"""
from __future__ import annotations

import collections
import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Optional

SLOW_S = 1.0             # a request slower than this goes to the slow log
STALL_S = 0.3            # the heartbeat woke this much later than asked: a stall
TICK_S = 0.1             # the heartbeat's sleep
SUSPEND_S = 60.0         # later than this: the PC slept (not a stall of this process)
KEEP = 200               # times kept per path for the median
LOG_BYTES = 1_000_000    # slow.jsonl is rotated to slow.1.jsonl past this
WATCH = ("chartlab", "price_data", "priceData", "MetaTrader5")


def _where(frame, depth: int = 3) -> list:
    """The innermost frames of one thread that are ChartLab's, priceData's or the MT5 package's (else the innermost),
    as ``file:line function``."""
    out, f, first = [], frame, None
    while f is not None and len(out) < depth:
        co = f.f_code
        name = f"{Path(co.co_filename).name}:{f.f_lineno} {co.co_name}"
        if first is None:
            first = name
        if any(w in co.co_filename for w in WATCH):
            out.append(name)
        f = f.f_back
    return out or ([first] if first else [])


class SlowLog:
    """``workspace/logs/slow.jsonl``: one JSON object a line, rotated once at ``LOG_BYTES``."""

    def __init__(self, path: Optional[Path]):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()

    def add(self, rec: dict) -> None:
        if self.path is None:
            return
        line = json.dumps(rec, separators=(",", ":"), default=str) + "\n"
        with self._lock:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if self.path.exists() and self.path.stat().st_size > LOG_BYTES:
                    os.replace(self.path, self.path.with_name(self.path.stem + ".1.jsonl"))
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(line)
            except OSError:                               # never a reason for a request to fail
                pass


class Timings:
    """Per-path request times and the requests running now (one per handler thread)."""

    def __init__(self, log: Optional[SlowLog] = None, clock=time.perf_counter):
        self.log = log or SlowLog(None)
        self.clock = clock
        self._lock = threading.Lock()
        self.times: dict = collections.defaultdict(lambda: collections.deque(maxlen=KEEP))
        self.counts: collections.Counter = collections.Counter()
        self.maxes: dict = {}
        self.slow = 0
        self.inflight: dict = {}                          # thread id -> (path, query, start)

    def begin(self, path: str, query: str = "") -> None:
        with self._lock:
            self.inflight[threading.get_ident()] = (path, query[:120], self.clock())

    def forget(self) -> None:
        """A long-lived request (the push stream) is not timed."""
        with self._lock:
            self.inflight.pop(threading.get_ident(), None)

    def end(self) -> Optional[float]:
        """The request on this thread finished: its seconds (None when nothing was begun)."""
        now = self.clock()
        with self._lock:
            got = self.inflight.pop(threading.get_ident(), None)
            if got is None:
                return None
            path, query, t0 = got
            dt = now - t0
            self.times[path].append(dt)
            self.counts[path] += 1
            self.maxes[path] = max(self.maxes.get(path, 0.0), dt)
            slow = dt > SLOW_S
            if slow:
                self.slow += 1
        if slow:
            self.log.add({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "slow request", "path": path,
                          "query": query, "ms": round(dt * 1000, 1)})
        return dt

    def running(self) -> list:
        now = self.clock()
        with self._lock:
            return [{"path": p, "query": q, "ms": round((now - t0) * 1000, 1)} for p, q, t0 in self.inflight.values()]

    def info(self) -> dict:
        with self._lock:
            paths = {p: {"n": self.counts[p], "median_ms": round(statistics.median(xs) * 1000, 1),
                         "max_ms": round(self.maxes.get(p, 0.0) * 1000, 1)}
                     for p, xs in self.times.items() if xs}
            return {"paths": paths, "slow": self.slow, "slow_s": SLOW_S}


class StallMonitor:
    """The heartbeat (see the module text). ``stalls`` keeps the last 50."""

    def __init__(self, timings: Optional[Timings] = None, log: Optional[SlowLog] = None, *, tick: float = TICK_S,
                 threshold: float = STALL_S, autostart: bool = True):
        self.timings, self.log = timings, log or SlowLog(None)
        self.tick, self.threshold = float(tick), float(threshold)
        self.stalls: collections.deque = collections.deque(maxlen=50)
        self.count, self.worst, self.suspended = 0, 0.0, 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        if autostart:
            self.start()

    def start(self) -> "StallMonitor":
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="chartlab-stall-monitor", daemon=True)
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        me = threading.get_ident()
        while not self._stop.is_set():
            t0 = time.perf_counter()
            self._stop.wait(self.tick)
            late = time.perf_counter() - t0 - self.tick
            if late <= self.threshold or self._stop.is_set():
                continue
            if late > SUSPEND_S:                         # the PC slept: not this process
                self.suspended += 1
                continue
            frames = sys._current_frames()
            names = {t.ident: t.name for t in threading.enumerate()}
            where = {names.get(i, str(i)): _where(f) for i, f in frames.items() if i != me}
            rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "stall", "ms": round(late * 1000, 1),
                   "running": self.timings.running() if self.timings else [],
                   "threads": {k: v for k, v in where.items() if v}}
            self.stalls.append(rec)
            self.count += 1
            self.worst = max(self.worst, late)
            self.log.add(rec)

    def info(self) -> dict:
        return {"count": self.count, "worst_ms": round(self.worst * 1000, 1), "threshold_ms": self.threshold * 1000,
                "suspended": self.suspended, "last": list(self.stalls)[-5:]}
