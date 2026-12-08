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
from pathlib import Path
from typing import Callable, Optional

from . import pricedata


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

    # ------------------------------------------------------------------ asking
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
