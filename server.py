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
    GET  /api/drawings/{SYMBOL}     PUT same         the drawings saved for a symbol (JSON, times in UTC)
    GET  /api/layout                PUT same         the saved workstation layout
    GET  /api/setups                                 setup files in workspace/setups
    GET  /api/setups/{name}                          one file, rows normalised to UTC (setups.setups_from_rows)
    POST /api/setups/parse                           {clock, symbol, timeframe, rows} -> the same, for pasted rows
    POST /api/export                                 {symbol, timeframes, from, to, zones, trades, title} -> static page
    GET  /exports/{name}.html                        an exported page
"""
from __future__ import annotations

import json
import mimetypes
import re
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pandas as pd

from . import __version__, chart, feeds, pricedata, setups, sources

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
        for sub in ("drawings", "setups", "exports"):
            (self.path / sub).mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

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


def make_handler(feed: feeds.PriceDataFeed, ws: Workspace, port_ref: list):
    class Handler(BaseHTTPRequestHandler):
        server_version = f"ChartLab/{__version__}"

        def log_message(self, fmt, *args):          # quiet: errors are logged in _fail
            pass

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

        def _fail(self, exc: Exception):
            if isinstance(exc, HttpError):
                return self._json({"error": str(exc)}, exc.status)
            if isinstance(exc, (feeds.FeedError, sources.ClockError, FileNotFoundError, ValueError)):
                return self._json({"error": str(exc)}, 400)
            traceback.print_exc()
            return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise HttpError(413, f"body over {MAX_BODY // 1024 // 1024} MB")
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

        # ------------------------------------------------------------ routes
        def do_GET(self):
            try:
                if not self._host_ok():
                    raise HttpError(403, "this server answers 127.0.0.1 / localhost only")
                url = urlsplit(self.path)
                path, q = url.path, parse_qs(url.query)
                if path == "/favicon.ico":                # exported static pages ask for it
                    return self._send(204, b"", "image/x-icon", cache=True)
                if path in ("/", "/index.html"):
                    return self._static("index.html")
                if path.startswith("/ws/"):
                    return self._static(path[4:])
                if path.startswith("/exports/") and path.endswith(".html"):
                    p = ws.file("exports", path[len("/exports/"):-5], ".html")
                    if not p.exists():
                        raise HttpError(404, "no such export")
                    return self._send(200, p.read_bytes(), STATIC_TYPES[".html"])
                if path == "/api/info":
                    return self._json({"version": __version__, "feed": feed.name, "root": str(feed.root),
                                       "workspace": str(ws.path), "groups": feeds.GROUPS})
                if path == "/api/symbols":
                    return self._json({"symbols": feed.symbols()})
                if path == "/api/bars":
                    return self._json(feed.bars(_str(q, "symbol", required=True), _str(q, "tf", required=True),
                                                before=_int(q, "before"), after=_int(q, "after"),
                                                limit=_int(q, "limit", 3000),
                                                pre_clean=_flag(q, "pre_clean")))
                if path == "/api/range":
                    return self._json(feed.range(_str(q, "symbol", required=True), _str(q, "tf", required=True),
                                                 _int(q, "from", required=True), _int(q, "to", required=True),
                                                 pre_clean=_flag(q, "pre_clean")))
                if path == "/api/bins":
                    tfs = [t for t in (_str(q, "tfs", "") or "").split(",") if t]
                    return self._json(feed.bins(_str(q, "symbol", required=True), tfs,
                                                _int(q, "from", required=True), _int(q, "to", required=True),
                                                pre_clean=_flag(q, "pre_clean")))
                if path == "/api/notes":
                    return self._json({"notes": feed.notes(_str(q, "symbol", required=True),
                                                           _str(q, "tf", required=True),
                                                           pre_clean=_flag(q, "pre_clean"),
                                                           check=_flag(q, "check", True))})
                if path == "/api/costs":
                    return self._json(feed.costs(_str(q, "symbol", required=True), _str(q, "price")))
                if path.startswith("/api/drawings/"):
                    sym = feed.symbol_info(path.rsplit("/", 1)[1])["symbol"]
                    return self._json({"symbol": sym, "drawings": ws.read_json(ws.file("drawings", sym, ".json"), [])})
                if path == "/api/layout":
                    return self._json({"layout": ws.read_json(ws.path / "layout.json", None)})
                if path == "/api/setups":
                    files = sorted(p.stem for p in (ws.path / "setups").glob("*.json") if NAME.match(p.stem))
                    return self._json({"files": files, "folder": str(ws.path / "setups")})
                if path.startswith("/api/setups/"):
                    name = path.rsplit("/", 1)[1]
                    p = ws.file("setups", name, ".json")
                    if not p.exists():
                        raise HttpError(404, f"no setups file {name!r} in {ws.path / 'setups'}")
                    try:
                        doc = json.loads(p.read_text(encoding="utf-8"))
                    except json.JSONDecodeError as exc:
                        raise HttpError(400, f"{p.name} is not JSON: {exc}") from None
                    return self._json(parse_setups(doc, clock=_str(q, "clock"), name=name))
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001 - every error goes back as JSON
                return self._fail(exc)

        do_HEAD = do_GET

        def do_PUT(self):
            try:
                if not (self._host_ok() and self._origin_ok()):
                    raise HttpError(403, "cross-origin writes are refused")
                path = urlsplit(self.path).path
                body = self._body()
                if path.startswith("/api/drawings/"):
                    sym = feed.symbol_info(path.rsplit("/", 1)[1])["symbol"]
                    drawings = body.get("drawings") if isinstance(body, dict) else body
                    if not isinstance(drawings, list):
                        raise HttpError(400, "drawings must be a list")
                    ws.write_json(ws.file("drawings", sym, ".json"), drawings)
                    return self._json({"ok": True, "symbol": sym, "count": len(drawings)})
                if path == "/api/layout":
                    if not isinstance(body, dict):
                        raise HttpError(400, "a layout is a JSON object")
                    ws.write_json(ws.path / "layout.json", body)
                    return self._json({"ok": True})
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001
                return self._fail(exc)

        def do_POST(self):
            try:
                if not (self._host_ok() and self._origin_ok()):
                    raise HttpError(403, "cross-origin writes are refused")
                path = urlsplit(self.path).path
                body = self._body()
                if path == "/api/setups/parse":
                    if not isinstance(body, dict):
                        raise HttpError(400, "send {clock, symbol, timeframe, rows}")
                    return self._json(parse_setups(body, name=str(body.get("name") or "pasted")))
                if path == "/api/export":
                    if not isinstance(body, dict):
                        raise HttpError(400, "send {symbol, timeframes, from, to, zones, trades}")
                    return self._json(export_page(feed, ws, body))
                raise HttpError(404, "not found")
            except Exception as exc:                     # noqa: BLE001
                return self._fail(exc)

    return Handler


def make_server(port: int = DEFAULT_PORT, *, root=None, workspace=None, feed=None) -> ThreadingHTTPServer:
    """The server, bound to 127.0.0.1 (``port=0`` picks a free port: ``server.server_address[1]``)."""
    feed = feed or feeds.PriceDataFeed(root)
    ws = Workspace(Path(workspace) if workspace else DEFAULT_WORKSPACE)
    port_ref = [port]
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(feed, ws, port_ref))
    port_ref[0] = srv.server_address[1]
    srv.daemon_threads = True
    srv.feed, srv.workspace = feed, ws
    return srv


def serve(port: int = DEFAULT_PORT, *, root=None, workspace=None, open_browser: bool = False) -> None:
    srv = make_server(port, root=root, workspace=workspace)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"ChartLab Workstation {__version__}: {url}  (data: {srv.feed.name} at {srv.feed.root}; "
          f"workspace: {srv.workspace.path}). Ctrl+C stops it.", flush=True)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


mimetypes.add_type("text/javascript", ".cjs")
