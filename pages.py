"""Static pages opened in the Workstation's tabs (round 6 Phase 3, v0.17.0; ``docs/ROUND6_PLAN.md`` section 5).

A page the owner opens (a ChartLab page, a setup page from engulfingCore, a spec ``.json``) is kept in
``<workspace>/pages/<id>.html`` and served at ``/pages/<id>.html`` with a ``sandbox`` Content-Security-Policy; the
Workstation shows it in an ``<iframe sandbox="allow-scripts ...">`` without same-origin, so the page can never write
the owner's layout, drawings or alerts (its requests carry ``Origin: null`` and are refused) nor read the desk's
storage. A spec ``.json`` is checked (``chart.validate``) and rendered with the library inlined. ``id`` = a slug of the
name + the first 8 hex digits of the content's SHA-256: the same file opened twice is one page. A page is a picture,
not evidence.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

from . import chart

PAGE_MAX = 64 * 1024 * 1024           # the largest page accepted (a 30 MB setup page must open)
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
CSP = "sandbox allow-scripts allow-downloads allow-popups"   # even opened on its own, a page gets no same-origin
LIB_FILES = {"lightweight-charts.standalone.production.js"}  # what a page rendered without inline_lib asks for


class PageError(ValueError):
    """A page refused (answered 400 with this text)."""


def slug(name: str) -> str:
    stem = re.sub(r"\.(html?|json)$", "", str(name or "").strip(), flags=re.I)
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:60]
    return s or "page"


def _kind(raw: bytes, kind: str | None, name: str) -> str:
    k = (kind or "").lower()
    if k in ("html", "spec"):
        return k
    if str(name).lower().endswith(".json") or raw.lstrip()[:1] == b"{":
        return "spec"
    return "html"


def _write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(prefix=".page_", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save(folder: Path, name: str, raw: bytes, kind: str | None = None) -> dict:
    """Keep a page (HTML) or render a spec (JSON); returns ``{id, name, kind, size, t, url}``."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not raw:
        raise PageError("the page is empty")
    if len(raw) > PAGE_MAX:
        raise PageError(f"the page is over {PAGE_MAX // 1024 // 1024} MB")
    k = _kind(raw, kind, name)
    pid = f"{slug(name)}_{hashlib.sha256(raw).hexdigest()[:8]}"
    out = folder / f"{pid}.html"
    if k == "html":
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise PageError("the page is not UTF-8 text") from None
        head = text[:4096].lower()
        if "<html" not in head and "<!doctype" not in head:
            raise PageError("this is not an HTML page (no <html> or <!DOCTYPE> at its start)")
        if not out.exists():
            _write(out, raw)
    else:
        try:
            spec = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PageError(f"the spec is not JSON: {exc}") from None
        if not isinstance(spec, dict):
            raise PageError("the spec is not a JSON object")
        errors = chart.validate(spec)
        if errors:
            raise PageError("the spec is refused: " + "; ".join(str(e) for e in errors[:5]) +
                            (f" (+{len(errors) - 5} more)" if len(errors) > 5 else ""))
        if not out.exists():
            fd, tmp = tempfile.mkstemp(prefix=".page_", suffix=".html", dir=folder)
            os.close(fd)
            try:
                chart.render(spec, tmp, title=spec.get("title") or slug(name), inline_lib=True)
                os.replace(tmp, out)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
    return entry(out, name=name, kind=k)


def entry(p: Path, name: str | None = None, kind: str = "html") -> dict:
    """A page as listed: its id, and the name shown (the file's name; for a listed file, the id without its hash)."""
    st = p.stat()
    return {"id": p.stem, "name": name or re.sub(r"_[0-9a-f]{8}$", "", p.stem), "kind": kind, "size": st.st_size,
            "t": int(st.st_mtime), "url": f"/pages/{p.name}"}


def listing(folder: Path, exports: Path | None = None) -> dict:
    """The saved pages and the exports, newest first."""
    def files(d):
        if d is None or not Path(d).is_dir():
            return []
        out = [p for p in Path(d).glob("*.html") if ID.match(p.stem)]
        return sorted(out, key=lambda p: p.stat().st_mtime, reverse=True)
    return {"pages": [entry(p) for p in files(folder)],
            "exports": [{**entry(p), "url": f"/exports/{p.name}", "kind": "export"} for p in files(exports)],
            "folder": str(folder)}


def path_of(folder: Path, pid: str) -> Path:
    if not ID.match(pid or ""):
        raise PageError(f"bad page id {pid!r}")
    p = (Path(folder) / f"{pid}.html").resolve()
    if p.parent != Path(folder).resolve():
        raise PageError("bad page id")
    return p


def delete(folder: Path, pid: str) -> bool:
    p = path_of(folder, pid)
    try:
        p.unlink()
        return True
    except FileNotFoundError:
        return False


def touch(p: Path) -> None:
    """Opening a page again moves it to the top of the list."""
    now = time.time()
    try:
        os.utime(p, (now, now))
    except OSError:
        pass
