"""Price alerts for the ChartLab Workstation: kept in the workspace, checked by the server on new priceData bars, and
sent to the page (a desktop notification), Telegram, e-mail or a webhook.

Data: priceData only (owner rule, 2026-09-26). An alert fires when new M1 bars land in priceData: the engine re-checks
every few seconds and the feed re-reads a frame when its file changes. With priceData refreshed by hand
(``update_data.py``) that is when the refresh runs; a live feed later plugs in behind the same feed methods and makes
alerts real-time. Every message names the BAR time that fired it and the time it was detected.

Rules (one implementation, tests/test_alerts.py):

* An alert reads only bars that OPEN at or after ``since`` (default: the moment it was created), never older ones.
* Price conditions on M1 BID bars, intrabar (a bar's high / low), against the previous bar's close:

  ========== ==========================================================================
  cross      the price moves through the level: crosses up or crosses down
  cross_up   previous close < level and high >= level
  cross_down previous close > level and low <= level
  above      high >= level (true already when made: fires on the first bar)
  below      low <= level
  enter      previous close outside [low, high] and the bar reaches into it
  exit       previous close inside [low, high] and the bar leaves it (high > high or low < low)
  close_above / close_below
             a COMPLETE ``tf`` bar closes above / below the level after the one before it did not
  ========== ==========================================================================

* Geometry: ``level`` (a price), ``line`` (two points; extended both ways, its value read at each bar's open time) or
  ``zone`` (low, high: ``enter`` / ``exit`` only). An alert made from a drawing follows the drawing when it is moved
  (``AlertStore.sync_drawings``); a removed drawing leaves the alert on its last geometry, flagged.
* ``repeat``: ``once`` (then ``triggered``) or ``every`` (again after ``cooldown_min`` minutes of bar time).
* ``expires``: a wall-clock UTC time; after it the alert is ``expired`` and no longer checked.

Secrets (the Telegram token, the SMTP password) live in ``workspace/alerts/config.json`` (the workspace is
git-ignored) or in the environment (``CHARTLAB_TELEGRAM_TOKEN``, ``CHARTLAB_TELEGRAM_CHAT_ID``,
``CHARTLAB_SMTP_PASSWORD``); the page only ever sees whether one is set.
"""
from __future__ import annotations

import json
import os
import queue
import secrets
import smtplib
import ssl
import threading
import time
import traceback
import urllib.error
import urllib.request
from email.message import EmailMessage
from pathlib import Path

import numpy as np

from .feeds import SECONDS

CONDITIONS = {
    "cross": "crossing", "cross_up": "crossing up", "cross_down": "crossing down", "above": "at or above",
    "below": "at or below", "enter": "entering", "exit": "exiting", "close_above": "closing above",
    "close_below": "closing below",
}
FOR_GEOM = {
    "level": ("cross", "cross_up", "cross_down", "above", "below", "close_above", "close_below"),
    "line": ("cross", "cross_up", "cross_down", "close_above", "close_below"),
    "zone": ("enter", "exit"),
}
CLOSE_TFS = ("M1", "M2", "M3", "M4", "M5", "M6", "M10", "M12", "M15", "M20", "M30", "H1", "H2", "H3", "H4", "H6",
             "H8", "H12", "D1")
CHANNELS = ("app", "telegram", "email", "webhook")
LEVEL_KINDS = ("horizontal-line", "horizontal-ray", "price-label", "price-note")
LINE_KINDS = ("trend-line", "ray", "extended-line", "info-line", "trend-angle")
ZONE_KINDS = ("rectangle",)
TZ_OFF = {"UTC": 0, "MYT": 8 * 3600}
MAX_EVENTS = 500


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


