# AGENTS.md - for Codex or any other agent

ChartLab: offline TradingView-style HTML charts and setup pages, and the local Workstation (`python run.py serve
[--live]`), all on priceData's FTMO bars. Start with `CLAUDE.md` (the rules) and `NEXT-SESSION.md` (current state,
next steps, owner questions), then `README.md`. Workstation design and status: `docs/WORKSTATION_PLAN.md`.

Rules:
* FTMO bars and costs come from priceData (`C:\personalCode\tradingProjects\priceData`) only. Clean years from 2022;
  pre-clean bars are context only; live bars (`--live`) are display and alerts only. Never a tested or quoted number
  off either.
* A page is a picture, not evidence. The legacy `engine.py` / `backtest` is a demo, never quoted.
* Never commit or print `workspace/` (the owner's drawings, layouts, alerts incl. the Telegram token / SMTP password,
  practice journals). Tests never send a real message; a real live check uses a scratch `--workspace`.
* Never edit the owner's `PROJECT_SUMMARY.md` or `temp.txt`. Never edit a module a running server imports.
* The static viewers stay on lightweight-charts 4.2.0 (engulfingCore calls v4 APIs); the workstation uses 5.3.0.
* The working tree is CRLF (index LF): patch files with a Python bytes script that keeps CRLF, never a shell heredoc
  with backslashes. Never hand an MSYS `/c/...` path to Python.
* Alert pictures (v0.15.0, `pictures.py`): the headless driver is `browser.py` (`tests/cdp.py` re-exports it); a
  picture never draws a bar after the fire (`tests/test_round6_pictures.py` cuts the data at the fire, with a
  planted leak). Picture tests send to a local fake endpoint only.
* The push stream (v0.16.0, `stream.py`, `assets/workstation/stream.js`) and polling must show the same bars
  (`tests/test_round6_stream.py`, with a planted dropped bar); polling stays as the fallback. It needs priceData's
  `LiveSync.wait_pass` to wake at once (an older priceData: every 200 ms).
* Page tabs (v0.17.0, `pages.py`, `assets/workstation/pages.js`): a page runs in an iframe sandbox WITHOUT
  same-origin and must never write the desk (`tests/test_round6_pages.py`, a planted page + a same-origin control).

Resume:
```bash
python -m unittest discover -s tests          # 513 pass (v0.21.0), about 15 minutes
python run.py serve --open                    # the workstation; --live with the FTMO terminal open
```
The owner starts it from the desktop shortcut **ChartLab** (`scripts\ChartLab.ps1`). A test of the launcher uses
`-Port 8799 -Workspace <scratch>`, never the owner's port and workspace.

Commits: feature branch -> PR -> merge into `main` (github.com/Jasoncoolboy/chartlab). A completed session ends with a
commit and a push. Each release's merge commit gets an annotated tag `vX.Y.Z` ("ChartLab X.Y.Z (date)"), pushed.
