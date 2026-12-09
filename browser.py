"""A minimal headless browser driver (Edge or Chrome) over the Chrome DevTools Protocol (stdlib + `websockets`): the
page tests, and the chart pictures sent with alerts (``pictures.py``, round 6). Moved here from ``tests/cdp.py``
(2026-12-09), which re-exports it, because product code never imports from ``tests/``.

    with Browser() as b:
        b.goto("http://127.0.0.1:8765/")
        b.wait("window.WS && WS.debug().cells.length > 0")
        print(b.eval("WS.debug()"))
        b.screenshot(path)

Every page error (uncaught exception, console.error) is kept in ``b.errors``. A throw-away profile is used, so a normal
Edge running on the desktop does not block it (a shared profile makes headless Edge hang).
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

EDGE_PATHS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
CHROME_PATHS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe")]
ENV_BROWSER = "CHARTLAB_BROWSER"        # a browser's path, or "off" (no browser: alerts go as text only)
OFF_WORDS = ("off", "none", "no", "0", "false")


def edge_path() -> str | None:
    for p in EDGE_PATHS:
        if os.path.isfile(p):
            return p
    return shutil.which("msedge")


def find_browser() -> tuple[str | None, str]:
    """``(path, why)``: the headless browser to use, or ``(None, why not)``. Order: the ``CHARTLAB_BROWSER``
    override (a path, or "off"), Microsoft Edge, Google Chrome, then ``msedge`` / ``chrome`` / ``chromium`` on PATH.
    The ``websockets`` package must be importable too (the DevTools connection)."""
    env = (os.environ.get(ENV_BROWSER) or "").strip().strip('"')
    if env.lower() in OFF_WORDS:
        return None, f"turned off ({ENV_BROWSER}={env})"
    try:
        import websockets.sync.client  # noqa: F401
    except ImportError:
        return None, "the Python package 'websockets' is not installed (pip install websockets)"
    if env:
        return (env, "") if os.path.isfile(env) else (None, f"{ENV_BROWSER} names no file: {env}")
    for p in EDGE_PATHS + CHROME_PATHS:
        if p and os.path.isfile(p):
            return p, ""
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(name)
        if p:
            return p, ""
    return None, "no Microsoft Edge or Google Chrome found"


def browser_name(path: str | None) -> str:
    n = Path(path or "").name.lower()
    return "Microsoft Edge" if "msedge" in n else "Google Chrome" if "chrome" in n else "Chromium" if "chromium" in n \
        else (Path(path).name if path else "")


def _port_ready(path: Path) -> bool:
    """Edge's DevToolsActivePort file exists and is written (it is locked for a moment while Edge writes it)."""
    try:
        return path.exists() and bool(path.read_text().strip())
    except OSError:
        return False


class CDPError(RuntimeError):
    pass