# ---------------------------------------------------------------------------------------------------- geometry
def geom_from_drawing(d: dict) -> dict:
    """A saved drawing (the plugin's JSON, times in UTC) -> an alert geometry; refuses kinds an alert cannot follow."""
    kind, pts = d.get("kind"), d.get("points") or []
    try:
        if kind in LEVEL_KINDS and pts:
            return {"kind": "level", "price": float(pts[0]["price"])}
        if kind in LINE_KINDS and len(pts) >= 2:
            g = {"kind": "line", "t1": int(pts[0]["time"]), "p1": float(pts[0]["price"]),
                 "t2": int(pts[1]["time"]), "p2": float(pts[1]["price"])}
            return g if g["t1"] != g["t2"] else {"kind": "level", "price": g["p2"]}
        if kind in ZONE_KINDS and len(pts) >= 2:
            a, b = float(pts[0]["price"]), float(pts[1]["price"])
            return {"kind": "zone", "low": min(a, b), "high": max(a, b)}
    except (KeyError, TypeError, ValueError):
        pass
    raise AlertError(f"an alert can follow a horizontal line / ray, a trend line / ray or a rectangle, not {kind!r}")


def check_geom(g) -> dict:
    if not isinstance(g, dict) or g.get("kind") not in FOR_GEOM:
        raise AlertError("geometry must be {kind: level | line | zone, ...}")
    try:
        if g["kind"] == "level":
            out = {"kind": "level", "price": float(g["price"])}
            ok = out["price"] > 0
        elif g["kind"] == "line":
            out = {"kind": "line", "t1": int(g["t1"]), "p1": float(g["p1"]), "t2": int(g["t2"]), "p2": float(g["p2"])}
            ok = out["t1"] != out["t2"] and out["p1"] > 0 and out["p2"] > 0
        else:
            lo, hi = float(g["low"]), float(g["high"])
            out = {"kind": "zone", "low": min(lo, hi), "high": max(lo, hi)}
            ok = out["low"] > 0 and out["high"] > out["low"]
    except (KeyError, TypeError, ValueError):
        raise AlertError(f"bad {g.get('kind')} geometry: {g}") from None
    if not ok or not all(np.isfinite(v) for v in out.values() if isinstance(v, float)):
        raise AlertError(f"bad {g['kind']} geometry: {g}")
    return out


def level_at(g: dict, t):
    """The geometry's level at UTC time(s) t (a level, or the line's value there)."""
    t = np.asarray(t, dtype=np.float64)
    if g["kind"] == "level":
        return np.full(t.shape, g["price"])
    return g["p1"] + (g["p2"] - g["p1"]) * (t - g["t1"]) / (g["t2"] - g["t1"])


def hits(cond: str, g: dict, t, h, l, c, prev_t, prev_c) -> np.ndarray:
    """Indices of the bars (arrays t, h, l, c; the bar before them closed at prev_c, opened at prev_t) that meet the
    condition. Price conditions read each bar's high / low; close conditions are handed the timeframe's bars."""
    t, h, l, c = (np.asarray(a, dtype=np.float64) for a in (t, h, l, c))
    if not len(t):
        return np.zeros(0, dtype=np.int64)
    pc = np.concatenate([[prev_c], c[:-1]]) if prev_c is not None else np.concatenate([[np.nan], c[:-1]])
    if g["kind"] == "zone":
        lo, hi = g["low"], g["high"]
        inside_prev = (pc >= lo) & (pc <= hi)
        outside_prev = (pc < lo) | (pc > hi)
        if cond == "enter":
            m = outside_prev & (h >= lo) & (l <= hi)
        elif cond == "exit":
            m = inside_prev & ((h > hi) | (l < lo))
        else:
            raise AlertError(f"a zone takes enter / exit, not {cond}")
        return np.flatnonzero(m)
    lv = level_at(g, t)
    pt = np.concatenate([[prev_t if prev_t is not None else t[0]], t[:-1]])
    lp = level_at(g, pt)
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


