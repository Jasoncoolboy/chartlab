# ChartLab Workstation: plan and status (approved 2026-12-02; P1-P4 built in v0.5.0, round 2 in v0.6.0, live in v0.7.0)

Written 2026-12-02 from the owner's request: "go through temp.txt and see if there is anything you can learn or
enhance on our chartlab tool. Goal: an advanced charting tool that replaces TradingView. Data source: the existing
priceData for now; better data feeds later."

`temp.txt` is the handover of another project, **Aether Desk**: a crypto research desk built on KLineChart 10.1.0 with
Binance data, bar replay, about 65 indicators, a Pine v6 subset and native drawing tools. Its crypto parts (Binance,
CoinGecko, Fear & Greed, the market tabs) have no use here. Its charting parts do, and are listed below.

## 1. What ChartLab is today, and why that blocks "replace TradingView"

ChartLab writes **one static HTML page per spec**: the bars, zones and trades are embedded when Python renders it. That
suits setup and review pages (engulfingCore depends on them), but a TradingView replacement needs things a static page
cannot do:

* open **any of the 33 symbols × any timeframe** on demand, and scroll left through all its history
  (EURUSD M1 alone is a 30 MB parquet, too big to embed);
* **replay** bar by bar from M1;
* **keep drawings** across reloads (today they vanish), and hand them back to Python.

So the plan adds a **local workstation**, a new page served by a small local data server, and **leaves the existing
static viewers alone**.

## 2. Aether Desk vs ChartLab: what to adopt

