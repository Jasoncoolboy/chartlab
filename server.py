"""ChartLab Workstation server: ``python run.py serve`` -> http://127.0.0.1:8765/

A small local web server (standard library only) for the workstation page (``assets/workstation/``). It serves bars
from a feed (``feeds.PriceDataFeed``: priceData only), the owner's drawings, layouts and setup files from a workspace
folder, and turns a chart into a frozen static ChartLab page (``/api/export``, the same generator as every other page).

Safety: it listens on 127.0.0.1 only, answers only requests whose Host is that address (no DNS rebinding), takes no
file path from the browser (symbols and timeframes are checked against priceData's catalogue, file names against a
strict pattern) and writes only inside the workspace folder.

API (every time is UTC epoch seconds)::

    GET  /api/info                                   feed, workspace, version
    GET  /api/symbols                                symbols with digits, pip, clean dates, timeframes
    GET  /api/bars?symbol&tf[&before | &after][&limit][&pre_clean=1]
    GET  /api/range?symbol&tf&from&to[&pre_clean=1]
    GET  /api/bins?symbol&tfs=M15,H1,H4&from&to      M1 bars + each one's bin per timeframe (replay)
    GET  /api/notes?symbol&tf[&check=0]              data notes (priceData's verdict + ChartLab's M1 check)
    GET  /api/costs?symbol[&price]                   priceData costs, all-in pips for 0 / 1 / 2 market fills
    GET  /api/drawings/{SYMBOL}     PUT same         the drawings saved for a symbol (JSON, times in UTC) and their
                                                     revision; a PUT with a stale `base` revision gets 409 + theirs
    GET  /api/layout                PUT same         the saved workstation layout
    GET  /api/setups                                 the setups inbox (setups_io.Inbox): workspace/setups/<system>/
                                                     <date>_<study>.json and the old flat files, each with its rows
                                                     per symbol and meta; `stamp` changes when any file does
    GET  /api/setups/{name}, /api/setups/{system}/{name}    one file, rows normalised to UTC (setups.setups_from_rows),
                                                     with its meta and its review
    GET  /api/setup-review?name=    PUT same         review marks / notes beside the file (<file>.review.json); a PUT
                                                     with a stale `base` revision gets 409 + the saved review
    POST /api/setups/parse                           {clock, symbol, timeframe, rows} -> the same, for pasted rows
    POST /api/export                                 {symbol, timeframes, from, to, zones, trades, title} -> static page
    GET  /exports/{name}.html                        an exported page
    POST /api/pages?name=&kind=html|spec             keep a static page (raw HTML, or a spec JSON rendered) for a tab
    GET  /api/pages                 DELETE /api/pages/{id}   the saved pages + the exports; delete a saved page
    GET  /pages/{id}.html                            a saved page (CSP sandbox: no same-origin, never the desk's API)
    GET  /api/alerts                POST same        alerts + the engine's status / make one (alerts.py)
    PUT  /api/alerts/{id}           DELETE same      pause / resume / edit / remove one (an edit re-arms it)
    POST /api/alerts/{id}/clone                      a copy, armed now
    POST /api/alerts/bulk           {action, ids}    pause / resume / delete / delete_triggered (ids null = all)
    GET  /api/alerts/events?since=N                  fired alerts after sequence N (the page polls it)
    GET  /api/alerts/log?before&limit&q&symbol&alert&failed    the Log (events.jsonl, rotated), newest first
    POST /api/alerts/resend         {seq, channels}  send a logged alert again, now
    GET  /api/alerts/distance                        each price alert's level now and its distance from the price
    GET  /api/alerts/meta                            conditions, indicators, zones, sounds the dialog offers
    GET  /api/alerts/config         PUT same         channels (Telegram, e-mail, webhook); secrets never sent back
    POST /api/alerts/test           {channel, picture?}  send a test message (+ a chart picture, round 6)
    POST /api/alerts/chats                           Telegram chats that messaged the bot (to find the chat id)
    POST /api/alerts/check                           check now (the engine also checks every interval_s)
    GET  /api/practice              PUT /api/practice/{name}   practice-trade journals from replay
    GET  /api/stream?charts=SYM:TF:last,...[&seq&quotes=A,B&distance=1]
                                                     live mode: Server-Sent Events, one connection per window: new
                                                     bars + forming bar per chart, fired alerts, quotes, distances,
                                                     the live status, the moment the live layer has them
                                                     (``stream.py``; 409 without live mode)
    GET  /api/live?symbol&tf[&after]                 live mode: complete bars after `after`, the bar forming, the
                                                     tick and the live layer's status ({"live": false} otherwise)
    GET  /api/quotes[?symbols=A,B]                    the watchlist: the last price against the last complete D1 close
                                                     (live: the forming minute's BID against the day before)
    POST /api/terminal/open                          live mode: start the FTMO terminal on the owner's click (nothing
                                                     when it runs; ``terminal.py``); /api/live's status has
                                                     ``terminal_open``
    GET  /api/watchlists            PUT same         the owner's watchlists ({doc, rev}); a PUT with a stale `base`
                                                     revision gets 409 + theirs (``watchlists.py``)
    GET  /api/catalog                                every symbol FTMO offers (the live layer's catalogue) + what
                                                     priceData holds + what is live + what is being added
    GET  /api/pricedata/additions                    priceData's add-symbol requests and their progress, the job
                                                     holding priceData, and ``busy``: why the terminal must stay
                                                     closed (``adding.py``)
    POST /api/pricedata/add         {symbol}         ask priceData to add a symbol (its own job does the work; the
                                                     reason when it cannot, e.g. an asset class without audit rules)
    POST /api/pricedata/cancel      {symbol}         cancel a request that has not started (queued / waiting)
    GET  /api/pricedata/check?symbol=                can priceData's job add it? (priceData's ``check_request``,
                                                     read-only: {ok, symbol, broker, class} or {ok: false, why})
    GET  /api/pricedata/progress?symbol=             one request's steps (done / running / next, times, expected),
                                                     the job's last log lines, staged files, why it waits, stalled
    POST /api/pricedata/start                        start priceData's runner again for a request nothing runs
                                                     (priceData's ``ensure_runner``; round 7)

LIVE (``python run.py serve --live``, owner 2026-12-04): the server runs priceData's ``LiveSync`` (the one reader of
the running FTMO terminal, ``price_data/live.py``), the feed splices its live layer onto every frame, the alert engine
checks every second and fires intrabar, and the page's charts follow the forming bar. Display and alerts only.
A terminal that closes while it runs brings a popup (``terminal.TerminalWatch``, Yes = open it again; ``--no-popup``
turns it off) and a banner with a button on the page; the live layer carries on by itself once the terminal is back.
"""
from __future__ import annotations