class Browser:
    def __init__(self, width: int = 1500, height: int = 900, timeout: float = 30.0, exe: str | None = None):
        self.width, self.height, self.timeout, self.exe = width, height, timeout, exe
        self.errors: list[str] = []
        self.dialogs: list[dict] = []          # alert / confirm / beforeunload prompts: recorded and accepted
        self.console: list[str] = []
        self._id = 0

    # ------------------------------------------------------------------ lifecycle
    def __enter__(self):
        from websockets.sync.client import connect
        exe = self.exe or edge_path() or find_browser()[0]
        if not exe:
            raise CDPError("no browser found (" + find_browser()[1] + ")")
        self._prof = tempfile.mkdtemp(prefix="chartlab_cdp_")
        self._proc = subprocess.Popen(
            [exe, "--headless=new", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
             "--disable-sync", "--disable-background-networking", "--disable-component-update",
             "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
             "--disable-backgrounding-occluded-windows", f"--window-size={self.width},{self.height}",
             "--remote-debugging-port=0", f"--user-data-dir={self._prof}", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))      # no console window under pythonw
        port_file = Path(self._prof) / "DevToolsActivePort"
        t0 = time.time()
        while not _port_ready(port_file):
            if time.time() - t0 > self.timeout:
                self.close()
                raise CDPError("the browser did not open a DevTools port")
            time.sleep(0.05)
        port = int(port_file.read_text().split()[0])
        url = None
        while url is None and time.time() - t0 < self.timeout:
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5))
                url = next((t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page"), None)
            except OSError:
                pass
            if url is None:
                time.sleep(0.1)
        if url is None:
            self.close()
            raise CDPError("no page target")
        self._ws = connect(url, max_size=64 * 2**20, open_timeout=self.timeout)
        self.call("Runtime.enable")
        self.call("Page.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=self.width, height=self.height, deviceScaleFactor=1,
                  mobile=False)
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self._ws.close()
        except Exception:
            pass
        proc = getattr(self, "_proc", None)
        if proc is not None:
            proc.kill()
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
        if getattr(self, "_prof", None):
            for _ in range(20):                      # Edge children let go of the profile a moment after the kill
                try:
                    shutil.rmtree(self._prof)
                    break
                except OSError:
                    time.sleep(0.25)

    # ------------------------------------------------------------------ protocol
    def _event(self, msg: dict):
        m, p = msg.get("method"), msg.get("params", {})
        if m == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            ex = d.get("exception", {})
            frames = (d.get("stackTrace") or {}).get("callFrames") or []      # where it was thrown (minified names)
            at = " < ".join(f"{f.get('functionName') or '?'}({Path(f.get('url', '')).name}:{f.get('lineNumber')}:"
                            f"{f.get('columnNumber')})" for f in frames[:14])
            self.errors.append(f"exception: {ex.get('description') or d.get('text')}" + (f" @ {at}" if at else ""))
        elif m == "Runtime.consoleAPICalled":
            text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
            self.console.append(f"{p.get('type')}: {text}")
            if p.get("type") in ("error", "assert"):
                self.errors.append(f"console.{p.get('type')}: {text}")
        elif m == "Page.javascriptDialogOpening":       # accepted at once (a person clicking OK / Leave)
            self.dialogs.append({"type": p.get("type"), "message": p.get("message")})
            self._id += 1
            self._ws.send(json.dumps({"id": self._id, "method": "Page.handleJavaScriptDialog",
                                      "params": {"accept": True}}))
        elif m == "Log.entryAdded":
            e = p.get("entry", {})
            if e.get("level") == "error":
                self.errors.append(f"log: {e.get('text')} {e.get('url', '')}")

    def call(self, method: str, timeout: float | None = None, **params):
        self._id += 1
        mid = self._id
        self._ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        end = time.time() + (timeout or self.timeout)
        while True:
            left = end - time.time()
            if left <= 0:
                raise CDPError(f"{method}: timed out")
            msg = json.loads(self._ws.recv(timeout=left))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise CDPError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            self._event(msg)

    def pump(self, seconds: float):
        """Read events for a while (collects errors)."""
        end = time.time() + seconds
        while time.time() < end:
            try:
                self._event(json.loads(self._ws.recv(timeout=max(0.01, end - time.time()))))
            except TimeoutError:
                break

    # ------------------------------------------------------------------ helpers
    def goto(self, url: str):
        self.call("Log.enable")
        self.call("Page.enable")                        # dialogs (a page that asks before it is left)
        self.call("Page.navigate", url=url)

    def eval(self, expr: str, timeout: float | None = None):
        """Evaluate JS in the page (promises awaited) and return its JSON value."""
        r = self.call("Runtime.evaluate", timeout=timeout, expression=expr, awaitPromise=True, returnByValue=True,
                      userGesture=True)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise CDPError(f"eval {expr[:80]!r}: {d.get('exception', {}).get('description') or d.get('text')}")
        return r.get("result", {}).get("value")

    def wait(self, expr: str, timeout: float | None = None, every: float = 0.1):
        end = time.time() + (timeout or self.timeout)
        last = None
        while time.time() < end:
            try:
                v = self.eval(f"(function(){{try{{return !!({expr})}}catch(e){{return false}}}})()")
                if v:
                    return True
            except CDPError as e:
                last = e
            self.pump(every)
        raise CDPError(f"wait timed out: {expr} {last or ''}")

    def screenshot(self, path) -> Path:
        data = self.call("Page.captureScreenshot", format="png")["data"]
        p = Path(path)
        p.write_bytes(base64.b64decode(data))
        return p

    def mouse(self, kind: str, x: float, y: float, button: str = "none", **kw):
        self.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button=button, **kw)

    def key(self, key: str, code: str | None = None, modifiers: int = 0, text: str | None = None):
        base = {"key": key, "code": code or key, "modifiers": modifiers}
        if text is not None:
            base["text"] = text
        self.call("Input.dispatchKeyEvent", type="keyDown", **base)
        self.call("Input.dispatchKeyEvent", type="keyUp", **{k: v for k, v in base.items() if k != "text"})
