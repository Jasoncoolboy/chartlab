## START HERE: Workstation round 2 = v0.6.0 (2026-12-02 -> 03, DONE, MERGED INTO MAIN: PR #3, `b08ef61`)

**Next session:** nothing half-done. Open owner question: a live feed for real-time alerts (below). Ideas in
docs/WORKSTATION_PLAN.md §7 "Next". Future edits on a new feature branch from main.

**Owner's request (2026-12-02, second message):** do every "not done yet" item (sessions + previous day / week high-low,
a replay scrub slider, practice trades in replay); the 120,000-bar cap: "any way to increase it or on demand hold more?";
two windows editing drawings: "warn the user if a simultaneous edit is going on"; "find all the best and efficient to make
a charting platform: customization of the interface looks, grids and indicators and drawings toggled on and off, enhance
UI/UX"; "plan and implement an alert system ... send to my telegram or email or something"; fix the chartlab path in the
global notes "and all the places"; "once complete this round of enhancements merge into main".

**Plan (docs/WORKSTATION_PLAN.md §8 has the detail):**
- [x] Paths: `~/.claude/CLAUDE.md` ChartLab line -> `C:\personalCode\tradingProjects`; the same wrong line fixed in 7
      engulfingCore scripts (bytes replace, CRLF kept, NOT committed there: the owner commits engulfingCore). Memory
      `windows-path-format` (the `C:\c\` mistake: never hand `/c/...` to a native program).
- [x] core.js: server clock (= New York + 7 h) and market zones via Intl; sessions (Tokyo / London / NY, local market
      time, DST-correct); previous day / week / month levels; the practice-trade engine (BID bars, priceData costs).
      Node tests 17/17 (cut tests + a planted-leak control for the levels).
- [x] server: drawings revision (409 on a stale save); `alerts.py` (store, engine thread, Telegram / e-mail / webhook);
      practice journal; pages up to 100k bars, `total` in /api/bars; `commission_line` in /api/costs (= priceData's
      commission_pips exactly on EURUSD, XAUUSD, USDJPY, EURGBP, BTCUSD). tests/test_alerts.py 15/15 (engine = a
      brute-force walk on real M1 / H1; fake Telegram / webhook / SMTP, no real message), test_workstation_server 16/16.
- [x] page (app.js, index.html, ws.css, 2026-12-03): Overlay primitive (session boxes, PD / PW / PM levels, trend-line
      and zone alert shapes), replay scrub slider, practice panel (walks serialised: no M1 bar walked twice; a backward
      jump archives the session), alerts UI (dialog, Alerts tab, channels with Send test / Find my chat id, chart lines,
      notification + sound), conflict banner + presence, look settings + View menu, right-click menu, screenshot,
      maximise, bars per chart by layout + Load all. Bug found by looking at a screenshot: LWC 5's
      `logicalToCoordinate` answers 0 for a FRACTIONAL logical index (every box at x = 0); `xOf` interpolates.
- [x] page tests 11 -> 17 (all pass, ~80 s); screenshots looked at (sessions + levels M15, alerts, light theme +
      right-click, replay + practice). Measured: 1.01 KB of JS heap a bar (EURUSD M5 364,403 bars = 365 MB, Load all
      5.5 s, zoomed-out pan ~39 ms a frame).
- [x] docs: README Workstation (v0.6.0 rows, keys, API), WORKSTATION_PLAN §8, CHANGELOG 0.6.0, `__version__` 0.6.0,
      project CLAUDE.md, in-page help.
- [x] full suite: 246 tests OK in 210 s (2026-12-03).
- [x] committed `84e2808` on `workstation-20261202` (not agents.md, PROJECT_SUMMARY.md, temp.txt: the owner's), pushed,
      PR #3 (v0.5.0 + v0.6.0) merged into main at the owner's request (`b08ef61`, 2026-12-03).

**Alerts and data:** priceData is the only bar source (owner rule) and has no scheduled refresh, so the alert engine fires
when new M1 bars land in priceData (it watches the files' mtimes). Real-time alerts need a live feed: a question for the owner.

**Background jobs:** none (the suite runs in the foreground of a session). Tests: `python -m unittest discover -s tests`
(~3-5 min). **Owner question still open:** a live feed for real-time alerts (priceData-only rule).

## Workstation build, round 1 = v0.5.0 (branch `workstation-20261202`, 2026-12-02, DONE)

**Owner's request (2026-12-02):** "go through temp.txt ... enhance our chartlab tool. Goal: an advanced charting tool that
replaces TradingView; priceData for now, better data feeds later." Then, on the plan (docs/WORKSTATION_PLAN.md):
1. "yes" to the local workstation, AND keep the chart code able to make individual frozen static pages; and "if provided
   info, if clicked, will populate the setup and show on the chart" (a setups list: click one -> the chart shows it).
2. Library: "which is better and more efficient and faster. Do research for the best of the best and implement; we need to
   recreate TradingView or a better charting tool."
3. "Keep the phases and add multi screen or multi chart on one screen."

**Plan:** docs/WORKSTATION_PLAN.md (phases P1 server + workstation page, P2 drawings + position tool, P3 causal multi-TF
replay, P4 multi-chart on one screen + multi-window sync, P5 indicators + sessions). Static viewers stay frozen
(engulfingCore calls lightweight-charts v4 APIs through `ChartLab.api()`).

**Status (2026-12-02, end of session): v0.5.0 built, 225 tests pass, committed on `workstation-20261202` and pushed.**
Plan + benchmark + per-phase status: docs/WORKSTATION_PLAN.md §6-§7. Use: README "Workstation".
- [x] Research + benchmark (headless Edge, real EURUSD M1): lightweight-charts 5.3 fastest on every timing; KLineChart
      4 s a frame zoomed out and 116 ms to append a bar at 20 k. Decision: LWC 5.3 + lightweight-charts-drawing 0.11.2,
      vendored in assets/workstation/lib (README there: licences, sha256).
- [x] P1 `server.py` + `feeds.py` + `assets/workstation/` (index.html, app.js, core.js, ws.css); `python run.py serve`.
- [x] P2 drawings (71 tools, saved per symbol in UTC in workspace/drawings), undo / redo, Objects list, position tool
      labels by ChartLab with net R after priceData costs (the plugin's own BID-only P&L is hidden on purpose).
- [x] Setups panel (workspace/setups/*.json, Paste, click, `[ ]`, `/?setups=&setup=`) + Export to a static page.
- [x] P3 causal replay (one UTC cursor, forming bars folded from M1 by the server's bins), cut-tested M5..MN.
- [x] P4 layouts 1..8 + triads, sync crosshair / time / symbol / replay, extra windows via BroadcastChannel.
- [ ] P5 rest: sessions (Asia / London / NY), previous day / week high-low; replay scrub slider; practice orders in replay
      walked on M1 with priceData costs; a Python reader for workspace/drawings; `?spec=` in the workstation.
- Tests: `python -m unittest discover -s tests` (225, ~4 min). The page tests need Edge + `websockets` (tests/cdp.py
  drives Edge over the DevTools protocol, throw-away profile).

**Known limits:** a chart holds at most 120,000 bars; replay pages older bars but not newer ones; the replay buffer
restarts itself past 150,000 M1 (a short reload); drawings from two windows on one symbol: the last save wins.

**For the owner:** delete the stray folder `C:\c\` (only test files written there by mistake on 2026-12-02; the
safety check blocked removing it from here). The owner's untracked `agents.md`, `PROJECT_SUMMARY.md`, `temp.txt` are
left alone (not committed).

**Background jobs:** none.

## v0.4.3 level-line zones (2026-10-29, Claude, branch `level-line-zones-20261029`)

engulfingCore owner: "the yellow line showing screenshot entry please make it thinner". A zone with `style: "line"` (or
low == high) is now ONE stroke of `width` px (default 1; 0.5 in the review theme), no fill; `zones_from_rows` / `validate`
check `style` and `width`. Spec: docs/CHART_SPEC.md zone table; CHANGELOG 0.4.3. Full pytest 198 passed (195 + 3 new in
tests/test_level_lines.py, both viewers painted in headless Edge). PR #2 merged into main at the owner's request (2026-10-29,
"merge the pr in chartlab to main if all good"; suite re-run 198 passed before the merge). The owner's untracked `agents.md` /
`PROJECT_SUMMARY.md` are left alone.

## Review navigation and presentation COMPLETE (2026-10-27)

Owner requested free panning, visible timeframe controls and reusable review presentation. Shared viewer plus opt-in review theme updated. Read docs/REVIEW_NAVIGATION.md. Full pytest: 195 tests and 2 subtests PASS (10 expected synthetic-data warnings). New tests/test_review_navigation.py covers the generic adapter, both free edges, five-digit prices and opt-in theme. Flake8: new test clean; chart.py has 76 pre-existing style findings unchanged from HEAD; no new findings. EngulfingCore real Chromium mouse-input audit passed both directions and right-edge overscroll on7 charts; embedded toolbar and all15 eight-timeframe round trips passed. The first input harness failed to drive mouse events; real CDP input replaced it. File navigation through CDP was aborted by Edge startup; fresh targets over a temporary loopback server worked. Existing file-URL iframe regression also passed. No data/engine changes. Commit/push this completed change.

# ChartLab — next session / handover

## State (2026-10-13, v0.4.2)

- **v0.4.2 (engulfingCore session 29, owner: "the 6 pixel is too close, maybe make it 20px and box shading looks fine
  for now"):** the soft magnet's default reach is 20 px (viewer `MAGNET_PX`, `chart.py` docstring, `docs/CHART_SPEC.md`,
  README). **193 tests pass** (the magnet test checks the 20 px reach).

- **v0.4.1 (engulfingCore session 28, owner):** the crosshair is FREE with a soft magnet — it snaps to the hovered
  candle's high / low / close only within `magnetPx` screen pixels (default 6; spec `magnetPx`, `chart.spec(magnet_px=)`,
  `?magnet=<px>`, 0 = never; a remembered **Magnet** box in the toolbar). lightweight-charts' Magnet mode had pulled it to
  the close at all times. Zone boxes clearer: fill 0.22 (was 0.12; spec `zoneOpacity`, a zone's own `opacity`), border
  0.85, label solid, and `rgb(...)` / `rgba(...)` colours parsed (an rgba colour used to be drawn unchanged for fill,
  border and label alike = the "unclear" boxes on engulfingCore's pages). **193 tests pass** (6 new: the snap through the
  chart's own mouse handler, the zone alphas, the spec checks). Committed and pushed (`418ee2a`,
  2026-10-13, once the owner had signed in to GitHub on this PC).

## State (2026-09-27)

- Only `main` exists, **pushed to `origin` with tags `v0.3.0`** (the 2026-09-20 commit that set 0.3.0 — the tag was
  missing) **and `v0.4.0`** on 2026-09-27. Version string `0.4.0`.
- Tests: **187 pass** (`python -m unittest discover -s tests`, ~40-60 s). `tests/test_viewer.py` runs pages in headless
  Edge (skips without a browser; `CHARTLAB_BROWSER` points at one).
- ✅ **priceData switch done** (priceData `todo.md` project #9, `CLAUDE.md` ✅ block): clean years only by default
  (`--pre-clean` adds only the price-verified FX years, labelled); priceData's manifest verdict read; page data badge
  (spec `notes`); `CostConfig` reads `COST_MODELS`; `backtest --source ftmo`.
- ✅ **Overlays stay put**: zones, trades and drawings are painted in the chart's own frame (series primitive), so a
  zoom, pan, price-axis drag or timeframe switch no longer moves them off their price/time (owner report 2026-09-27).
- ✅ Handover items of 2026-09-26: priceData verification status shown; the 2026-09-21 holes are gone (ChartLab's M1
  check: all 72 native frames of the 9 symbols clean over 2022+, and the 09-14..09-25 window clean on
  EURUSD/GBPUSD/USDJPY; the two real-data `DataWarning`s in the test output are gone); release 0.4.0 cut (local).
- ✅ Known limits closed: page shows its data warnings (badge); `bars="m1"` drops the forming bar; W1/MN on short
  windows are covered by priceData's verdict; a timeframe switch keeps the time window; the legacy backtest ran end to
  end on both sources.

## To do

1. Nothing open in ChartLab itself. **Owner decisions (2026-09-27):** the price axis keeps fitting the candles only — a
   zone or SL/TP outside their range is reached by zooming out, no auto-widening wanted; the Dukascopy path stays as it is.
2. **Optional, in another project:** `scalperEngulfingSystem/tools/chart/system3_setup_pages.py` works around three things
   ChartLab now handles (snapping times to the bar, R written into the label instead of `net`, `page_frames` built from M1).
   It could pass exact times with `net_unit="R"` and use `bars="m1"`. That project's call.
3. Pages built from native EURUSD/GBPUSD/USDJPY M30–D1 between 2026-09-23 and 09-26 should be rebuilt — ChartLab keeps
   none itself (`out/` is scratch); other projects' saved pages are theirs to check (scalperEngulfingSystem's System 3
   pages were built from M1 and are not affected).

## Not verified / known limits

- The Dukascopy datafeed throttled to 30 s–3 min per daily file on 2026-09-27; `download → build → resample → backtest`
  ran end to end on the 15 days that arrived (XAUUSD 2026-05-01..21, in the git-ignored `data/`), not on a long history.
- `tests/test_viewer.py` runs `requestAnimationFrame` on a 16 ms timer: headless Chromium under a virtual-time budget
  stops producing animation frames after load (measured). Real browsers are unaffected; the overlay tests prove the
  painting happens in the chart's frames, under that shim.
- `debug().painted` is the last painted frame: after changing the view, read it after `ChartLab.frame()`.
- The legacy engine books USD with a fixed swap per night: `CostConfig` supports EURUSD, GBPUSD, AUDUSD, NZDUSD, XAUUSD,
  XAGUSD only. It is a demo — never quote it.
- Pre-clean bars (`--pre-clean`) are context only; never test or quote on them.
- Headless Edge `--dump-dom` stalled occasionally until background networking was disabled; `run_page` has a 45 s
  timeout and one retry.
