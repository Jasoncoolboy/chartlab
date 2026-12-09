"""The push stream (round 6 Phase 2, v0.16.0; ``docs/ROUND6_PLAN.md`` section 4).

``GET /api/stream?charts=EURUSD:M15:<last complete bar>,...&seq=<alert seq>&quotes=A,B&distance=1`` answers with
Server-Sent Events over one open connection per window. A message carries only what changed:

* ``bars``: per chart, the ``/api/live`` answer (``feeds.live_bars``: the complete bars after the last one this stream
  sent, the bar forming, ``rev``) plus ``id`` (``SYMBOL:TF`` as asked) and ``after`` (the bar it continues from). The
  page applies it only when it holds that bar and can take it now; otherwise it asks ``/api/live`` itself, so a message
  is never applied over a gap;
* ``events``: the alert events after the stream's sequence (as ``/api/alerts/events``);
* ``quotes``: the watchlist quotes that changed (as ``/api/quotes``);
* ``distance``: the alerts' distance list, at most every 2 s, while asked for (as ``/api/alerts/distance``);
* ``status``: the live layer's status when it changes;
* ``hello`` first (the stream's id, the alert sequence now), ``ping`` every 15 s when nothing else went.

ONE hub thread computes every stream's messages. It wakes when priceData's live layer ENDS a pass
(``LiveSync.wait_pass``, priceData 2026-12-09; an older priceData: every 200 ms) and when an alert fires (the store's
listener), so a new bar or tick reaches the page within milliseconds of the sync instead of up to a second later.
Each stream has a bounded queue: a window that stops reading loses its own stream (the page falls back to polling) and
never slows the hub or another window. Live bars are display and alerts only (priceData's rule), never a tested or
quoted number.
"""
from __future__ import annotations

import itertools
import json
import queue
import threading
import time
from typing import Dict, List, Optional

PING_S = 15.0           # a keep-alive when nothing else went
QUEUE_MAX = 200         # messages waiting for one window; past it the window loses its stream
POLL_S = 0.2            # an older priceData without LiveSync.wait_pass: look this often
WAIT_S = 1.0            # the longest one wait for a pass lasts
DIST_S = 2.0            # the distance list's period while a window asks for it
MAX_CHARTS = 64
MAX_QUOTES = 400


class StreamError(ValueError):
    """A bad stream request (answered 400 with this text)."""


def parse_charts(text: str) -> List[dict]:
    """``SYM:TF[:last],...`` -> ``[{id, symbol, tf, after}]``; ``after`` None = from the last complete bar."""
    out, seen = [], set()
    parts = [p.strip() for p in (text or "").split(",") if p.strip()]
    if len(parts) > MAX_CHARTS:
        raise StreamError(f"charts: at most {MAX_CHARTS}")
    for part in parts:
        bits = part.split(":")
        if len(bits) not in (2, 3) or not bits[0] or not bits[1]:
            raise StreamError(f"charts: {part!r} is not SYMBOL:TF[:last bar]")
        after = None
        if len(bits) == 3 and bits[2] not in ("", "-"):
            try:
                after = int(bits[2])
            except ValueError:
                raise StreamError(f"charts: {part!r}: the last bar is not a number") from None
        key = f"{bits[0].upper()}:{bits[1]}"
        if key not in seen:
            seen.add(key)
            out.append({"id": key, "symbol": bits[0].upper(), "tf": bits[1], "after": after})
    return out


def sse(kind: str, data: dict) -> bytes:
    """One Server-Sent Event."""
    return f"event: {kind}\ndata: {json.dumps(data, separators=(',', ':'), allow_nan=False)}\n\n".encode("utf-8")


