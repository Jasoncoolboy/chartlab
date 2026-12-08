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
* While priceData needs the terminal CLOSED (round 5 Phase 5: an addition waits or runs, or the refresh holds
  priceData's maintenance lock; ``adding.Additions.busy_text``), a close brings a note instead - "keep the FTMO
  terminal closed until it finishes", no offer to open it - and the question comes once priceData is done, if the
  terminal is still closed then.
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
AFTER_JOB_TEXT = ("priceData has finished: the FTMO terminal may be opened again.\n\n"
                  "ChartLab's live charts and alerts carry on by themselves once it has logged in (the minutes missed "
                  "meanwhile are caught up and checked).\n\nOpen the FTMO terminal now?")
BUSY_TITLE = "ChartLab - keep the FTMO terminal closed"
MB_OK, MB_ICONINFORMATION = 0x0, 0x40
MB_YESNO, MB_ICONWARNING, MB_SETFOREGROUND, MB_TOPMOST = 0x4, 0x30, 0x10000, 0x40000
IDOK, IDYES, IDNO, WM_COMMAND = 1, 6, 7, 0x0111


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


def info_box(text: str, title: str = BUSY_TITLE) -> None:
    """An OK box on top of every window (blocks the calling thread): a note, nothing to decide."""
    _user32().MessageBoxW(None, text, title, MB_OK | MB_ICONINFORMATION | MB_SETFOREGROUND | MB_TOPMOST)


def dismiss_info(title: str = BUSY_TITLE) -> bool:
    u = _user32()
    h = u.FindWindowW("#32770", title)
    if not h:
        return False
    u.PostMessageW(h, WM_COMMAND, IDOK, 0)
    return True


class TerminalWatch:
    """The popup when the FTMO terminal closes while ChartLab runs (module docstring). Reads the live layer's
    ``status["terminal_open"]``. ``busy``: why priceData needs the terminal closed (None: it does not).
    ``ask`` / ``dismiss`` / ``tell`` / ``untell`` / ``opener``: tests (never a real box in a test)."""

    def __init__(self, sync, *, ask: Callable[[], bool] = None, dismiss: Callable[[], bool] = None,
                 opener: Callable[[], dict] = None, interval: float = 1.0,
                 busy: Callable[[], Optional[str]] = None, tell: Callable[[str], None] = None,
                 untell: Callable[[], bool] = None):
        self.sync, self.interval = sync, float(interval)
        self.ask_text = TEXT                # what the default box asks (AFTER_JOB_TEXT once priceData is done)
        self.ask = ask or (lambda: message_box(self.ask_text))
        self.dismiss = dismiss or dismiss_box
        self.opener = opener or open_terminal
        self.busy = busy                    # why priceData needs the terminal closed now (module docstring), or None
        self.tell = tell or info_box
        self.untell = untell or dismiss_info  # closes the note once priceData is done (it is no longer true)
        self.seen_open = False              # the terminal has been open since ChartLab started (or since the last ask)
        self.held = False                   # it closed while priceData was busy: ask once priceData is done
        self.asking = self.telling = False
        self.asked = self.told = 0
        self.answers: list = []
        self.notes: list = []
        self.opened = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._asker: Optional[threading.Thread] = None
        self._teller: Optional[threading.Thread] = None

    def _busy(self) -> Optional[str]:
        if self.busy is None:
            return None
        try:
            return self.busy()
        except Exception:                      # noqa: BLE001 - priceData unreadable: behave as before
            return None

    def poll(self) -> None:
        """One look (the thread calls it every ``interval``)."""
        state = (self.sync.status or {}).get("terminal_open")
        if state is True:
            if self.asking:
                self.dismiss()                 # back another way: the box goes
            self.seen_open, self.held = True, False
            return
        if state is not False:
            return
        busy = self._busy()
        if busy:                               # priceData needs it closed: a note, never "open it?"
            if self.asking:
                self.dismiss()                 # a question from before the job: withdrawn
            if self.seen_open and not self.telling:
                self.seen_open, self.held = False, True       # one note per close; the question after the job
                self.telling = True
                self.told += 1
                self.notes.append(busy)
                self._teller = threading.Thread(target=self._tell, args=(busy,), name="chartlab-terminal-tell",
                                                daemon=True)
                self._teller.start()
            return
        if self.telling:                       # priceData is done: the note goes, the question comes next look
            self.untell()
            return
        if self.asking:
            return
        if self.held:                          # priceData is done and the terminal is still closed
            self.held = False
            self._start_ask(AFTER_JOB_TEXT)
        elif self.seen_open:
            self.seen_open = False             # one box per close
            self._start_ask(TEXT)

    def _start_ask(self, text: str) -> None:
        self.ask_text = text
        self.asking = True
        self.asked += 1
        self._asker = threading.Thread(target=self._ask, name="chartlab-terminal-ask", daemon=True)
        self._asker.start()

    def _tell(self, text: str) -> None:
        try:
            self.tell(text)
        except Exception:                      # noqa: BLE001 - a box that fails must not stop ChartLab
            pass
        finally:
            self.telling = False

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
        for showing, close in ((self.asking, self.dismiss), (self.telling, self.untell)):
            if showing:
                try:
                    close()
                except Exception:              # noqa: BLE001
                    pass
