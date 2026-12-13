# ChartLab

Offline TradingView-style HTML charts and setup pages for any system, from FTMO (priceData) or Dukascopy bars;
true UTC inside, Malaysian time on screen. Source of truth: `README.md`, `docs/AI_INTEGRATION.md`,
`NEXT-SESSION.md`. A page is a picture, not evidence.

## Workstation (v0.7.0, 2026-12-04)

`python run.py serve` = the local TradingView-style desk (server.py, feeds.py, assets/workstation/); README
"Workstation", docs/WORKSTATION_PLAN.md (library benchmark, status). The static viewers stay on lightweight-charts 4.2.0
(engulfingCore calls v4 APIs through `ChartLab.api()`); the workstation alone uses 5.3.0 + lightweight-charts-drawing.
Owner's drawings / layouts / setups / exports / alerts (incl. the Telegram token / SMTP password) / practice journals
live in `workspace/` (git-ignored; never commit or print the secrets). From Python, the folder that CONTAINS chartlab is
`C:\personalCode\tradingProjects`. v0.6.0 added `alerts.py` (engine + Telegram / e-mail / webhook), sessions and
previous-period levels, the replay slider, practice trades, look / view settings, drawing revisions (409 + banner).
LIVE (v0.7.0): `python run.py serve --live` runs priceData's live layer (`price_data/live.py`, the one reader of the
RUNNING FTMO terminal; never starts one; one writer per priceData root): charts follow the forming bar, alerts fire
intrabar as price touches (armed at creation: never on a pre-creation touch), feed down / back messages. Live bars
are display and alerts only, never a tested or quoted number. Without `--live`, alerts fire when priceData gets the
bar. Tests never send a real message; a real run uses a scratch `--workspace` so the owner's channels stay silent.
Never hand an MSYS `/c/...` path to Python or a native program (it made a stray `C:\c\`, 2026-12-02).
v0.8.0 (2026-12-04, round 4):
- the desktop shortcut **ChartLab** runs `scripts\ChartLab.ps1`: it checks the terminal, runs `serve --live` in a
  minimized window and opens Edge;
- the FTMO terminal closing mid-run brings a popup (`terminal.py`) and a page banner with an "Open FTMO terminal"
  button; the live layer resumes by itself, and late or revised bars reload charts and are checked by alerts (LATE);
- saves are kept in the browser until the server confirms them (badge, retry, leave warning, restore);
- a favourite tools bar and Alt tool keys.
Never run the launcher or `serve --live` on the owner's port 8765 or workspace in a test.
Round 5 (2026-12-07 / 09, `docs/ROUND5_PLAN.md` §10): v0.8.1 to v0.14.0, one PR per phase; each merge commit
gets an annotated tag `vX.Y.Z` ("ChartLab X.Y.Z (date)"), pushed (owner, 2026-12-08). v0.12.0 "Add to priceData":
ChartLab only ASKS (`adding.py`); priceData's own job (`scripts/add_symbol.py`, its registry `price_data/symbols.json`,
one maintenance lock) does the work and PREPARES the costs, never adopts them; until a person adopts them ChartLab says
"no FTMO cost model yet" (`pricedata.CostsPending`). Never run a REAL addition without the owner present (the FTMO
terminal closed); tests use a scratch priceData root and a fake runner.
v0.13.0 alerts: the page's alert UI is `assets/workstation/alerts.js`; the engine (`alerts.py`, indicator maths in
`indicators.py` = `core.js`, compared through node) judges every alert on priceData M1 with one clock per pass
(`check(now)`). A new condition is proven against an independent brute-force walk and a cut test with a planted
leak (`tests/test_round5_alerts.py`). Tests deliver only to a local fake endpoint.
v0.14.0 setups: a system publishes with `setups_io.publish(...)` (or `run.py publish-setups`) into
`workspace/setups/<system>/<Malaysian date>_<study>.json`, checked like the page and written atomically; the page
module is `assets/workstation/setups.js`; the owner's marks and notes live in `<file>.review.json` (revision,
409). The guideline for every system: `docs/SETUPS_GUIDE.md`.
Round 6 (2026-12-09, `docs/ROUND6_PLAN.md`): v0.15.0 alert pictures, v0.16.0 push stream, v0.17.0 page tabs.
v0.15.0: `pictures.py` draws the chart at the moment an alert fired (bars cut at the fire: never a later bar; the
recipe stored in the event as `pic`) through `browser.py` (headless Edge / Chrome, found by itself; `CHARTLAB_BROWSER`
= a path or `off`); Telegram / e-mail only, made in the sender (never in the check), a failed picture never stops the
text. Proven by a cut-at-the-fire comparison with a planted leak (`tests/test_round6_pictures.py`). `tests/cdp.py`
only re-exports `browser.py`.
v0.16.0: the push stream. `stream.py` (one hub thread woken by priceData's `LiveSync.wait_pass`, else every 200 ms;
Server-Sent Events `GET /api/stream`, one per live window, bounded queues) and `assets/workstation/stream.js` (a
message over a gap is never applied: the chart asks `/api/live`; polling is the fallback). Proven equal to polling
and the feed with a planted dropped bar (`tests/test_round6_stream.py`).
v0.17.0: page tabs. `pages.py` keeps a page (or renders a spec) in `workspace/pages/`, served at `/pages/<id>.html`
with a sandbox CSP; `assets/workstation/pages.js` shows it in `<iframe sandbox>` WITHOUT same-origin (never add
`allow-same-origin`: the page could then write the desk's layout / drawings / alerts). While a page is in front the
desk's keys are off, a top-bar control shows Charts first, live charts skip painting and catch up on return. Proven by
byte-identical desk files and a planted page with a same-origin control (`tests/test_round6_pages.py`).

Round 7 (2026-12-10, `docs/ROUND7_PLAN.md`): owner's bugs and enhancements, "plan and proceed". v0.18.0: Candles /
Line icons + a ▾ type menu; price scale and time zone moved into Settings (Linear and MYT the defaults); the side
panel resizes; data notes asked 1 s after a chart settles (kept on disk); per-frame build locks; `timing.py` (request
timings, a stall monitor that catches a thread holding Python's lock, `workspace/logs/slow.jsonl`). v0.19.0: the
drawing style bar (`drawstyle.js`), the measure tool (`measure.js`), the add-to-priceData progress card.

Round 8 (2026-12-10 evening, `docs/ROUND8_PLAN.md`): v0.20.0. A placed drawing carries `tf` / `at`
(`Cell.stampNew`, in the same change; never on an import); the style bar has line opacity (rgba) and outline on / off
(width 0: the plugin draws no stroke and still picks the shape by its edge). priceData PR #11: its live layer attaches
only to a terminal 20 s old (MetaTrader5's `initialize` holds the GIL while a terminal starts: ChartLab's stall monitor
caught 5.7 s and 2.4 s) and keeps `integrity` honest after a reopen. Each page test draws on its own symbol: drawings
are per symbol across windows.

The H4 broker-day switch (2026-12-13, v0.21.0; owner: "clocks i dont mind using only myt, just the h4 needs to have
switch to display the other variants"):
* `H4@UTC` (Dukascopy, Binance, Exness), `H4@EU` (XM) and `H4@CME` beside FTMO's own `H4`. The clock rides in the
  timeframe name.
* The bins come from priceData's `price_data/clocks.py` (`pricedata.clocks_module()`), never a copy.
* `pricedata.label_utc` places a bar that opens in the hour FTMO's server clock repeats (the US autumn Sunday) on its
  grid; `bar_end` of a variant works on UTC.
* On H4 the top bar shows a day selector (`#h4Day`, desk.js). The display clock does not change.
* Tests: `tests/test_h4_clocks.py`.

## ⛔⛔ FTMO bars and costs come from priceData ONLY (owner rule, 2026-09-26)

✅ **SWITCHED 2026-09-27** (priceData `todo.md` project #9; released as **v0.4.0**, pushed with tags). Tests 166 → 184
after the switch, 187 with the same day's viewer fixes (overlays painted in the chart's own frame so they stay on their
price/time; a timeframe switch keeps the time window). Owner decisions that day: the price axis fits the candles only
(zoom out for an overlay outside them), and the Dukascopy path stays as it is. What was done:
* bars: `data/clean` only (2022+); a `start` before it warns. `pre_clean=True` / `--pre-clean` adds only the years whose
  PRICES priceData verified (`pricedata.pre_clean_from`: FX 2020-21, GBPUSD from 2019; none for metals/BTC), for context,
  labelled on the page. Checked: those years match M1 on M5..MN (48 frames); priceData's M1 day/hour-aggregate detectors
  find 0 there (256 / 3,826 on the raw 2019 / 2021 dumps = the positive control).
* priceData's own verdict (manifest `htf_verified`) is read and shown with ChartLab's M1 check as page data notes.
* costs: `CostConfig` reads `COST_MODELS` (`config.ftmo_costs`, `pricedata.cost_model`); no cost number is copied here.
  `backtest --source ftmo` runs the legacy demo on priceData bars + costs (never quote it).
* No pre-2022 number is recorded in this project.

⏭ ~~NEXT SESSION PRIORITY (owner, 2026-09-27): execute the switch below before any other work here.~~ Done (above). The order
across projects and the routine: `C:\personalCode\tradingProjects\priceData\todo.md` "NEXT SESSION — DO THIS FIRST" (this project is #9).

Every FTMO price and every FTMO cost used here comes from **`C:\personalCode\tradingProjects\priceData`** and nowhere else:

* **Bars:** `PriceData(r"C:\personalCode\tradingProjects\priceData").load(sym, tf)` (or `data/clean/{SYM}/{SYM}_{TF}.parquet`):
  FTMO server time (EET/EEST on the US DST calendar), **BID**, 9 symbols × M1..MN, every bar verified against M1.
  It holds **only the verified-clean years, from `clean_from` = 2022-01-01**. The repaired 2019-21 bars are in
  `data/pre_clean/` and come back only with `load(..., include_pre_clean=True)`: charts and indicator warm-up, never a
  tested or quoted number. To true UTC: `chartlab.sources.ftmo_server_to_utc`.
* **Costs:** `price_data.COST_MODELS`, `commission_pips(sym, price)`, `all_in_pips(sym, price, market_fills)`,
  `PriceData.spread_pip(sym, year)`; every number and its evidence is in `priceData/docs/COSTS.md`. Charge the spread
  once per round trip, commission on both deals (metals and BTCUSD as a % of notional, so pass the price), and slippage
  per market fill. ⛔ Never cost from `SpreadPts`: it is the bar's MINIMUM tick spread.
* This project's own CSV/parquet copies, Dukascopy downloads, MT5 exports and cost constants are **superseded**. If a
  number here differs from priceData, priceData wins: re-cost or re-run before quoting. A symbol priceData lacks is added
  there first (its README, "Add a New Symbol"). Dukascopy is allowed only as an independent cross-check.
* Any number already recorded here off pre-2022 data, another data source or another cost table is **out of rule**.
  Say so whenever it is quoted.
* Refresh: `python C:\personalCode\tradingProjects\priceData\scripts\update_data.py` (terminal closed). Year verdicts:
  `priceData/docs/DATA_QUALITY.md`.

**What this project had to switch** (from a code search, 2026-09-27; all done the same day, see ✅ above):

1. **`pricedata.py`** reads `data/clean/{SYM}/{SYM}_{TF}.parquet` directly. Since 2026-09-26 that is **2022+ only**. A page
   that needs older bars for context must ask for `data/pre_clean` explicitly (e.g. `PriceData.load(..., include_pre_clean=True)`),
   and the page should say those bars are pre-clean (repaired, never tested). Verified 2026-09-27 on the split data: the
   real-data classes of `tests/test_sources.py` (9, including the GBPUSD US-vs-EU DST check against real Dukascopy, n > 400
   in 2022-26 alone) and `tests/test_pipeline.py` (42) pass.
2. **Costs:** the `config.py` `BacktestConfig` defaults (`commission_pct_side`, `slippage_per_side_usd`, the swaps) are
   hand copies of priceData's XAUUSD figures, and a copied number drifts. Read them from `COST_MODELS`. The legacy
   `engine.py` / `strategies.py` / backtest stay a demo; never quote them.
3. **Dukascopy** (`dukascopy.py`, `data.py`) stays: ChartLab charts either source and identifies which. An **FTMO** page
   is always built from priceData.

**Pre-2022 dates:** none in the library code. `tests/test_sources.py` loops the DST-disagreement weeks over 2019-2026, and
only 2022+ exists in `data/clean` now; it still passes. `tests/test_pipeline.py` has a synthetic 2020 row (fixture).