def describe(a: dict, digits: int = 5) -> str:
    g, cond, sym = a["geom"], a["cond"], a["symbol"]
    word = CONDITIONS.get(cond, cond)
    tf = f" {a.get('tf')}" if cond.startswith("close_") else ""
    if g["kind"] == "level":
        what = f"{g['price']:.{digits}f}"
    elif g["kind"] == "zone":
        what = f"{g['low']:.{digits}f} - {g['high']:.{digits}f}"
    else:
        what = "trend line"
    src = f" ({a['label']})" if a.get("label") else ""
    return f"{sym}{tf} {word} {what}{src}"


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


def send_telegram(cfg: dict, text: str) -> str:
    token, chat = cfg.get("token"), str(cfg.get("chat_id") or "").strip()
    if not token or not chat:
        raise SendError("Telegram needs a bot token and a chat id (Alerts > Channels)")
    base = (cfg.get("api_base") or "https://api.telegram.org").rstrip("/")
    try:
        raw = _post(f"{base}/bot{token}/sendMessage",
                    json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode("utf-8"),
                    {"Content-Type": "application/json"})
        body = json.loads(raw.decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("description", "")
        except Exception:                                        # noqa: BLE001
            pass
        raise SendError(_redact(f"Telegram HTTP {exc.code} {detail}".strip(), token)) from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SendError(_redact(f"Telegram: {exc}", token)) from None
    if not body.get("ok"):
        raise SendError(_redact(f"Telegram: {body.get('description') or body}", token))
    return "sent"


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


def send_email(cfg: dict, subject: str, text: str) -> str:
    host, to = cfg.get("host"), cfg.get("to")
    if not host or not to:
        raise SendError("e-mail needs an SMTP host and a recipient (Alerts > Channels)")
    port, sec = int(cfg.get("port") or 587), (cfg.get("security") or "starttls").lower()
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, cfg.get("from") or cfg.get("user") or "chartlab@localhost", to
    msg.set_content(text)
    try:
        if sec == "ssl":
            s = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(host, port, timeout=20)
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
    return "sent"


def send_webhook(cfg: dict, text: str, payload: dict) -> str:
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
    else:
        body = json.dumps({"text": text, "content": text, "alert": payload}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    try:
        _post(url, body, headers)
    except urllib.error.HTTPError as exc:
        raise SendError(f"webhook HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise SendError(f"webhook: {exc}") from None
    return "sent"


# ---------------------------------------------------------------------------------------------------- store
DEFAULT_CONFIG = {
    "tz": "MYT", "interval_s": 15,
    "telegram": {"enabled": False, "token": "", "chat_id": "", "api_base": ""},
    "email": {"enabled": False, "host": "", "port": 587, "security": "starttls", "user": "", "password": "",
              "from": "", "to": ""},
    "webhook": {"enabled": False, "url": "", "format": "json"},
}
SECRETS = (("telegram", "token"), ("email", "password"))
ENV = {("telegram", "token"): "CHARTLAB_TELEGRAM_TOKEN", ("telegram", "chat_id"): "CHARTLAB_TELEGRAM_CHAT_ID",
       ("email", "password"): "CHARTLAB_SMTP_PASSWORD"}


class AlertStore:
    """Alerts, their fired events and the channel settings, in ``<workspace>/alerts/``."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.alerts: list = self._read("alerts.json", [])
        self.events: list = []
        self.seq = 0
        log = self.folder / "events.jsonl"
        if log.exists():
            for line in log.read_text(encoding="utf-8").splitlines()[-MAX_EVENTS:]:
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self.events.append(ev)
                self.seq = max(self.seq, int(ev.get("seq", 0)))

    # ----------------------------------------------------------- files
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
    def config(self, *, raw: bool = False) -> dict:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        saved = self._read("config.json", {})
        for k, v in saved.items():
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
            saved = self._read("config.json", {})
            if body.get("tz") in TZ_OFF:
                saved["tz"] = body["tz"]
            if body.get("interval_s") not in (None, ""):
                try:
                    saved["interval_s"] = max(5, min(3600, int(body["interval_s"])))
                except (TypeError, ValueError):
                    raise AlertError("interval_s must be a number of seconds") from None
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
                    elif isinstance(v, str):
                        v = v.strip()
                    cur[key] = v
            self._write("config.json", saved)
        return self.config()

    # ----------------------------------------------------------- alerts
    def get(self, aid: str) -> dict:
        for a in self.alerts:
            if a["id"] == aid:
                return a
        raise AlertError(f"no alert {aid!r}")

    def create(self, body: dict, *, symbol_info, drawings_of=None) -> dict:
        if not isinstance(body, dict):
            raise AlertError("send the alert as a JSON object")
        info = symbol_info(body.get("symbol"))
        sym = info["symbol"]
        cond = body.get("cond") or "cross"
        if cond not in CONDITIONS:
            raise AlertError(f"condition must be one of {', '.join(CONDITIONS)}")
        drawing, label = None, str(body.get("label") or "")[:80]
        if body.get("drawing_id"):
            if drawings_of is None:
                raise AlertError("drawings are not available")
            d = next((x for x in drawings_of(sym) if x.get("id") == body["drawing_id"]), None)
            if d is None:
                raise AlertError(f"no saved drawing {body['drawing_id']!r} on {sym} (save it first)")
            geom = geom_from_drawing(d)
            drawing = {"id": d["id"], "kind": d.get("kind")}
            label = label or str(d.get("name") or d.get("text") or d.get("kind"))[:80]
        else:
            geom = check_geom(body.get("geom"))
        if cond not in FOR_GEOM[geom["kind"]]:
            raise AlertError(f"a {geom['kind']} alert takes {', '.join(FOR_GEOM[geom['kind']])}, not {cond}")
        tf = str(body.get("tf") or "M1").upper()
        if cond.startswith("close_") and tf not in CLOSE_TFS:
            raise AlertError(f"a close alert needs a timeframe of {', '.join(CLOSE_TFS)}")
        if tf not in info["timeframes"]:
            raise AlertError(f"{sym} has no timeframe {tf}")
        repeat = body.get("repeat") or "once"
        if repeat not in ("once", "every"):
            raise AlertError("repeat must be once or every")
        channels = [c for c in (body.get("channels") or ["app"]) if c in CHANNELS] or ["app"]
        now = _now()
        since = int(body["since"]) if body.get("since") not in (None, "") else int(now // 60 * 60)
        expires = int(body["expires"]) if body.get("expires") not in (None, "") else None
        if expires is not None and expires <= now:
            raise AlertError("the expiry is in the past")
        a = {"id": secrets.token_hex(5), "symbol": sym, "cond": cond, "geom": geom, "tf": tf if cond.startswith("close_")
             else "M1", "repeat": repeat, "cooldown_min": max(1, int(body.get("cooldown_min") or 60)),
             "message": str(body.get("message") or "")[:500], "channels": channels, "since": since,
             "expires": expires, "status": "active", "drawing": drawing, "drawing_missing": False, "label": label,
             "created": int(now), "fired": 0, "last_fired": None, "last_t": None, "next_ok": None,
             "digits": info.get("digits") or 5}
        a["name"] = describe(a, a["digits"])
        with self.lock:
            self.alerts.append(a)
            self.save()
        return a

    def update(self, aid: str, body: dict) -> dict:
        with self.lock:
            a = self.get(aid)
            if "status" in body:
                if body["status"] not in ("active", "paused"):
                    raise AlertError("status can be set to active or paused")
                if body["status"] == "active" and a["status"] != "active":
                    a["since"] = max(a.get("since") or 0, int(_now() // 60 * 60))   # resumed: from now on
                    a["last_t"], a["next_ok"] = None, None
                a["status"] = body["status"]
            if "geom" in body:
                g = check_geom(body["geom"])
                if a["cond"] not in FOR_GEOM[g["kind"]]:
                    raise AlertError(f"a {g['kind']} alert takes {', '.join(FOR_GEOM[g['kind']])}")
                a["geom"], a["drawing"] = g, None
            for k in ("message", "channels", "repeat", "cooldown_min", "expires", "label"):
                if k in body:
                    a[k] = body[k]
            a["channels"] = [c for c in a["channels"] if c in CHANNELS] or ["app"]
            a["name"] = describe(a, a.get("digits") or 5)
            self.save()
            return a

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
                    g = geom_from_drawing(d)
                except AlertError:
                    continue
                if g != a["geom"] and g["kind"] == a["geom"]["kind"]:
                    a["geom"], a["drawing_missing"] = g, False
                    a["name"] = describe(a, a.get("digits") or 5)
                    changed += 1
            if changed:
                self.save()
        return changed

    # ----------------------------------------------------------- events
    def add_event(self, ev: dict) -> dict:
        with self.lock:
            self.seq += 1
            ev["seq"] = self.seq
            self.events.append(ev)
            del self.events[:-MAX_EVENTS]
        return ev

    def log_event(self, ev: dict) -> None:
        with self.lock:
            with (self.folder / "events.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev) + "\n")

    def events_since(self, seq: int) -> list:
        with self.lock:
            return [e for e in self.events if e["seq"] > seq]


# ---------------------------------------------------------------------------------------------------- engine
class AlertEngine:
    """Checks the active alerts against new bars from the feed and sends what fires (in a sender thread)."""

    def __init__(self, feed, store: AlertStore, interval: float | None = None):
        self.feed, self.store = feed, store
        self.interval = interval
        self.last_check, self.last_error, self.data_last = None, None, {}
        self._stop = threading.Event()
        self._outbox: queue.Queue = queue.Queue()
        self._threads = []

    def start(self) -> None:
        for target in (self._loop, self._sender):
            th = threading.Thread(target=target, daemon=True, name=f"chartlab-alerts-{target.__name__}")
            th.start()
            self._threads.append(th)

    def stop(self) -> None:
        self._stop.set()
        self._outbox.put(None)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:                                    # noqa: BLE001 - keep the engine alive
                self.last_error = traceback.format_exc(limit=3)
            wait = self.interval or self.store.config(raw=True).get("interval_s") or 15
            self._stop.wait(max(2.0, float(wait)))

    def status(self) -> dict:
        return {"running": any(t.is_alive() for t in self._threads), "last_check": self.last_check,
                "interval_s": self.interval or self.store.config(raw=True).get("interval_s"),
                "last_error": self.last_error, "data_last": self.data_last, "feed": getattr(self.feed, "name", "")}

    # ----------------------------------------------------------- checking
    def check(self, now: float | None = None) -> list:
        """One pass over every active alert; returns the events fired (also queued for sending)."""
        now = _now() if now is None else now
        fired = []
        with self.store.lock:
            dirty = False
            for a in self.store.alerts:
                if a["status"] != "active":
                    continue
                if a.get("expires") and now >= a["expires"]:
                    a["status"], dirty = "expired", True
                    continue
                try:
                    evs = self._check_one(a)
                except Exception as exc:                         # noqa: BLE001 - one bad alert does not stop the rest
                    a["error"] = f"{type(exc).__name__}: {exc}"
                    dirty = True
                    continue
                if evs or a.get("_moved"):
                    dirty = True
                a.pop("_moved", None)
                fired += evs
            if dirty:
                self.store.save()
        self.last_check = int(now)
        for ev in fired:
            self._outbox.put(ev)
        return fired

    def _check_one(self, a: dict) -> list:
        sym = a["symbol"]
        tf = a["tf"] if a["cond"].startswith("close_") else "M1"
        fr = self.feed.frame(sym, tf)
        m1 = fr if tf == "M1" else self.feed.frame(sym, "M1")
        if len(m1.t):
            self.data_last[sym] = int(m1.t[-1])
        start = a["since"] if a.get("last_t") is None else a["last_t"] + 1
        lo = int(np.searchsorted(fr.t, start, side="left"))
        hi = len(fr.t)
        if tf != "M1":                       # only COMPLETE bars: the M1 data must reach past the bar's end
            data_end = int(m1.t[-1]) + 60 if len(m1.t) else 0
            hi = int(np.searchsorted(fr.t, data_end - SECONDS.get(tf, 60), side="right"))
        if hi <= lo:
            return []
        prev_t = int(fr.t[lo - 1]) if lo > 0 else None
        prev_c = float(fr.c[lo - 1]) if lo > 0 else None
        idx = hits(a["cond"], a["geom"], fr.t[lo:hi], fr.h[lo:hi], fr.l[lo:hi], fr.c[lo:hi], prev_t, prev_c)
        events = []
        for k in idx:
            i = lo + int(k)
            bt = int(fr.t[i])
            if a.get("next_ok") and bt < a["next_ok"]:
                continue
            events.append(self._fire(a, bt, float(fr.c[i]), float(fr.h[i]), float(fr.l[i])))
            if a["repeat"] == "once":
                a["status"] = "triggered"
                break
            a["next_ok"] = bt + 60 * int(a.get("cooldown_min") or 60)
        a["last_t"] = int(fr.t[hi - 1]) if a["status"] == "active" else a.get("last_t")
        a["_moved"] = True
        return events

    def _fire(self, a: dict, bar_t: int, close: float, high: float, low: float) -> dict:
        cfg = self.store.config(raw=True)
        tz, d = cfg.get("tz") or "MYT", a.get("digits") or 5
        a["fired"] = int(a.get("fired") or 0) + 1
        a["last_fired"] = bar_t
        bar_tf = a["tf"] if a["cond"].startswith("close_") else "M1"
        text = (f"ChartLab alert: {a['name']}\n"
                f"{bar_tf} bar {fmt_time(bar_t, tz)}: close {close:.{d}f} (high {high:.{d}f}, low {low:.{d}f})\n"
                + (f"{a['message']}\n" if a.get("message") else "")
                + f"Detected {fmt_time(_now(), tz)} - priceData (FTMO BID)")
        ev = {"alert": a["id"], "symbol": a["symbol"], "name": a["name"], "bar_t": bar_t, "price": close,
              "text": text, "channels": list(a["channels"]), "detected": int(_now()), "sent": {}}
        return self.store.add_event(ev)

    # ----------------------------------------------------------- sending
    def _sender(self) -> None:
        while not self._stop.is_set():
            ev = self._outbox.get()
            if ev is None:
                return
            self.deliver(ev)

    def deliver(self, ev: dict) -> dict:
        cfg = self.store.config(raw=True)
        subject = f"ChartLab alert: {ev.get('name', '')}"
        def mark(ch, result):                                   # copy on write: the page may be reading `sent`
            sent = dict(ev.get("sent") or {})
            sent[ch] = result
            ev["sent"] = sent

        for ch in ev.get("channels") or []:
            if ch == "app":
                mark("app", "shown in the page")
                continue
            conf = cfg.get(ch) or {}
            if not conf.get("enabled"):
                mark(ch, "skipped: channel off")
                continue
            for attempt in (1, 2):
                try:
                    mark(ch, send(ch, conf, subject, ev["text"], {k: ev[k] for k in ("alert", "symbol", "name",
                                                                                       "bar_t", "price")}))
                    break
                except SendError as exc:
                    mark(ch, f"error: {exc}")
                    if attempt == 1:
                        self._stop.wait(5)
        self.store.log_event(ev)
        return ev


def send(channel: str, conf: dict, subject: str, text: str, payload: dict | None = None) -> str:
    if channel == "telegram":
        return send_telegram(conf, text)
    if channel == "email":
        return send_email(conf, subject, text)
    if channel == "webhook":
        return send_webhook(conf, text, payload or {})
    raise SendError(f"unknown channel {channel!r}")