import hashlib
import collections
import json
import mimetypes
import queue
import re
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pandas as pd

from . import (__version__, adding, alerts, chart, feeds, pages, pictures, pricedata, setups, setups_io, sources,
               stream, terminal, timing, watchlists)

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "assets" / "workstation"
DEFAULT_WORKSPACE = ROOT / "workspace"
DEFAULT_PORT = 8765
MAX_BODY = 8 * 1024 * 1024
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".cjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
                ".json": "application/json; charset=utf-8"}


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _int(q: dict, key: str, default=None, required: bool = False):
    v = (q.get(key) or [None])[0]
    if v in (None, ""):
        if required:
            raise HttpError(400, f"missing {key!r}")
        return default
    try:
        return int(float(v))
    except ValueError:
        raise HttpError(400, f"{key!r} must be a number (UTC epoch seconds), got {v!r}") from None


def _str(q: dict, key: str, default=None, required: bool = False):
    v = (q.get(key) or [None])[0]
    if v in (None, ""):
        if required:
            raise HttpError(400, f"missing {key!r}")
        return default
    return v


def _flag(q: dict, key: str, default: bool = False) -> bool:
    v = _str(q, key)
    return default if v is None else v.lower() in ("1", "true", "yes", "on")


class Workspace:
    """The owner's files: drawings per symbol, the layout, setup files, exported pages."""

    def __init__(self, path: Path):
        self.path = Path(path)
        for sub in ("drawings", "setups", "exports", "alerts", "practice", "pages"):
            (self.path / sub).mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def file(self, sub: str, name: str, ext: str) -> Path:
        if not NAME.match(name or ""):
            raise HttpError(400, f"bad name {name!r}: letters, digits, '.', '_' and '-' only")
        p = (self.path / sub / f"{name}{ext}").resolve()
        if p.parent != (self.path / sub).resolve():
            raise HttpError(400, "bad name")
        return p

    def read_json(self, p: Path, default):
        if not p.exists():
            return default
        return json.loads(p.read_text(encoding="utf-8"))

    def write_json(self, p: Path, data) -> None:
        tmp = p.with_suffix(p.suffix + ".tmp")
        with self._lock:
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            tmp.replace(p)

    @staticmethod
    def rev(p: Path) -> str:
        """A file's revision: a hash of its bytes ("0" when it does not exist), so an edit from anywhere (another
        window, another browser, a Python script) changes it."""
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else "0"

    def drawings(self, sym: str) -> tuple:
        p = self.file("drawings", sym, ".json")
        with self._lock:
            return self.read_json(p, []), self.rev(p)

    def put_drawings(self, sym: str, drawings: list, base: str | None) -> tuple:
        """Save unless the file changed since revision `base` (compare and write under one lock): (ok, rev, theirs)."""
        p = self.file("drawings", sym, ".json")
        with self._lock:
            cur = self.rev(p)
            if base is not None and base != cur:
                return False, cur, self.read_json(p, [])
            self.write_json(p, drawings)
            return True, self.rev(p), None


def _setup_json(s: setups.Setup) -> dict:
    return {"id": s.id, "symbol": s.symbol, "tf": s.tf, "dir": s.dir, "label": s.label,
            "trigger_time": s.trigger_time, "entry_time": s.entry_time, "entry_price": s.entry_price,
            "stop": s.stop, "target": s.target, "rr": s.rr(), "zones": s.zone if isinstance(s.zone, list) else
            ([s.zone] if s.zone else []), "exit_time": s.exit_time, "exit_price": s.exit_price, "net": s.net,
            "net_unit": s.net_unit, "reason": s.reason, "lots": s.lots}


def parse_setups(doc, *, clock=None, symbol=None, timeframe=None, name="setups") -> dict:
    """A setups document -> rows normalised to UTC by ``setups.setups_from_rows`` (one implementation of the rules).

    ``doc`` is ``{"clock", "symbol", "timeframe", "label", "rows": [...]}`` or a bare list of rows (then ``clock`` must
    be given). The clock is REQUIRED: a guessed clock puts every setup 2-3 hours off.
    """
    if isinstance(doc, list):
        doc = {"rows": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("rows"), list):
        raise HttpError(400, "a setups document is {clock, symbol, timeframe, rows: [...]} or a list of rows")
    clk = doc.get("clock") or clock
    sym = str(doc.get("symbol") or symbol or "").upper()
    tf = str(doc.get("timeframe") or timeframe or "M15").upper()
    try:
        found = setups.setups_from_rows(doc["rows"], tf, clock=clk, symbol=sym, kind=str(doc.get("kind") or "setup"))
    except (ValueError, sources.ClockError, TypeError) as exc:
        raise HttpError(400, str(exc)) from None
    return {"name": name, "label": doc.get("label") or name, "clock": clk, "timeframe": tf,
            "count": len(found), "setups": [_setup_json(s) for s in found]}


