"""The FTMO terminal from ChartLab's side, in live mode (owner, 2026-12-04).

Owner: "warning me if ftmo not open and to open it before run ... if ftmo closes mid way while running the chartlab,
can you support to pop up for me to open up and run accordingly without any interruption?"

* ``is_open()`` - is the owner's FTMO terminal running (priceData's fast process check, no subprocess).
* ``open_terminal()`` - start it, ONLY on the owner's request: the launcher's dialog (``scripts/ChartLab.ps1``), the
  popup's Yes, the page's "Open FTMO terminal" button. priceData's live layer itself never starts a terminal. It is
  started through Explorer, so it belongs to the owner's desktop session and outlives ChartLab (closing ChartLab never
  closes the terminal).
* ``TerminalWatch`` - while ChartLab runs in live mode, a terminal that closes brings up a popup on top of every
  window: "the FTMO terminal has closed - open it again?". ChartLab itself keeps running: priceData's live layer
  looks for the terminal every 2 s and carries on by itself once it is back; the minutes missed meanwhile are caught
  up and checked (priceData ``live.py``: settle + repair). The popup closes by itself when the terminal comes back
  another way (the page's button, the owner's own start). One popup per close.
"""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional

from . import pricedata

TITLE = "ChartLab - FTMO terminal closed"
TEXT = ("The FTMO terminal has closed.\n\n"
        "ChartLab keeps running. Live charts and alerts are paused and carry on by themselves when the terminal is "
        "open again (the minutes missed meanwhile are caught up and checked).\n\n"
        "Open the FTMO terminal now?")
MB_YESNO, MB_ICONWARNING, MB_SETFOREGROUND, MB_TOPMOST = 0x4, 0x30, 0x10000, 0x40000
IDYES, IDNO, WM_COMMAND = 6, 7, 0x0111


def terminal_exe(root=None) -> str:
    """The FTMO terminal priceData's live layer reads (``price_data.live.TERMINAL``)."""
    return pricedata.live_module(root).TERMINAL


def is_open(root=None) -> bool:
    mod = pricedata.live_module(root)
    return bool(mod.terminal_pids(mod.TERMINAL))


def open_terminal(root=None, *, start: Callable[[str], None] = None, running: Callable[[], bool] = None) -> dict:
    """Start the FTMO terminal on the owner's request; nothing when it already runs. ``start`` / ``running``: tests."""
    exe = terminal_exe(root)
    running = running or (lambda: is_open(root))
    if running():
        return {"started": False, "why": "the FTMO terminal is already open", "exe": exe}
    if start is None and not Path(exe).is_file():
        return {"started": False, "why": f"the FTMO terminal was not found: {exe}", "exe": exe}
    (start or _start_detached)(exe)
    return {"started": True, "why": "starting the FTMO terminal; live charts and alerts carry on once it has logged in",
            "exe": exe}


def _start_detached(exe: str) -> None:
    """Through Explorer: the terminal joins the owner's desktop session, outside ChartLab's process tree."""
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", exe], close_fds=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:                                                               # pragma: no cover - Windows tool
        subprocess.Popen([exe], start_new_session=True)


# --------------------------------------------------------------------------------------------------------- popup
def _user32():
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    u.MessageBoxW.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT)
    u.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
    u.FindWindowW.restype = wintypes.HWND
    u.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    return u


def message_box(text: str = TEXT, title: str = TITLE) -> bool:
    """A Yes / No box on top of every window (blocks the calling thread); True = Yes."""
    return _user32().MessageBoxW(None, text, title, MB_YESNO | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST) == IDYES


def dismiss_box(title: str = TITLE) -> bool:
    """Close the open box with that title, as if No was clicked; False when none is open."""
    u = _user32()
    h = u.FindWindowW("#32770", title)                 # the dialog class of a message box
    if not h:
        return False
    u.PostMessageW(h, WM_COMMAND, IDNO, 0)
    return True


class TerminalWatch:
    """The popup when the FTMO terminal closes while ChartLab runs (module docstring). Reads the live layer's
    ``status["terminal_open"]``. ``ask`` / ``dismiss`` / ``opener``: tests (never a real box in a test)."""

    def __init__(self, sync, *, ask: Callable[[], bool] = None, dismiss: Callable[[], bool] = None,
                 opener: Callable[[], dict] = None, interval: float = 1.0):
        self.sync, self.interval = sync, float(interval)
        self.ask = ask or message_box
        self.dismiss = dismiss or dismiss_box
        self.opener = opener or open_terminal
        self.seen_open = False              # the terminal has been open since ChartLab started (or since the last ask)
        self.asking = False
        self.asked = 0
        self.answers: list = []
        self.opened = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._asker: Optional[threading.Thread] = None

    def poll(self) -> None:
        """One look (the thread calls it every ``interval``)."""
        state = (self.sync.status or {}).get("terminal_open")
        if state is True:
            if self.asking:
                self.dismiss()                 # back another way: the box goes
            self.seen_open = True
        elif state is False and self.seen_open and not self.asking:
            self.seen_open = False             # one box per close
            self.asking = True
            self.asked += 1
            self._asker = threading.Thread(target=self._ask, name="chartlab-terminal-ask", daemon=True)
            self._asker.start()

    def _ask(self) -> None:
        try:
            yes = bool(self.ask())
            self.answers.append(yes)
            if yes and (self.sync.status or {}).get("terminal_open") is not True:
                self.opener()
                self.opened += 1
        except Exception:                      # noqa: BLE001 - a box that fails must not stop ChartLab
            pass
        finally:
            self.asking = False

    def start(self) -> "TerminalWatch":
        self._thread = threading.Thread(target=self._run, name="chartlab-terminal-watch", daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.poll()
            except Exception:                  # noqa: BLE001
                pass

    def stop(self) -> None:
        self._stop.set()
        if self.asking:
            try:
                self.dismiss()
            except Exception:                  # noqa: BLE001
                pass