class Stream:
    """One window's stream: what it asked for and what it was last sent."""
    _ids = itertools.count(1)

    def __init__(self, charts: List[dict], seq: Optional[int], quotes: List[str], distance: bool):
        self.id = next(Stream._ids)
        self.charts = {c["id"]: {**c, "form": None, "rev": None, "sent": False} for c in charts}
        self.seq = seq
        self.quotes = list(dict.fromkeys(q.upper() for q in quotes))[:MAX_QUOTES]
        self.sent_quotes: Dict[str, dict] = {}
        self.distance = bool(distance)
        self.dist_at = 0.0
        self.sent_dist = None
        self.status = None
        self.q: "queue.Queue" = queue.Queue(QUEUE_MAX)
        self.dead = threading.Event()
        self.why = ""
        self.opened = time.time()
        self.sent = 0

    def put(self, kind: str, data: dict) -> bool:
        if self.dead.is_set():
            return False
        try:
            self.q.put_nowait((kind, data))
        except queue.Full:
            self.kill("the window stopped reading")
            return False
        self.sent += 1
        return True

    def kill(self, why: str) -> None:
        """End the stream: the writer sends ``close`` (if it can) and returns; the page falls back to polling."""
        if self.dead.is_set():
            return
        self.why = why
        self.dead.set()
        try:
            self.q.put_nowait(("close", {"why": why}))
        except queue.Full:                       # a full queue: the writer sees ``dead`` at its next look
            pass


