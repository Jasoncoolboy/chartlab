# ChartLab Project Summary

**Short one-liner**: offline TradingView-style HTML charts and setup pages for any trading system, plus a local
TradingView-like desk (the Workstation) with live FTMO bars and alerts. Bars and costs come from priceData.

**Version**: 0.14.1 (2026-12-09). Source of truth: `README.md`, `docs/AI_INTEGRATION.md`, `NEXT-SESSION.md`,
`CHANGELOG.md`.

**Purpose**: draw any system's candles, zones, trades, equity and indicators so a person can check them by eye, and
give the owner one desk to watch, draw on, alert on and review setups. A page is a picture, never evidence: ChartLab
draws what it is handed and checks no look-ahead.

**Data rules**:
- FTMO bars and costs come from `C:\personalCode\tradingProjects\priceData` only: clean years from 2022-01-01, BID,
  FTMO server time inside priceData, true UTC inside ChartLab, Malaysian time (MYT) on screen.
- Pre-2022 bars only with `pre_clean=True`, as labelled context, never a tested number.
- Dukascopy (UTC) is the only other source, for cross-checks.
- Live bars (Workstation `--live`) are display and alerts only, never a tested or quoted number.
- Every time handed in needs a clock: `ftmo`, `utc` or `myt`.

## Two ways to use it

**1. Static pages (one offline HTML file)**
```python
import sys; sys.path.insert(0, r"C:\personalCode\tradingProjects")      # the folder that CONTAINS chartlab
from chartlab import pricedata, chart
spec = pricedata.build_spec("EURUSD", ["M15", "H1", "H4"], max_bars=3000, clock="ftmo",
                            zones=[...], trades=[...], indicators="EMA50,RSI14", tz="MYT")
chart.render(spec, r"C:\path\to\page.html", inline_lib=True)
```
Setup rows from another engine: `python run.py rows --rows setups.json --symbol EURUSD --timeframe M15 --clock ftmo
--extra-tfs H1 H4 D1 --out <absolute folder>` (a bad row is refused by name).

**2. The Workstation (`python run.py serve`)**
- The owner starts it from the desktop shortcut **ChartLab** (`scripts\ChartLab.ps1`): it checks the FTMO terminal, runs
  `serve --live` in a minimized window and opens Edge on port 8765.
- Charts on lightweight-charts 5.3.0 + the drawing plugin; layouts, favourite tools and timeframes, any custom timeframe
  (M90, MN3, Y1 ...), date ranges, Focus mode, data window, replay, practice trades.
- Watchlist from FTMO's own symbol list; a symbol priceData lacks can be ADDED through priceData's own job
  (`adding.py` only asks; priceData's `scripts/add_symbol.py` does the work).
- Live mode: priceData's live layer reads the RUNNING FTMO terminal (never starts one); charts follow the forming bar;
  alerts fire intrabar as price touches (price, indicator, move, time, period levels, drawings, multi-condition) to
  the app, Telegram, e-mail or a webhook.
- Setups tab: systems publish with `setups_io.publish(...)` into `workspace/setups/<system>/<MYT day>_<study>.json`
  (guideline `docs/SETUPS_GUIDE.md`); the owner's marks and notes stay in `<file>.review.json`.
- The owner's drawings, layouts, alerts (and their Telegram / SMTP secrets) live in `workspace/` (git-ignored).

## Repository structure (main files)
- `chart.py` + `assets/` — the stdlib spec -> HTML generator and the static viewer (lightweight-charts 4.2.0)
- `pricedata.py`, `sources.py` — priceData loader (clean years, costs) and the FTMO server time <-> UTC clock
- `server.py`, `feeds.py`, `timeframes.py` — the Workstation server, bar feeds, any-timeframe builder
- `alerts.py`, `indicators.py` — the alert engine and its indicator maths (equal to the page's `core.js`)
- `watchlists.py`, `adding.py`, `terminal.py` — watchlist and live set, symbol additions, the FTMO terminal popup
- `setups.py`, `setups_io.py` — per-setup pages, the setups inbox
- `assets/workstation/` — the desk page (`app.js`, `core.js`, `desk.js`, `watch.js`, `alerts.js`, `setups.js`)
- `run.py` — the CLI (`serve`, `rows`, `publish-setups`, ...)
- `docs/` — `CHART_SPEC.md`, `AI_INTEGRATION.md`, `SETUPS_GUIDE.md`, `WORKSTATION_PLAN.md`, `ROUND5_PLAN.md`, `history/`
- `tests/` — about 420 tests, the page tests in headless Edge (`tests/cdp.py`); `python -m pytest -q tests` (~9 min)
- `engine.py`, `strategies.py`, the `backtest` command — a legacy demo: never quote it

## Known gotchas
- Never round prices below the instrument's digits; scale any padding by the pip size, not raw price units.
- Tests and real checks use a scratch `--workspace` and port 8799, never the owner's 8765 or workspace.
- One live writer per priceData root: stop a test server before the owner starts ChartLab.
- lightweight-charts 5.3.0 + conflation: an indicator series must not live through a change of the price series' bars
  (stale conflated rows threw "Value is null"; `Cell.dropInds`, v0.14.1).
- The stdlib server's listen backlog of 5 refused page requests on Windows (raised to 128, v0.14.1).
- Never hand an MSYS `/c/...` path to Python or a native program.

## Timeline
- 2026-09-27: v0.4.0, FTMO bars and costs from priceData.
- 2026-12-03 / 04: v0.5.0 - v0.8.0, the Workstation, live mode, the launcher, safe saves.
- 2026-12-07 / 09: round 5, v0.8.1 - v0.14.0 (fixes, speed, desk, watchlist, add a symbol, alerts, setups guideline).
- 2026-12-09: v0.14.1 (the two page faults behind the flaky desk test); live use tested; priceData adopted US100's
  costs and fixed the terminal hang on exit (priceData PR #6).
- 2026-12-09 evening: round 6 planned (`docs/ROUND6_PLAN.md`, waiting for the owner's go): a chart picture with
  each alert, a push stream instead of polling, static pages in closable tabs.

## Links to other projects
- priceData — the one source of FTMO bars, costs and the live layer.
- engulfingCore and other systems — build pages and publish setups through ChartLab.

---

*Updated 2026-12-09 (first written 2026-10-27 from a memory snapshot).*