def export_page(feed: feeds.PriceDataFeed, ws: Workspace, req: dict) -> dict:
    """A frozen static ChartLab page of a chart: ``pricedata.build_spec`` + ``chart.render`` (inline library)."""
    sym = feed.symbol_info(req.get("symbol"))["symbol"]
    tfs = [str(t).upper() for t in (req.get("timeframes") or [])]
    native = [t for t in tfs if t in feeds.NATIVE]
    if not native:
        raise HttpError(400, f"a static page carries priceData's native timeframes ({', '.join(feeds.NATIVE)}); "
                             f"got {tfs or 'none'}")
    try:
        lo, hi = int(req["from"]), int(req["to"])
    except (KeyError, TypeError, ValueError):
        raise HttpError(400, "export needs 'from' and 'to' (UTC epoch seconds)") from None
    if hi <= lo:
        raise HttpError(400, "'to' must be after 'from'")
    # The page window: the view, widened to at least 300 bars of the finest timeframe so its context is there too.
    native.sort(key=lambda t: feeds.SECONDS.get(t, 0))
    step = feeds.SECONDS.get(native[0], 3600)
    start = min(lo, hi - 300 * step)
    pre = bool(req.get("pre_clean"))
    # A timeframe with fewer than 2 bars in that window (MN on a two-week view) is left out, not an error.
    fit = []
    for tf in native:
        t = feed.frame(sym, tf, pre).t
        if int(np.searchsorted(t, hi + 50 * step)) - int(np.searchsorted(t, start)) >= 2:
            fit.append(tf)
    if not fit:
        raise HttpError(400, f"no timeframe of {', '.join(native)} has bars in that window")
    native = fit
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", str(req.get("name") or f"{sym}_{native[0]}_{lo}"))[:80].strip("._-")
    out = ws.file("exports", name or f"{sym}_{lo}", ".html")
    spec = pricedata.build_spec(
        sym, native, default_tf=(str(req.get("default_tf") or native[0]).upper()
                                 if str(req.get("default_tf") or native[0]).upper() in native else native[0]),
        start=pd.Timestamp(start, unit="s"), end=pd.Timestamp(hi + 50 * step, unit="s"),
        clock="utc", zones=req.get("zones") or None, trades=req.get("trades") or None,
        view={"from": lo, "to": hi}, title=req.get("title") or f"{sym} {native[0]}", tz=req.get("tz") or "MYT",
        root=feed.root, pre_clean=pre)
    chart.render(spec, out, title=req.get("title") or f"{sym} {native[0]}", inline_lib=True)
    return {"name": out.stem, "url": f"/exports/{out.name}", "path": str(out),
            "skipped": [t for t in tfs if t not in native]}


class CatalogReader:
    """priceData's ``read_catalog`` (``data/live/catalog.json``), parsed again only when the file changes."""

    def __init__(self, root):
        self.path = Path(root) / "data" / "live" / "catalog.json"
        self.root = root
        self._key, self._doc = None, None

    def read(self):
        try:
            st = self.path.stat()
        except FileNotFoundError:
            return None
        key = (st.st_mtime_ns, st.st_size)
        if key != self._key:
            try:
                self._doc = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return self._doc                       # mid-write (priceData replaces it atomically): the last one
            self._key = key
        return self._doc


class RequestCount:
    """Requests per path since the server started (``srv.requests``): the push stream's before / after measure."""

    def __init__(self):
        self._lock = threading.Lock()
        self.counts: collections.Counter = collections.Counter()

    def add(self, path: str) -> None:
        with self._lock:
            self.counts[path] += 1

    def snapshot(self) -> dict:
        with self._lock:
            return dict(self.counts)