class LiveHub:
    """Computes every stream's messages after each live pass (module docstring). Started by the first stream."""

    def __init__(self, feed, store=None, engine=None, liveset=None, *, clock=time.time, autostart: bool = True):
        self.feed, self.store, self.engine, self.liveset = feed, store, engine, liveset
        self.clock = clock
        self.autostart = autostart                 # False: tests call ``step()`` themselves
        self.streams: Dict[int, Stream] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._waiter: Optional[threading.Thread] = None
        self.passes = 0
        self.wakeups = {"pass": 0, "poll": 0, "poke": 0}
        self.last_pass_ms = 0.0
        self.last_error = ""
        self.killed = 0
        if store is not None and isinstance(getattr(store, "listeners", None), list):
            store.listeners.append(self.poke)

    @property
    def hooked(self) -> bool:
        """The live layer tells us when a pass ends (priceData's ``wait_pass``)."""
        return callable(getattr(self.feed.live, "wait_pass", None))

    # ------------------------------------------------------------------ streams
    def open(self, charts: List[dict], seq: Optional[int] = None, quotes=(), distance: bool = False) -> Stream:
        """A new stream (its ``hello`` already queued). An unknown symbol or timeframe raises (the request's 400)."""
        if self._stop.is_set():
            raise StreamError("the server is stopping")
        checked = []
        for c in charts:
            sym, tf = self.feed._check(c["symbol"], c["tf"])
            checked.append({**c, "symbol": sym, "tf": tf})
        now_seq = self.store.seq if self.store is not None else None
        if seq is not None and now_seq is not None and int(seq) > now_seq:
            seq = now_seq                          # the server restarted with a shorter log: from its sequence
        s = Stream(checked, None if seq is None else int(seq), list(quotes), distance)
        s.put("hello", {"id": s.id, "live": self.feed.live is not None, "seq": now_seq, "ping_s": PING_S,
                        "hooked": self.hooked})
        with self._lock:
            self.streams[s.id] = s
        if self.liveset is not None:              # an open chart keeps its symbol live, as /api/live does
            for c in checked:
                self.liveset.touch(c["symbol"])
        if self.autostart:
            self.start()
        self.poke()
        return s

    def close(self, s: Stream) -> None:
        s.kill(s.why or "closed")
        with self._lock:
            self.streams.pop(s.id, None)

    def poke(self, *_a) -> None:
        self.wakeups["poke"] += 1
        self._wake.set()

    # ------------------------------------------------------------------ running
    def start(self) -> "LiveHub":
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return self
            self._thread = threading.Thread(target=self._run, daemon=True, name="chartlab-stream")
            if self.hooked:
                self._waiter = threading.Thread(target=self._wait_passes, daemon=True, name="chartlab-stream-pass")
        self._thread.start()
        if self._waiter is not None:
            self._waiter.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            streams = list(self.streams.values())
            self.streams.clear()
        for s in streams:
            s.kill("the server is stopping")
        for t in (self._thread, self._waiter):
            if t is not None and t is not threading.current_thread():
                t.join(timeout=5)

    def _wait_passes(self) -> None:
        live, n = self.feed.live, None
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                got = live.wait_pass(n, timeout=WAIT_S)
            except Exception:                                    # noqa: BLE001 - keep the hub alive
                self._stop.wait(POLL_S)
                continue
            if n is not None and got != n:
                self.wakeups["pass"] += 1
                self._wake.set()
            elif time.monotonic() - t0 < 0.05:                  # the layer stopped: its wait returns at once
                self._stop.wait(POLL_S)
            n = got

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self._wake.wait(WAIT_S if self._waiter is not None else POLL_S):
                self.wakeups["poll"] += 1
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                self.step()
            except Exception as exc:                              # noqa: BLE001 - one bad pass never ends streams
                self.last_error = f"{type(exc).__name__}: {exc}"

    # ------------------------------------------------------------------ one pass
    def step(self, now: Optional[float] = None) -> int:
        """One pass over every stream; returns the messages queued. Each answer is computed once per pass."""
        t0 = time.perf_counter()
        now = self.clock() if now is None else float(now)
        with self._lock:
            streams = [s for s in self.streams.values() if not s.dead.is_set()]
        if not streams:
            return 0
        stamp = round(now, 3)
        status = self.feed.live_status()
        bars: dict = {}
        quotes = None
        want_q = sorted({q for s in streams for q in s.quotes})
        if want_q:
            quotes = self.feed.quotes(want_q)
        dist = None
        sent = 0
        for s in streams:
            if status != s.status:
                if not s.put("status", {"status": status, "stamp": stamp}):
                    continue
                s.status = status
                sent += 1
            for ch in s.charts.values():
                key = (ch["symbol"], ch["tf"], ch["after"])
                j = bars.get(key)
                if j is None:
                    try:
                        j = bars[key] = self.feed.live_bars(ch["symbol"], ch["tf"], after=ch["after"])
                    except Exception as exc:                      # noqa: BLE001 - e.g. a symbol priceData removed
                        j = bars[key] = {"live": False, "error": str(exc)}
                if not j.get("live"):
                    continue
                form = j.get("forming")
                if ch["sent"] and not j.get("t") and form == ch["form"] and j.get("rev") == ch["rev"]:
                    continue                                       # nothing new for this chart
                msg = {k: v for k, v in j.items() if k != "status"}
                msg.update(id=ch["id"], after=ch["after"], stamp=stamp)
                if not s.put("bars", msg):
                    break
                sent += 1
                ch["sent"], ch["form"], ch["rev"] = True, form, j.get("rev")
                if j.get("t"):
                    ch["after"] = int(j["t"][-1])
                if j.get("more"):
                    self._wake.set()                               # more than one page waiting: the next pass at once
            if s.dead.is_set():
                continue
            if self.store is not None and s.seq is not None:
                ev = self.store.events_since(s.seq)
                if ev:
                    seq = max(int(e["seq"]) for e in ev)
                    if s.put("events", {"events": ev, "seq": seq, "stamp": stamp}):
                        s.seq = seq
                        sent += 1
            if quotes is not None and s.quotes:
                changed = {k: v for k, v in quotes.items() if k in s.quotes and s.sent_quotes.get(k) != v}
                if changed and s.put("quotes", {"quotes": changed, "stamp": stamp}):
                    s.sent_quotes.update(changed)
                    sent += 1
            if s.distance and self.engine is not None and now - s.dist_at >= DIST_S:
                if dist is None:
                    dist = self.engine.snapshot()
                s.dist_at = now
                if dist != s.sent_dist and s.put("distance", {"distance": dist, "stamp": stamp}):
                    s.sent_dist = dist
                    sent += 1
        with self._lock:
            for s in [x for x in self.streams.values() if x.dead.is_set()]:
                self.killed += 1
                del self.streams[s.id]
        self.passes += 1
        self.last_pass_ms = (time.perf_counter() - t0) * 1000
        return sent

    def info(self) -> dict:
        with self._lock:
            n = len(self.streams)
        return {"streams": n, "passes": self.passes, "wakeups": dict(self.wakeups), "hooked": self.hooked,
                "last_pass_ms": round(self.last_pass_ms, 2), "killed": self.killed, "error": self.last_error}