| Aether Desk has | ChartLab today | verdict |
|---|---|---|
| Bar replay: pick a start, Play, ±step, 4 speeds, scrub slider, indicators only on revealed bars | none | **ADOPT, improved:** one UTC-minute cursor drives every timeframe; a higher-TF bar still forming is built from M1 up to the cursor; audited for look-ahead (§4 P3) |
| History paging: `getBars` loads older bars on left scroll | fixed window embedded at render | **ADOPT:** local server `/api/bars?to=&limit=` |
| Full TF set built from a source TF (M1–M45, H1–H12, D1–D6, W1–W3, 1M) | native 9 + `bars="m1"` | **ADAPT:** only MT5's TFs that divide a day evenly (M2 M3 M4 M6 M10 M12 M20, H2 H3 H6 H8 H12; priceData has M1 M5 M15 M30 H1 H4 D1 W1 MN natively), binned on the FTMO server clock from M1 and anchored to server midnight. ⛔ Not Aether's count-based W2/W3: a bar counted from the first loaded bar moves when more history is paged in |
| TF pills grouped Min / Hr / Day / Wk / Mo | flat row of the spec's TFs | ADOPT (trivial) |
| Drawings: trend, ray, H-line, V-line, rect, fib, measure, note; undo / redo / clear | hand, rect, H-line; no undo | **ADOPT + the long / short position tool** (entry, SL, TP, R:R, pips, and **net R after FTMO costs** from priceData `all_in_pips`, which TradingView cannot do) |
| Drawings persist per symbol and survive a TF change | lost on reload | **ADOPT, file-backed:** `workspace/drawings/{SYM}.json` in true UTC, so Python can read the zones the owner draws by hand (a bridge from chart to research) |
| Magnet Strong / Weak / Off | soft magnet (20 px) on/off | ADOPT: Strong = always OHLC, Weak = today's soft magnet, Off |
| Y-scale Lin / Log / % | linear only | ADOPT (one chart option) |
| Indicators in their own panes, editable lengths, last-value marks | RSI / MACD squeezed into the bottom of the price pane; fixed by the spec | ADOPT via native panes (lightweight-charts v5); user-added, with parameters |
| Heikin Ashi (incremental in replay), line | candles only | ADOPT: candles, bars, line (closes only, the market-structure skill's line chart), Heikin Ashi |
| Hotkeys: Space, Esc, Ctrl+Z / Ctrl+Y, R, arrows, tool letters | Esc, Delete, + / − | ADOPT, plus Alt+G "go to date" (screenshot forensics) |
| Prefs persisted (symbol, TF, style, overlays, magnet, scale, indicator params) | only tz and magnet | ADOPT |
| Rect / measure fills as a light wash | rect at 0.07 | already done |
| Pine v6 subset (indicators only; no `strategy.*`, no `request.security`, no look-ahead) | none | **LATER, maybe never:** the research is in Python. First choice: Python indicators computed by the server and streamed to the chart |
| Live last bar (Binance WebSocket, REST fallback) | none | LATER, with the data-feed work: the server's feed interface leaves room for it |
| Not shipped there: stay-in-tool, IndexedDB cache, session marks, compare series | none | sessions (Asia / London / NY in UTC, previous day / week high-low) in P5; compare series later; no cache needed with a local server |

**Not adopted:** the crypto tabs and feeds, the pastel theme and IBM Plex font (ChartLab keeps its dark TradingView-like
look and the review theme), KLineChart Pro, and the replay start dropdown of ~360 entries (here you click a bar or type a
date).

## 3. Engineering lessons from temp.txt worth keeping

1. **"Steal APIs, keep the desk."** They kept their own chrome and took only the library's APIs. Here: keep ChartLab's
   overlay painting, soft magnet, clock handling and `debug()` test handle, and change the internals.
2. **Push bars incrementally** in replay and live (`series.update(bar)`); never `setData` the whole series each step.
3. **Anchor every built bar to a fixed origin** so paging in older history never moves a boundary (see the TF row above).
4. **Drawings are stored in time and price, never bar index**, per symbol, and survive a TF switch. ChartLab shifts
   times for the MYT display, so it must **store true UTC** (remove the display offset before saving).
5. **In replay, indicators and scripts see only revealed bars.** Here that is also proven by a cut test (§4 P3).
6. **One runtime shared by the browser and node tests** (their `pine.js`). Here: the bar folding, indicators and replay
   cursor go in one JS module, tested in node (v22 is installed) **and** checked against the Python implementation.
7. Hotkeys ignore input / textarea / select; Space opens the replay panel first, then plays.
8. Load saved prefs **before** drawing the UI that depends on them.

## 4. Plan

### Design choices

* **New page, existing contract frozen.** `assets/viewer.html` and `assets/review_viewer.html` stay on lightweight-charts
  4.2.0 and keep `window.ChartLab` (`api`, `debug`, `navigation`, `ValkNavigationActive`). engulfingCore's
  `forward/lib/structure_grade/page_script.js` calls `series.setMarkers` and `chart.addLineSeries`, which v5 removed, so
  upgrading the shared viewer would break its pages.
* **Workstation on lightweight-charts v5** (native panes), vendored as a second file and pinned. It is the same library
  family as today, so the overlay primitive, magnet and tests carry over. KLineChart (Aether's choice) brings drawing
  tools ready-made, but it would mean a second charting stack and rewriting what already works and is tested.
* **Local data server** `python run.py serve` (stdlib `ThreadingHTTPServer`, bound to **127.0.0.1 only**; symbols and
  TFs whitelisted from priceData's manifest; no file path ever taken from the browser). A `Feed` interface with one
  implementation, `PriceDataFeed`; a better data feed later plugs in behind the same endpoints.
* **Data rules unchanged:** bars from priceData only, clean years (2022+) only. `pre_clean=1` adds only the
  price-verified FX years, labelled on the chart. Paging stops at `clean_from` with a visible marker. Data notes
  (priceData's verdict, ChartLab's M1 check) are shown as today. UTC inside, MYT on screen.
* API sketch: `GET /api/symbols` (digits, pip, `clean_from`, TFs) · `GET /api/bars?symbol&tf&to&limit[&pre_clean]` ·
  `GET /api/m1?symbol&from&to` (replay) · `GET /api/costs?symbol&price` (`all_in_pips`) ·
  `GET/PUT /api/drawings/{SYM}`. Memory: an LRU cache of loaded frames (about 4 symbols' M1).

### Phases (each one ends tested, documented, committed on a feature branch)

| phase | delivers | tests |
|---|---|---|
| **P1 shell + server** | `server.py`, `feeds.py`, `assets/workstation.html`; symbol picker (33), grouped TF pills incl. the built TFs, left-scroll paging, Lin / Log / %, candles / bars / line, MYT / UTC, data badge, soft magnet, prefs, hotkeys, Alt+G | endpoints in-process; built TFs vs native where both exist (H4 from M1 = native H4) and H2 from M1 = H2 from H1; paging gives the same bars as one big load; nothing before `clean_from` without `pre_clean`; headless Edge reads `Workstation.debug()` |
| **P2 drawings** | trend, ray, H / V line, rect, fib, measure (Δ, pips, %, bars, time), note, **long / short position** (R:R, pips, net R after costs); select, move, delete, undo / redo; saved per symbol in UTC; export / import JSON | geometry and storage round trip (MYT on, TF switch, reload); position-tool costs equal `all_in_pips` on FX and on gold (5-digit and 2-digit prices) |
| **P3 replay** | click a bar or type a date → Play / pause / step / speed / scrub / exit; one UTC-minute cursor for every TF; the forming higher-TF bar built from M1 up to the cursor; Heikin Ashi incremental; indicators on revealed bars only; spec overlays with a `known` time appear only once known | **cut test:** at cursors on TF boundaries, the weekend open and a DST switch, every TF's bars and indicator values at T equal those computed from data cut at T; a **planted leak** (admit the next M1) must fail; JS folding = Python `aggregate_m1` at every bar close |
| **P4 layouts** | 1 / 2 / 4 charts, e.g. the owner's triads (D1-H4-H1, H4-H1-M15) with synced crosshair, time and replay cursor | sync checks in headless Edge |
| **P5 indicators + sessions** | user-added indicators in panes with parameters (SMA EMA BB RSI MACD ATR Stoch Donchian), sessions (Asia / London / NY), previous day / week high-low | JS values = a pandas reference on the same bars |
| later | live feed (with the data-feed work), alerts, practice trades in replay walked forward with priceData costs, compare series, Python or Pine-subset indicators, opening static specs (`?spec=`) in the workstation | |

### Edge cases to design for

DST weeks (bin on the server clock, then convert); weekends and session breaks (no empty bars); BTCUSD trading
through weekends; MN and W1 labels (MT5 W1 opens Sunday 00:00 server); 5-digit FX and 3-digit JPY precision (test
every path on a 5-digit pair, not only gold); the bar still forming at the data end (left out, as today); a drawing
made in MYT saved in UTC; a page open while `update_data.py` refreshes priceData (the server re-reads on a file
mtime change, never mid-request).

## 5. The owner's decisions (2026-12-02)

1. "Yes" to the local workstation, **and** keep making individual frozen static pages from the chart code (Export), and
   "if provided info, if clicked, will populate the setup and show on the chart" (the Setups panel).
2. Library: "which is better and more efficient and faster: do research for the best of the best and implement". Decided
   on a benchmark, §6.
3. "Keep the phases and add multi screen or multi chart on one screen": layouts of 1 to 8 charts and synced extra
   windows (P4).

## 6. Library decision (2026-12-02): lightweight-charts 5.3 + lightweight-charts-drawing 0.11

**Candidates** (npm, 2026-12-02): lightweight-charts 5.3.0 (TradingView, Apache-2.0), KLineChart 10.1.1 (Apache-2.0,
Aether's choice), lightweight-charts-drawing 0.11.2 (MIT: 86 TradingView-style drawing tools as one lightweight-charts
v5 primitive, export / import JSON, magnet, a view-only mode). **Ruled out:** TradingView Advanced Charts (not licensed
for personal use), SciChart (commercial EULA, watermark), Highcharts Stock (commercial licence).

**Benchmark**, headless Edge, real priceData EURUSD M1, medians of 2 runs (scratch harness, not in the repo). LWC5d =
lightweight-charts 5.3 with the drawing plugin holding 150 drawings.

| | KLineChart 10.1 | LWC 4.2 | LWC 5.3 | LWC5d |
|---|---|---|---|---|
| load 200 k bars (ms) | 1,291 | 658 | 664 | 679 |
| load 1.81 M bars (ms) | 8,924 | 5,174 | 4,151 | 4,788 |
| pan / crosshair at normal zoom | 60 fps | 60 fps | 60 fps | 60 fps |
| all 1.81 M bars on screen, pan (ms a frame) | 4,090 | 1,489 | **16.8** | 21.4 |
| append one bar, 20 k loaded (ms a frame; replay / live) | 116.5 | 17.9 | 16.9 | 20.1 |
| append one bar, 200 k loaded | 950 | 157.5 | 113.8 | 127.3 |
| append one bar, 1.81 M loaded | 9,163 | 1,445 | 1,190 | 1,401 |
| JS heap per bar | ~0.16 KB | ~0.86 KB | ~0.86 KB | ~0.86 KB |

lightweight-charts 5.3 is the fastest on every timing (its data conflation keeps a fully zoomed-out 1.8 M-bar chart at
60 fps; KLineChart takes 4 s a frame), and the drawing plugin costs about 10 ms of work a frame with 150 drawings while
staying near 60 fps. KLineChart only uses less memory. Consequences built in: a chart holds at most 120,000 bars (pages
of 3,000, the far side dropped), and replay keeps its series moderate, because an update costs more as a series grows.

## 7. Status (v0.5.0, 2026-12-02)

| phase | built | proven by |
|---|---|---|
| P1 shell + server | `server.py`, `feeds.py`, `assets/workstation/` (index.html, app.js, core.js, ws.css). Symbol box + watchlist (33, D1 change), quick TF pills + every TF grouped (built TFs too), paging both ways (cap 120 k), candles / bars / hollow / Heikin Ashi / line / area, Lin / Log / %, MYT / UTC, data badge, magnet weak / strong / off, prefs per window in `workspace/layout.json`, hotkeys, Alt+G | server tests (built TFs = an independent build from H1, paging = one load, clean years only, refusals); page tests (paging equals one big load, every style and scale, panes in and out, H2 bar for bar from the feed) |
| P2 drawings | the plugin's 71 tools in six flyouts; undo / redo; text editing; Objects list; saved per symbol in UTC; position tool labels by ChartLab (distance in price / % / pips, RR, net R after costs); a view-only manager for setups | page tests (saved in UTC, back after a reload, unchanged through MYT <-> UTC, the file not rewritten by a zone switch; net R = priceData `all_in_pips`) |
| Setups + Export | Setups panel (files, Paste, click, `[ ]`, URL), Export to a static page | page tests (an ftmo-clock file opened by URL lands at the right UTC time with zone and position; Export writes a page that opens without errors) |
| P3 replay | bar / date start, play 0.5-10 /s, step one bar of the active chart or 1-60 min, one cursor for every chart and window; the forming bar on every TF folded from M1 by the server's bins; indicators on revealed bars; setup zone / entry / exit appear only once their time has passed | page cut test: at 4 cursors (the Mondays after both US DST switches, a Sunday, mid-month) and 6 steps from each, 8 charts M5..MN incl. built H2 equal `aggregate_m1` of M1 cut at the cursor, nothing at / after it on a chart; power: the expected bars one minute later differ in > 80 % of the checks |
| P4 layouts | 1 / 2 / 2v / 1+2 / 3 / 4 / 6 / 8 charts, triads, sync crosshair / time / symbol / replay; extra windows synced by BroadcastChannel | page test: a second window follows the replay cursor and shows the right bars; layouts and crosshair sync looked at in screenshots |
| P5 | indicators (ten, parity with pandas); sessions and previous day / week / month levels, the replay scrub slider and practice trades: v0.6.0, §8 | node + parity tests |

**Next, by value:** reading a drawn zone file from Python (a helper in `pricedata`); opening a static spec (`?spec=`)
in the workstation; a live feed for real-time alerts (owner question, §8).

## 8. Round 2 = v0.6.0 (2026-12-03)

Owner, 2026-12-02: finish sessions / previous day-week levels, the replay slider and practice trades; "isnt there any
way to increase [120,000] or on demand hold more"; "any way to warn user if simultaneous edit on going"; "customization
to the interface looks ... grids and indicators and maybe even drawings can be toggled on and off. enhance UI UX";
"an alert system ... send to my telegram or email"; merge into main when complete.

| feature | built | proven by |
|---|---|---|
| Server clock and sessions | `core.js`: `serverOffset` (= New York + 7 h, via Intl), `zoneOffset`, `wallToUtc`, `periodEnd`, `SESSIONS`, `sessionWindows`, `sessionBoxes` | node: both 2025-26 server-clock switches, London 08:00 = 08:00Z / 07:00Z across BST, Tokyo, cut test |
| Previous-period levels | `periodLevels` on D1 / W1 / MN bars; in replay only periods ended by the cursor, and the forming period's prices blanked before they reach it | node: segments + cut test + a planted leak (`now + 1 day`) that must differ; page: levels = priceData D1 / W1 high-low, the forming day never a level |
| Overlay | one series primitive per chart (session fills under the candles, level lines and alert shapes over them) | screenshots looked at; `WS.debug()` lists boxes / levels |
| Scrub slider | a window around the start; forward <= 2 days = fold M1, else rebuild | page cut test at four slider moves (forward 5 h, 30 h, back 7 h, forward 6 days) |
| Practice | `C.Practice` (fills, exits, costs), walks serialised so no M1 bar is walked twice; a backward jump archives the session | node: long market / short limit (target triggers on the ask), gaps, both in one bar, rejects, cut test; page: fill, exit and net R = an independent re-walk on priceData M1 with priceData costs |
| Alerts | `alerts.py` + `/api/alerts*`; the page's dialog, tab, lines, notification | `test_alerts.py` 15 (engine = brute force on real bars; fake senders); page: a dialog alert, an armed alert fires into the page, a drawing-linked alert follows the drawing |
| Conflicts | drawing revision (sha256 of the file), 409 + theirs, banner, BroadcastChannel presence | server test (409); page test (banner, merge keeps both, presence notice) |
| Bars per chart | `capOf()`: 500k / 300k / 200k / 120k by layout, setting to 2 M; pages sized by zoom; Load all | measured: 1.01 KB of JS heap a bar (EURUSD M5, 364,403 bars, 365 MB, 5.5 s), a fully zoomed-out pan ~39 ms a frame; page test: Load all = the feed's whole D1 history |

**Limits and owner questions.** Alerts fire when priceData has the bar: nothing refreshes priceData on a schedule
(`update_data.py` needs the MT5 terminal closed), so an alert is as late as the last refresh. Real time needs a live
feed (e.g. the MetaTrader5 package against the running terminal), which the priceData-only rule does not allow
without the owner's go (given 2026-12-03, built in v0.7.0: §9). Practice uses priceData's default spread (`COST_MODELS`, which priceData recommends), not
the per-year era estimate.

## 9. Round 3 = v0.7.0: live feed for the alerts (2026-12-04)

Owner, 2026-12-03 / 04, answering the plan's four questions:
* the running FTMO terminal may extend priceData;
* "isnt there any way to sync it accordingly rather than when refresh it replaces? wouldnt it cost memory and
  unnecessary room for error?";
* the reader: "keep in pricedata only please";
* the refresh: "keep it as it is currently";
* the trigger: "intrabar as it touches";
* then: "make sure check code and test for integrity of data and no synthetic and mishaps".

| layer | built | proven by |
|---|---|---|
| L0 spike | MetaTrader5 package on the running terminal | 32 readable symbols x 3 days = `data/clean` exactly; server clock |
| L1 priceData | `price_data/live.py` `LiveSync`: closed M1 written once to `data/live` after the clean end; bar checks (reject / flag), re-reads, native M5 / H1 vs live M1, the attach probe, the hand-over after a refresh, one writer; `load(include_live=True)` | priceData `tests/test_live.py` 18 with planted defects; real runs: probes 47,520 minutes equal, 5,906 bars, 0 rejected; `docs/LIVE.md` |
| L2 feed + alerts | the live splice, `forming`, `/api/live`, `/api/quotes`; touch / close trigger, `touch_bar`, arming, feed health, 1 s engine | `test_live_feed.py`: live frames = native bars M1..MN; touch timing vs an independent walk + a planted look-ahead; arming + a planted control |
| L3 page | the live loop (forming bar in place, completed bars appended), LIVE badge, trigger choice, live watchlist | page test in headless Edge on a growing live layer; a real run with screenshots looked at |

**What the real run found:** an alert made mid-minute fired on that minute's earlier low (since = the minute). Fixed
by arming (README, CHANGELOG 0.7.0).

**Limits:**
* Live bars are display and alerts only.
* While the terminal stays open the 06:30 refresh aborts, so the clean data does not move and the live layer grows
  (about 2 MB a month a symbol). Closing the terminal now and then lets the refresh verify and hand over (owner question).
* A touch inside the arming minute can be missed (by design: never a false fire).
* The page polls once a second (no push).

## 10. Round 4 = v0.8.0: launcher, terminal closed, safe saves, favourites (2026-12-04)

Owner, 2026-12-04:
* "a shortcut to desktop for warning me if ftmo not open and to open it before run the script which will run the
  chartlab and then after run successful open a tab in edge";
* "if ftmo closes mid way while running the chartlab, ... pop up for me to open up and run accordingly without any
  interruption";
* "auto save of the drawings", "essential drawings", "favourite feature to only show which drawings i favourited",
  "haven't saved chart drawings or changes before closing the tab".

Answers: the plan as a whole; favourites = a favourite TOOLS bar; one real close / reopen of the terminal allowed.

| part | built | proven by |
|---|---|---|
| launcher | `scripts/ChartLab.ps1`, `make_shortcut.ps1`, desktop **ChartLab** | Cancel / No / already-running runs on port 8799 with a scratch workspace; the real dialog under PowerShell 5.1 found, read and cancelled |
| terminal closed | priceData: `terminal_pids`, 2 s look, attach without the lock, settle, repair, `rev` / `changes_after`, a reused-pid lock taken over. ChartLab: `terminal.py` popup, `/api/terminal/open`, page banner, chart reload on `rev`, alerts on inserted / revised bars (LATE) | priceData `test_live.py` 27; `test_live_resume.py`, with planted controls; the real run below |
| saves | localStorage backup until confirmed, retry, keepalive flush, leave warning, restore, badge | `test_saves_favourites.py` (a server that refuses saves, then takes them) |
| favourites | favourite tools bar, stars in the tool menus, essentials, Alt keys | `test_saves_favourites.py` |

**The real run** (port 8799, scratch workspace, account 1515290012):
* the terminal was closed with `CloseMainWindow`: gone at +4.0 s, `down` at +4.3 s, `terminal_open: false` at
  +5.4 s; the popup was on screen and the banner on the page;
* reopened with the banner's button: the process ran at +0.8 s, the popup closed itself, the layer was live again
  (probe 47,520 minutes equal), the banner went and the badge read "● LIVE";
* 396 terminal minutes over 33 symbols around the outage: 0 missing, 0 extra, 0 different.

**It found:**
1. `/api/live` hung for more than 5 s while the attach waited for the starting terminal (fixed in priceData);
2. the close minute of 19 crosses came back short and was revised a minute later, and alerts did not re-check revised
   bars (fixed);
3. closing ChartLab's window leaves the writer lock, which a reused pid could make look alive (fixed in priceData).

**Limits:**
* The attach probe still holds the lock for about a second.
* A higher-timeframe close alert is not re-judged on a late bar.
* Closing the "ChartLab live" window kills the server without its clean-up. The writer lock is taken over at the
  next start, and every written bar is already on disk.

## 11. Round 5 (planned 2026-12-07): closer to TradingView

The review and the plan are in `docs/ROUND5_PLAN.md`. The owner approved it on 2026-12-07 with every default
Q1-Q10 ("proceed with plan accordingly go"). **Phase 1 is done in v0.8.1**: B1-B4 and the layer order
(CHANGELOG). **Phase 2 (speed) is done in v0.9.0**: measured before and after in `docs/ROUND5_PLAN.md` §10. **Phase 3 (the desk: any timeframe, favourites, the timeframe box, symbol search, date range, countdown, data window, Focus) is done in v0.10.0. Phase 4 (the watchlist from FTMO's symbols, live data only for the watchlist, open charts and alerted symbols) is done in v0.11.0.** The plan covers:
- the four bugs;
- the code review;
- the watchlist from FTMO's symbols with downloads through priceData;
- new and custom timeframes;
- the layer order;
- alerts;
- Focus mode;
- the setups guideline;
- seven phases.