def make_handler(feed: feeds.PriceDataFeed, ws: Workspace, port_ref: list, store: alerts.AlertStore,
                 engine: alerts.AlertEngine, hooks=None, watch: "watchlists.WatchlistStore" = None,
                 liveset: "watchlists.LiveSetKeeper" = None, hub: "stream.LiveHub" = None,
                 requests: RequestCount = None, timings: "timing.Timings" = None,
                 monitor: "timing.StallMonitor" = None):
    catalog = CatalogReader(feed.root)
    requests = requests or RequestCount()
    timings = timings or timing.Timings()
    drawings_of = lambda sym: ws.drawings(sym)[0]                       # noqa: E731 - an alert on a drawing
    inbox = setups_io.Inbox(ws.path)                                    # the setups systems publish (Phase 7)

    def setup_name(rel: str) -> str:
        try:
            inbox.resolve(rel)
        except setups_io.PublishError as exc:
            raise HttpError(400, str(exc)) from None
        return rel

    class Handler(BaseHTTPRequestHandler):
        server_version = f"ChartLab/{__version__}"
        # HTTP/1.1 keep-alive (round 5): the page's polls and bar pages reuse a connection instead of opening one each
        # time. Every answer carries Content-Length (``_send``); a request body is always read or the connection
        # closed (``_drain``). An idle connection is closed after ``timeout`` seconds, freeing its thread.
        protocol_version = "HTTP/1.1"
        timeout = 60
        # TCP_NODELAY: a push-stream message is one small write; with Nagle on, a second message inside Windows'
        # delayed-ACK window (up to 200 ms) waited for the first one's ACK (a pushed alert took ~250 ms, 2026-12-09)
        disable_nagle_algorithm = True

        def log_message(self, fmt, *args):          # quiet: errors are logged in _fail
            pass

        def handle_one_request(self):
            """Each request's time (round 7, ``timing.py``): begun by the route once its path is known."""
            try:
                super().handle_one_request()
            finally:
                timings.end()

        # ------------------------------------------------------------ plumbing
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in {f"127.0.0.1:{port_ref[0]}", f"localhost:{port_ref[0]}"}

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            return origin is None or origin in {f"http://127.0.0.1:{port_ref[0]}", f"http://localhost:{port_ref[0]}"}

        def _send(self, status: int, body: bytes, ctype: str, cache: bool = False):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            try:
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                self.close_connection = True            # the page went away (a reload, a closed tab): nothing to tell

        def _json(self, data, status: int = 200):
            self._send(status, json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _drain(self):
            """A body the route did not read is read here (up to MAX_BODY), or the connection is closed: left in the
            stream, it would be parsed as the next request."""
            if getattr(self, "_body_read", False):
                return
            self._body_read = True
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY or self.headers.get("Transfer-Encoding"):
                self.close_connection = True
            elif n:
                self.rfile.read(n)

        def _bars(self, out: dict):
            """A bars answer: binary with ``fmt=bin`` (``feeds.pack_binary``), else JSON."""
            if getattr(self, "_bin", False):
                return self._send(200, feeds.pack_binary(out), "application/octet-stream")
            return self._json(out)

        def _fail(self, exc: Exception):
            self._drain()
            if isinstance(exc, HttpError):
                return self._json({"error": str(exc)}, exc.status)
            if isinstance(exc, alerts.SendError):
                return self._json({"error": str(exc)}, 502)
            if isinstance(exc, (feeds.FeedError, sources.ClockError, FileNotFoundError, ValueError)):
                return self._json({"error": str(exc)}, 400)
            traceback.print_exc()
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise HttpError(413, f"body over {MAX_BODY // 1024 // 1024} MB")
            self._body_read = True
            raw = self.rfile.read(n) if n else b""
            try:
                return json.loads(raw.decode("utf-8") or "null")
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise HttpError(400, f"body is not JSON: {exc}") from None

        def _static(self, rel: str):
            p = (STATIC / rel).resolve()
            if STATIC.resolve() not in p.parents or not p.is_file() or p.suffix not in STATIC_TYPES:
                raise HttpError(404, "not found")
            self._send(200, p.read_bytes(), STATIC_TYPES[p.suffix], cache=p.suffix not in (".html",))

        def _page(self, p: Path):
            """A saved page, sandboxed by its own header too (opened outside the Workstation's frame)."""
            body = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", STATIC_TYPES[".html"])
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", pages.CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            try:
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                self.close_connection = True

        def _upload_page(self, q):
            """``POST /api/pages``: the raw page (or spec) as the body, up to ``pages.PAGE_MAX``."""
            try:
                n = int(self.headers.get("Content-Length") or -1)
            except ValueError:
                n = -1
            if n < 0:
                raise HttpError(411, "send the page with a Content-Length")
            if n > pages.PAGE_MAX:
                raise HttpError(413, f"the page is over {pages.PAGE_MAX // 1024 // 1024} MB")
            raw = self.rfile.read(n) if n else b""
            self._body_read = True
            return pages.save(ws.path / "pages", _str(q, "name", "page") or "page", raw, kind=_str(q, "kind"))

        def _stream(self, q):
            """``GET /api/stream``: Server-Sent Events until the page goes away, the hub drops the stream (the page
            stopped reading) or the server stops. No Content-Length: the connection closes with the stream."""
            timings.forget()                             # open for minutes: not a request to time
            if feed.live is None or hub is None:
                raise HttpError(409, "the stream needs live mode (python run.py serve --live)")
            if not self._origin_ok():
                raise HttpError(403, "cross-origin streams are refused")
            sub = hub.open(stream.parse_charts(_str(q, "charts", "") or ""), _int(q, "seq"),
                           [x for x in (_str(q, "quotes") or "").split(",") if x], _flag(q, "distance", False))
            self.close_connection = True
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(b"retry: 1000\n\n")
                self.wfile.flush()
                while True:
                    try:
                        kind, data = sub.q.get(timeout=1.0 if sub.dead.is_set() else stream.PING_S)
                    except queue.Empty:
                        kind, data = (("close", {"why": sub.why}) if sub.dead.is_set()
                                      else ("ping", {"t": round(time.time(), 3)}))
                    self.wfile.write(stream.sse(kind, data))
                    self.wfile.flush()
                    if kind == "close":
                        break
            except (ConnectionError, TimeoutError, OSError):
                pass                                    # the page went away (a reload, a closed tab)
            finally:
                hub.close(sub)

        # ------------------------------------------------------------ routes
        def do_GET(self):
            self._body_read, self._bin = False, False
            try:
                self._drain()
                if not self._host_ok():
                    raise HttpError(403, "this server answers 127.0.0.1 / localhost only")
                url = urlsplit(self.path)
                path, q = url.path, parse_qs(url.query)
                requests.add(path)
                timings.begin(path, url.query)
                self._bin = _str(q, "fmt") == "bin"
                if path == "/api/stream":
                    return self._stream(q)
                if path == "/favicon.ico":                # exported static pages ask for it
                    return self._send(204, b"", "image/x-icon", cache=True)
                if path in ("/", "/index.html"):
                    return self._static("index.html")
                if path.startswith("/ws/"):
                    return self._static(path[4:])
                if path.startswith("/pages/lib/"):
                    name = path[len("/pages/lib/"):]
                    if name not in pages.LIB_FILES:
                        raise HttpError(404, "not found")
                    return self._send(200, (ROOT / "assets" / name).read_bytes(), STATIC_TYPES[".js"], cache=True)
                if path.startswith("/pages/") and path.endswith(".html"):
                    pp = pages.path_of(ws.path / "pages", path[len("/pages/"):-5])
                    if not pp.exists():
                        raise HttpError(404, "no such page (deleted?)")
                    return self._page(pp)
                if path == "/api/pages":
                    return self._json(pages.listing(ws.path / "pages", ws.path / "exports"))
                if path.startswith("/exports/") and path.endswith(".html"):
                    p = ws.file("exports", path[len("/exports/"):-5], ".html")
                    if not p.exists():
                        raise HttpError(404, "no such export")
                    return self._send(200, p.read_bytes(), STATIC_TYPES[".html"])
                if path == "/api/info":
                    return self._json({"version": __version__, "feed": feed.name, "root": str(feed.root),
                                       "workspace": str(ws.path), "groups": feeds.GROUPS,
                                       "live": feed.live is not None,
                                       "stream": {"available": feed.live is not None and hub is not None,
                                                  **(hub.info() if hub is not None else {})},
                                       "liveset": liveset.status() if liveset is not None else None,
                                       "additions": hooks["additions"].available,
                                       "timing": {**timings.info(),
                                                  "stalls": monitor.info() if monitor is not None else None}})
                if path == "/api/pricedata/additions":
                    s = hooks["additions"].summary(fresh=True)
                    return self._json({**s, "busy": hooks["additions"].busy_text(s)})
                if path in ("/api/pricedata/check", "/api/pricedata/progress"):
                    sym = _str(q, "symbol", required=True)
                    try:
                        if path.endswith("/check"):
                            return self._json(hooks["additions"].check(sym, catalog.read()))
                        return self._json(hooks["additions"].progress(sym))
                    except adding.Unavailable as exc:
                        raise HttpError(501, str(exc)) from None
                    except ValueError as exc:
                        raise HttpError(404, str(exc)) from None
                if path == "/api/live":
                    if liveset is not None:
                        liveset.touch(_str(q, "symbol", required=True))
                    return self._json(feed.live_bars(_str(q, "symbol", required=True), _str(q, "tf", required=True),
                                                     after=_int(q, "after"), limit=_int(q, "limit", 500)))
                if path == "/api/symbols":
                    return self._json({"symbols": feed.symbols()})
                if path == "/api/watchlists":
                    doc, rev = watch.get()
                    return self._json({"doc": doc, "rev": rev})
                if path == "/api/catalog":
                    live_set = getattr(feed.live, "symbols", None) if feed.live is not None else None
                    return self._json(watchlists.catalog_view(catalog.read(), feed.symbols(), live_set,
                                                              brokers=pricedata.broker_names(feed.root),
                                                              adding=hooks["additions"].states(),
                                                              cannot_add=hooks["additions"].cannot_add()))
                if path == "/api/quotes":
                    syms = [x for x in (_str(q, "symbols") or "").split(",") if x] or None
                    return self._json({"quotes": feed.quotes(syms), "live": feed.live is not None})
                if path == "/api/bars":
                    return self._bars(feed.bars(_str(q, "symbol", required=True), _str(q, "tf", required=True),
                                                before=_int(q, "before"), after=_int(q, "after"),
                                                limit=_int(q, "limit", 3000),
                                                pre_clean=_flag(q, "pre_clean"), raw=self._bin))
                if path == "/api/range":
                    return self._bars(feed.range(_str(q, "symbol", required=True), _str(q, "tf", required=True),
                                                 _int(q, "from", required=True), _int(q, "to", required=True),
                                                 pre_clean=_flag(q, "pre_clean"), raw=self._bin))
                if path == "/api/bins":
                    tfs = [t for t in (_str(q, "tfs", "") or "").split(",") if t]
                    return self._bars(feed.bins(_str(q, "symbol", required=True), tfs,
                                                _int(q, "from", required=True), _int(q, "to", required=True),
                                                pre_clean=_flag(q, "pre_clean"), raw=self._bin))
                if path == "/api/notes":
                    return self._json({"notes": feed.notes(_str(q, "symbol", required=True),
                                                           _str(q, "tf", required=True),
                                                           pre_clean=_flag(q, "pre_clean"),
                                                           check=_flag(q, "check", True))})
                if path == "/api/costs":
                    return self._json(feed.costs(_str(q, "symbol", required=True), _str(q, "price")))
                if path.startswith("/api/drawings/"):
                    sym = feed.symbol_info(path.rsplit("/", 1)[1])["symbol"]
                    drawings, rev = ws.drawings(sym)
                    return self._json({"symbol": sym, "drawings": drawings, "rev": rev})
                if path == "/api/alerts":
                    with store.lock:
                        return self._json({"alerts": json.loads(json.dumps(store.alerts)), "engine": engine.status(),
                                           "seq": store.seq})
                if path == "/api/alerts/events":
                    return self._json({"events": store.events_since(_int(q, "since", 0)), "seq": store.seq})
                if path == "/api/alerts/log":
                    return self._json(store.read_log(before=_int(q, "before"), limit=_int(q, "limit", 100),
                                                      q=_str(q, "q", ""), symbol=_str(q, "symbol", ""),
                                                      alert=_str(q, "alert", ""), failed=_str(q, "failed") == "1"))
                if path == "/api/alerts/distance":
                    return self._json({"distance": engine.snapshot()})
                if path == "/api/alerts/meta":
                    return self._json(alerts.meta())
                if path == "/api/alerts/config":
                    return self._json({**store.config(), "picture_status": pictures.status()})
                if path == "/api/practice":
                    files = sorted((p.stem for p in (ws.path / "practice").glob("*.json") if NAME.match(p.stem)),
                                   reverse=True)
                    return self._json({"files": files, "folder": str(ws.path / "practice")})
                if path.startswith("/api/practice/"):
                    p = ws.file("practice", path.rsplit("/", 1)[1], ".json")
                    if not p.exists():
                        raise HttpError(404, "no such practice journal")
                    return self._json(ws.read_json(p, {}))
                if path == "/api/layout":
                    return self._json({"layout": ws.read_json(ws.path / "layout.json", None)})
                if path == "/api/setups":
                    return self._json(inbox.listing())
                if path == "/api/setup-review":
                    name = setup_name(_str(q, "name", ""))
                    try:
                        return self._json(inbox.review(name))
                    except setups_io.PublishError as exc:
                        raise HttpError(400, str(exc)) from None
                if path.startswith("/api/setups/"):
                    name = setup_name(path[len("/api/setups/"):])
                    p = inbox.resolve(name)
                    if not p.exists():
                        raise HttpError(404, f"no setups file {name!r} in {inbox.root}")
                    for attempt in range(4):             # a system's rename can make an open fail for an instant
                        try:
                            st, doc = p.stat(), json.loads(p.read_text(encoding="utf-8"))
                            break
                        except json.JSONDecodeError as exc:
                            raise HttpError(400, f"{p.name} is not JSON: {exc}") from None
                        except PermissionError:
                            if attempt == 3:
                                raise
                            time.sleep(0.05)
                    out = parse_setups(doc, clock=_str(q, "clock"), name=name)
                    try:
                        review = inbox.review(name)
                    except setups_io.PublishError as exc:
                        review = {"marks": {}, "notes": {}, "rev": 0, "error": str(exc)}
                    out.update(setups_io.split_name(name), mtime=st.st_mtime, size=st.st_size, review=review,
                               meta=doc.get("meta") if isinstance(doc, dict) and isinstance(doc.get("meta"), dict)
                               else {})
                    return self._json(out)
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001 - every error goes back as JSON
                return self._fail(exc)

        do_HEAD = do_GET

        def do_PUT(self):
            self._body_read = False
            try:
                if not (self._host_ok() and self._origin_ok()):
                    raise HttpError(403, "cross-origin writes are refused")
                url = urlsplit(self.path)
                path = url.path
                requests.add(path)
                timings.begin(path, url.query)
                body = self._body()
                if path == "/api/setup-review":
                    name = setup_name(_str(parse_qs(url.query), "name", ""))
                    try:
                        ok, doc = inbox.put_review(name, body)
                    except FileNotFoundError:
                        raise HttpError(404, f"no setups file {name!r}") from None
                    except setups_io.PublishError as exc:
                        raise HttpError(400, str(exc)) from None
                    if not ok:
                        return self._json({"error": "the review changed elsewhere since this page loaded it",
                                           "conflict": True, **doc}, 409)
                    return self._json(doc)
                if path.startswith("/api/drawings/"):
                    sym = feed.symbol_info(path.rsplit("/", 1)[1])["symbol"]
                    drawings = body.get("drawings") if isinstance(body, dict) else body
                    if not isinstance(drawings, list):
                        raise HttpError(400, "drawings must be a list")
                    base = body.get("base") if isinstance(body, dict) else None
                    ok, rev, theirs = ws.put_drawings(sym, drawings, None if base is None else str(base))
                    if not ok:
                        return self._json({"error": f"the {sym} drawings changed elsewhere since this page loaded "
                                                    "them", "conflict": True, "symbol": sym, "rev": rev,
                                           "drawings": theirs}, 409)
                    store.sync_drawings(sym, drawings)
                    return self._json({"ok": True, "symbol": sym, "count": len(drawings), "rev": rev})
                if path == "/api/watchlists":
                    if not isinstance(body, dict) or not isinstance(body.get("doc"), dict):
                        raise HttpError(400, "send {doc, base}")
                    base = body.get("base")
                    try:
                        ok, rev, doc = watch.put(body["doc"], None if base is None else str(base))
                    except watchlists.WatchlistError as exc:
                        raise HttpError(400, str(exc)) from None
                    if not ok:
                        return self._json({"error": "the watchlists changed elsewhere since this page loaded them",
                                           "conflict": True, "rev": rev, "doc": doc}, 409)
                    if liveset is not None:
                        liveset._wake.set()                     # the live set follows the list at once
                    return self._json({"ok": True, "rev": rev, "doc": doc})
                if path == "/api/alerts/config":
                    return self._json({**store.set_config(body), "picture_status": pictures.status()})
                if path.startswith("/api/alerts/"):
                    return self._json({"alert": store.update(path.rsplit("/", 1)[1], body or {},
                                                             symbol_info=feed.symbol_info, drawings_of=drawings_of,
                                                             lists=engine.lists)})
                if path.startswith("/api/practice/"):
                    if not isinstance(body, dict):
                        raise HttpError(400, "a practice journal is a JSON object")
                    p = ws.file("practice", path.rsplit("/", 1)[1], ".json")
                    ws.write_json(p, body)
                    return self._json({"ok": True, "path": str(p)})
                if path == "/api/layout":
                    if not isinstance(body, dict):
                        raise HttpError(400, "a layout is a JSON object")
                    ws.write_json(ws.path / "layout.json", body)
                    return self._json({"ok": True})
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001
                return self._fail(exc)

        def do_POST(self):
            self._body_read = False
            try:
                if not (self._host_ok() and self._origin_ok()):
                    raise HttpError(403, "cross-origin writes are refused")
                url = urlsplit(self.path)
                path = url.path
                requests.add(path)
                timings.begin(path, url.query)
                if path == "/api/pages":
                    return self._json(self._upload_page(parse_qs(url.query)))
                body = self._body()
                if path == "/api/setups/parse":
                    if not isinstance(body, dict):
                        raise HttpError(400, "send {clock, symbol, timeframe, rows}")
                    return self._json(parse_setups(body, name=str(body.get("name") or "pasted")))
                if path == "/api/export":
                    if not isinstance(body, dict):
                        raise HttpError(400, "send {symbol, timeframes, from, to, zones, trades}")
                    return self._json(export_page(feed, ws, body))
                if path == "/api/alerts":
                    a = store.create(body, symbol_info=feed.symbol_info, drawings_of=drawings_of, lists=engine.lists)
                    return self._json({"alert": a})
                if path == "/api/alerts/bulk":
                    if not isinstance(body, dict):
                        raise HttpError(400, "send {action, ids}")
                    return self._json(store.bulk(str(body.get("action") or ""), body.get("ids")))
                if path == "/api/alerts/resend":
                    if not isinstance(body, dict) or body.get("seq") in (None, ""):
                        raise HttpError(400, "send {seq, channels}")
                    return self._json(engine.resend(int(body["seq"]), body.get("channels")))
                if path.startswith("/api/alerts/") and path.endswith("/clone"):
                    return self._json({"alert": store.clone(path.split("/")[3])})
                if path == "/api/alerts/check":
                    return self._json({"fired": engine.check(), "engine": engine.status()})
                if path == "/api/alerts/test":
                    ch = (body or {}).get("channel")
                    if ch not in ("telegram", "email", "webhook"):
                        raise HttpError(400, "channel must be telegram, email or webhook")
                    # with "picture": true a chart picture too (round 6; Telegram and e-mail)
                    return self._json({"ok": True, "result": engine.send_test(ch, bool((body or {}).get("picture")))})
                if path == "/api/alerts/chats":
                    return self._json({"chats": alerts.telegram_chats(store.config(raw=True)["telegram"])})
                if path == "/api/terminal/open":
                    if feed.live is None:
                        raise HttpError(400, "only in live mode (python run.py serve --live)")
                    if "application/json" not in (self.headers.get("Content-Type") or ""):
                        raise HttpError(415, "send JSON")
                    busy = hooks["additions"].busy_text(hooks["additions"].summary(fresh=True))
                    if busy:                         # a priceData job needs the terminal closed (round 5 §4.1)
                        return self._json({"error": busy, "busy": True, "started": False}, 409)
                    return self._json(hooks["open_terminal"]())
                if path == "/api/pricedata/start":
                    adds = hooks["additions"]
                    try:
                        out = adds.start()
                    except adding.Unavailable as exc:
                        raise HttpError(501, str(exc)) from None
                    return self._json({**out, "busy": adds.busy_text(adds.summary(fresh=True))})
                if path in ("/api/pricedata/add", "/api/pricedata/cancel"):
                    if "application/json" not in (self.headers.get("Content-Type") or ""):
                        raise HttpError(415, "send JSON")
                    sym = str((body or {}).get("symbol") or "").strip() if isinstance(body, dict) else ""
                    if not sym:
                        raise HttpError(400, "send {symbol}")
                    adds = hooks["additions"]
                    try:
                        out = adds.request(sym, catalog.read()) if path.endswith("/add") else adds.cancel(sym)
                    except adding.Unavailable as exc:
                        raise HttpError(501, str(exc)) from None
                    return self._json({**out, "busy": adds.busy_text(adds.summary(fresh=True))})
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001
                return self._fail(exc)

        def do_DELETE(self):
            self._body_read = False
            try:
                self._drain()
                if not (self._host_ok() and self._origin_ok()):
                    raise HttpError(403, "cross-origin writes are refused")
                path = urlsplit(self.path).path
                requests.add(path)
                timings.begin(path)
                if path.startswith("/api/alerts/"):
                    store.delete(path.rsplit("/", 1)[1])
                    return self._json({"ok": True})
                if path.startswith("/api/pages/"):
                    return self._json({"deleted": pages.delete(ws.path / "pages", path.rsplit("/", 1)[1])})
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001
                return self._fail(exc)

    return Handler


class ChartLabServer(ThreadingHTTPServer):
    """The stdlib threading server, quiet about clients that go away: with keep-alive (HTTP/1.1) a closed tab or a
    dropped connection resets the socket while its thread waits for the next request, and the stdlib prints a
    traceback for each one. Anything else is still printed.

    ``request_queue_size``: the stdlib listens with a backlog of 5. On Windows a full backlog REFUSES the connection
    (Linux retries the SYN), and the page opens about ten requests at once (its scripts, layout, catalogue, bars):
    when the accept thread was a moment late, scripts failed with ERR_CONNECTION_REFUSED and the page never started
    (2 of 30 fresh loads, 2026-12-09; ``tests/test_round5_fixes.py::ListenBacklogTest``)."""
    daemon_threads = True
    request_queue_size = 128

    def server_close(self):
        """The push stream's hub first: every open stream ends (its handler thread returns), then the socket."""
        hub = getattr(self, "hub", None)
        if hub is not None:
            hub.stop()
        mon = getattr(self, "stall_monitor", None)
        if mon is not None:
            mon.stop()
        super().server_close()

    def handle_error(self, request, client_address):
        import sys
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_server(port: int = DEFAULT_PORT, *, root=None, workspace=None, feed=None,
                alert_engine: bool = True, alert_interval: float | None = None, live=None,
                keep_live_set: bool = True) -> ThreadingHTTPServer:
    """The server, bound to 127.0.0.1 (``port=0`` picks a free port: ``server.server_address[1]``).

    ``alert_engine=False`` keeps the alert thread off (tests drive ``srv.alert_engine.check()`` themselves).
    ``live``: a priceData ``LiveSync`` (already started) for live mode. ``keep_live_set=False`` keeps the live-set
    thread off (tests call ``srv.liveset.apply()``)."""
    ws = Workspace(Path(workspace) if workspace else DEFAULT_WORKSPACE)
    # converted frames are kept in the workspace (git-ignored), checked against their source files on every use
    feed = feed or feeds.PriceDataFeed(root, live=live, cache_dir=ws.path / "cache" / "frames")
    store = alerts.AlertStore(ws.path / "alerts")
    port_ref = [port]
    hooks = {"open_terminal": lambda: terminal.open_terminal(root),      # tests replace it (never a real start)
             "additions": adding.Additions(feed.root)}                    # tests: a scratch data root, no runner
    held = lambda: [s["symbol"] for s in feed.symbols()]                 # noqa: E731
    watch = watchlists.WatchlistStore(ws.path, held)

    def list_symbols(name):                   # a watchlist alert's symbols (None: no such list)
        doc = watch.get()[0]
        if not any(x.get("name") == name for x in doc.get("lists") or []):
            return None
        return watchlists.symbols_of(doc, name)
    engine = alerts.AlertEngine(feed, store, interval=alert_interval, lists=list_symbols)
    liveset = None
    if live is not None:                      # Q2: watchlist + open charts + active alerts (watchlists.py)
        def wanted():                         # an alert on a whole watchlist keeps all its symbols live
            return watchlists.symbols_of(watch.get()[0]) + engine.watched_symbols()
        liveset = watchlists.LiveSetKeeper(live, wanted, held)
    hub = stream.LiveHub(feed, store, engine, liveset)   # started by the first stream (live mode only)
    requests = RequestCount()
    slow = timing.SlowLog(ws.path / "logs" / "slow.jsonl")       # round 7: slow requests and process stalls
    timings = timing.Timings(slow)
    monitor = timing.StallMonitor(timings, slow)
    srv = ChartLabServer(("127.0.0.1", port), make_handler(feed, ws, port_ref, store, engine, hooks, watch, liveset,
                                                           hub, requests, timings, monitor))
    port_ref[0] = srv.server_address[1]
    engine.link_base = f"http://127.0.0.1:{port_ref[0]}/"     # each message links to the chart at its bar
    srv.daemon_threads = True
    srv.feed, srv.workspace, srv.alert_store, srv.alert_engine, srv.hooks = feed, ws, store, engine, hooks
    srv.watchlists, srv.liveset, srv.hub, srv.requests = watch, liveset, hub, requests
    srv.timings, srv.stall_monitor = timings, monitor
    if alert_engine:
        engine.start()
    if liveset is not None and keep_live_set:
        liveset.start()
    return srv


def serve(port: int = DEFAULT_PORT, *, root=None, workspace=None, open_browser: bool = False,
          live: bool = False, popup: bool = True) -> None:
    sync = None
    if live:                                  # priceData's one reader of the running FTMO terminal (never starts one)
        mod = pricedata.live_module(root)
        first = watchlists.initial_set(Path(workspace) if workspace else DEFAULT_WORKSPACE,
                                       list(pricedata.symbols(root)))       # Q2: only what the owner looks at
        sync = mod.LiveSync(root or pricedata.DEFAULT_ROOT, symbols=first).start()
    try:
        srv = make_server(port, root=root, workspace=workspace, live=sync)
    except Exception:
        if sync is not None:
            sync.stop()
        raise
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    active = sum(1 for a in srv.alert_store.alerts if a.get("status") == "active")
    how = ("checked every second, intrabar as price touches (live layer: priceData's LiveSync on the running FTMO "
           "terminal)" if sync is not None else "checked as priceData gets new bars; --live for real time")
    print(f"ChartLab Workstation {__version__}: {url}  (data: {srv.feed.name} at {srv.feed.root}; "
          f"workspace: {srv.workspace.path}; {active} active alert(s), {how}). Ctrl+C stops it.", flush=True)
    watch = None
    if sync is not None and popup:            # the popup when the FTMO terminal closes while ChartLab runs
        adds = srv.hooks["additions"]
        watch = terminal.TerminalWatch(sync, opener=lambda: terminal.open_terminal(root),
                                       busy=adds.busy_text if adds.available else None).start()
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if watch is not None:
            watch.stop()
        if srv.liveset is not None:
            srv.liveset.stop()
        srv.alert_engine.stop()
        srv.server_close()
        if sync is not None:
            sync.stop()


mimetypes.add_type("text/javascript", ".cjs")
