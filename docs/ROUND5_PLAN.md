# ChartLab round 5: closer to TradingView (review and plan)

**Status: APPROVED 2026-12-07 with every default Q1-Q10. Progress and measured results: §10.**

What this plan is based on:
- every file of the workstation: `app.js`, `core.js`, `index.html`, `ws.css`, `server.py`, `feeds.py`,
  `alerts.py`, `terminal.py`, the launcher;
- the static pipeline: `pricedata.py`, `sources.py`, `setups.py`, `chart.py`, `export.py`, `cli.py`;
- the two vendored chart libraries;
- priceData's live layer and its add-symbol procedure.

Numbers marked *measured* were taken on 2026-12-07. The bug causes come from reading the code. Before any fix, a test
that fails on today's code must confirm each cause (Phase 1).

## At a glance

| asked (2026-12-07) | in short | where | phase |
|---|---|---|---|
| Review every file for best practice and efficiency | The data code is careful. The page redoes whole charts on small changes. The server speaks HTTP/1.0 JSON and is polled. `app.js` is one 2,563-line function. | §3 | 2, and all |
| Settings / indicators lost on a layout change ("shows once clicked") | New charts are made from defaults or from old hidden configs, never from the chart you changed. | B1 | 1 |
| Magnet not snapping while drawing | Two magnets disagree: the crosshair's (20 px, switched off while drawing) and the drawing tool's (50 px). There is no preview, and the bar search scans every bar. | B2 | 1 |
| Crosshair hidden over a rectangle | Drawings paint in the layer above the crosshair. | B3 | 1 |
| Remove the TV icon | `attributionLogo: false`; the credit moves to Help → About. | B4 | 1 |
| Drawings / price in front or behind | A layer-order setting (default: price in front); a visual order per drawing | §4.3 | 1 |
| Focus button | Focus mode: the charts and the favourite tools bar (Shift+F) | §4.5 | 3 |
| Favourite timeframes on the top bar | A ☆ in the TF menu; the starred TFs make up the top bar | §4.2 | 3 |
| 3M, 6M, 1Y, 2Y, 3Y, custom TFs typed or searched | Yes, built in milliseconds from bars priceData already has | §4.2 | 3 |
| Watchlist add / remove from FTMO's list; download what priceData lacks | The catalogue comes from the FTMO terminal through priceData. "Add to priceData" queues priceData's own add-symbol procedure. | §4.1 | 4, 5 |
| Live data only for the watchlist | priceData's live layer syncs a symbol set that ChartLab keeps up to date | §4.1 | 4 |
| Better alerts | An alert manager (edit, log, lines on the chart), new conditions, sturdier delivery | §4.4 | 6 |
| Setup-file guideline | One inbox per system, one format, one helper; a pointer in the global notes | §4.6 | 7 |

## 1. The request (owner, 2026-12-07)

1. Review every code file: is it the best and most efficient way.
2. Research and plan: make the UI and ease of use closer to TradingView; suggest missing features; improve existing ones.
3. Watchlist: add and remove symbols. The list comes from FTMO: every symbol it provides. A symbol that priceData does
   not have is downloaded, through priceData.
4. Live data only for the watchlist.
5. Timeframes 3 months, 6 months, 1 year, 2 years, 3 years, and custom timeframes typed or searched. The owner asked:
   "shouldn't be too much work to rebuild from existing data right?" Right, see §4.2.
6. Bug: after changing settings or indicators on one chart, a layout change does not carry them to the other charts;
   "it shows once clicked".
7. Bug: with a drawing tool active, the magnet does not snap properly to the candle's high, low, open or close.
8. Bug: hovering over a drawn rectangle makes the crosshair disappear; it must stay visible.
9. Drawings in the foreground or background, likewise the price. Default: price in front, drawings behind.
10. Better alerts, UI and features, "as much as possible".
11. A Focus button that shows mainly the charts and the favourite toolbar.
12. A guideline for setups: where a system creates and puts its setup files, so future work on any system knows.
13. Favourite timeframes, shown on the top bar when starred.
14. Remove the "TV" icon.

## 2. The four bugs: cause, fix, test

### B1. A layout change does not carry your chart's changes (request 6)

**What you see.** You change the indicators, chart type or scale on one chart, then switch layout (1 → 2, 4, ...). The
other charts show defaults or older settings. Clicking one of them shows its own settings in the top bar.

**Cause** (`assets/workstation/app.js`):
- `buildGrid()` (line 1113) fills a bigger layout from `S.cells`, first with the configs of charts that a smaller
  layout hid. It keeps them (`S.cells.slice(0, n).concat(S.cells.slice(n))`), so 4 → 1 → 4 brings the three old
  charts back exactly as they were.
- The rest come from `cellCfg(symbol, next TF)` (line 103): EMA 50, candles, normal scale. Nothing is copied from
  the chart you changed.
- `triad()` (line 1477) copies indicators by POSITION from the old configs, not from the active chart.
- The top bar shows the ACTIVE chart's style, scale and TF. Clicking another chart makes it active, so its own older
  settings appear: "it shows once clicked".
- Side issue: `layoutMenu` never calls `paintMax()`, so a chart maximised in the old layout can stay maximised.

**Fix.**
- A chart that a layout adds is a copy of the active chart: its indicators (settings, colours, on / off), chart type,
  scale and symbol. Only its timeframe comes from the layout's sequence (H4, H1, M15, ...), as today.
- Hidden charts' configs no longer come back. Their drawings are kept anyway, because drawings are saved per symbol.
- A new Sync switch, **Indicators & chart type**, default ON (Q1): a change on one chart applies to every chart in the
  window. With it off, the indicator dialog offers "this chart" or "all charts".
- The triads copy the active chart too, and `paintMax()` runs after every layout change.

**Test.** A page test in headless Edge:
- Add RSI 14 and Heikin Ashi on a 1-chart layout, switch to 4 charts: every chart has both.
- Go 4 → 1, change something, go back to 4: nothing old comes back.
- Run it on today's code first: it must fail.

### B2. The magnet while drawing (request 7)

**What you see.** With a drawing tool armed, the crosshair moves freely, then the point lands somewhere else. With
many bars loaded, it lags.

**Cause: two magnets that disagree.**
1. The crosshair's soft magnet (`app.js` line 676, `MAGNET_PX = 20`) switches OFF while a tool is armed
   (`!this.dm.tool()`). Meanwhile the drawing library snaps the point with its own fixed **50-pixel** reach (`Nr = 50`
   in `lightweight-charts-drawing-0.11.2`). So the crosshair shows one place and the point lands up to 50 px away, and
   the magnet's toast promises 20 px.
2. Before the first click, the library draws nothing, so you cannot see where the first point will land.
3. On every mouse move, the library finds the bar under the mouse by scanning every bar (`barAt`, linear): 100,000
   steps per move when 100,000 bars are loaded.
4. On Heikin Ashi, the magnet snaps to the HA candle, whose prices are not real prices.

**Fix: one snap rule for both.** It snaps to the nearest open, high, low or close of the bar under the mouse: within
the reach (weak) or always (strong). Holding Ctrl flips the magnet while you hold it, as in TradingView.
- The library gets ChartLab's own bar lookup (`magnetSource`, a binary search: about 17 steps for 100,000 bars). The
  lookup answers only within ChartLab's reach, so the library's fixed 50 px no longer applies.
- While a tool is armed or a handle is dragged, the crosshair sits exactly on the snapped point. A small dot marks the
  price it will use, before the first click too.
- The reach is one setting (default 20 px, Settings → Magnet).
- Heikin Ashi and line charts snap to the real BID open / high / low / close (Q6).

**Test.** A page test:
- Arm the trend line, move 10 px above a known bar's high and click. The anchor must equal the high and the bar's time
  exactly, and the crosshair's price label must show that price.
- 30 px away, in weak mode: no snap.
- Today's code must fail the "crosshair = anchor" check.
- Timing: a mouse move with 100,000 bars loaded is handled in under 1 ms.

### B3. The crosshair disappears over a drawing (request 8)

**Cause.** The drawing library paints every drawing in the chart's TOP layer (`zOrder: "top"`). lightweight-charts
5.3 paints the crosshair BEFORE the top layer (`Ya()` puts it first). So a filled rectangle covers the crosshair lines.
ChartLab's own overlay does the same with its level lines and alert shapes.

**Fix.**
- Drawings go to the BOTTOM layer (behind the candles, your default) or the NORMAL layer (in front of the candles),
  never above the crosshair (§4.3).
- ChartLab's overlay lines move to NORMAL.
- You can still select a drawing under the candles: its hit test keeps priority.
- The change is made on the library's object at start-up, with no edit to the vendored file. A test fails if a library
  update renames that object.

**Test.** A screenshot pixel probe: inside a filled rectangle, the pixel on the crosshair line must have the crosshair's
colour. It fails with today's layer order.

### B4. The TradingView logo (request 14)

**Cause.** lightweight-charts shows its attribution logo by default: `layout.attributionLogo` is true in both 5.3.0
(the workstation) and 4.2.0 (the static pages).

**Fix.**
- Set `attributionLogo: false` in the workstation and in both static viewers.
- The library's licence asks for its NOTICE attribution and a link to tradingview.com where users can see them. The
  logo was one way to do that. The credit moves to Help → About and to the static pages' footer.
- Vendor the NOTICE file next to the library.

## 3. Code review (request 1)

### 3.1 Verdict

The data side is careful and should stay as it is:
- one clock rule, clean years only, M1 verification, strict loading;
- arming for alerts, atomic saves with revisions;
- secrets kept off the page;
- 277 tests.

The weak spots are speed and size, not correctness:
- the page redoes whole charts for small changes (a new minute, a replay step);
- the server answers over HTTP/1.0 with JSON, and the page polls it;
- `app.js` is one 2,563-line function;
- some lists are hard-coded where the new features need data: 9 symbols in `pricedata.py`, the quick TFs.

### 3.2 What costs speed (fixed in Phase 2)

| where | finding | fix | gain |
|---|---|---|---|
| `app.js` `rebuildInds()` | On every data change, every indicator series is removed, re-created and recomputed over ALL bars: each live minute (`liveApply` → `setData`), each replay step, each page of history. | Keep each indicator's running state. A new bar computes only the tail and `update()`s it. A full rebuild happens only when settings or old bars change. | One live minute on 4 charts costs O(indicators) instead of O(bars × indicators). |
| `app.js` live and replay | A completed live bar re-sends every bar (`setData`). A replay step rebuilds every bar (`refreshBars`). The forming bar's indicators do not move intrabar. | `series.update()` for the new bar and the forming bar. Indicators follow the forming bar. | Smooth live charts; replay at speed. |
| `core.js` `wma`, `stdev`, `highest`, `lowest` | A loop over the window for every bar: O(n·k). | Running sums (Welford for stdev), a monotonic queue for highest / lowest: O(n). | Bollinger 20 or Donchian 20: about 20× less work. |
| drawing library `barAt` | A linear scan on every mouse move. | A binary search (B2). | No lag while drawing. |
| `server.py` | `BaseHTTPRequestHandler` speaks HTTP/1.0 (`protocol_version` unset), so every request opens a new TCP connection: the 1 s live poll, the 5 s quotes, every page of bars, in every window. | `protocol_version = "HTTP/1.1"`. Every response already sends Content-Length, so keep-alive is safe. | Fewer connections, lower latency. |
| page polling | Each window polls `/api/live` every 1 s and `/api/quotes` every 5 s. | One Server-Sent Events stream (stdlib) carries live bars, quotes, alert events and terminal state. Polling stays as the fallback. | Instant updates, no idle requests. |
| `feeds.py` first open | *Measured*: the first 3,000 EURUSD M1 bars took **2.1 s** (the whole M1 file read, converted to UTC and checked). Once cached, 100,000 bars took 12 ms. | A converted cache file per symbol and TF, keyed by the parquet's (mtime, size), rebuilt after priceData refreshes. | A symbol's first chart opens several times faster. |
| `server.py` / `feeds.py` bars | *Measured*: 100,000 M1 bars = **4.76 MB of JSON, 152 ms** to encode. gzip makes it 0.92 MB but costs 126 ms more, which is not worth it on the same machine. | Answer with binary typed arrays (prices as integers in the symbol's digits). | About 1 ms to encode instead of 152 ms; about half the bytes; the page reads them without parsing text. |
| `feeds.py` M1 cache | The server-clock M1 is cached for one symbol at a time (`_m1_server`), so a layout of different symbols on built TFs reloads M1 again and again. | An LRU of several symbols, inside the existing 1.5 GB budget. | No reload thrash. |
| `pricedata.py` | `SYMBOLS` lists 9 of priceData's 33 symbols. For any other symbol, each `parquet_path()` re-parses the **523 KB manifest (4.3 ms, measured)**, and `complete_until()` calls it 8× per load. The error text names only the 9. | Take priceData's own symbol list; cache the manifest by (mtime, size). | |
| `pricedata.py` `live_extension()` | A built TF re-reads clean M1 from parquet on every live change. | Reuse the feed's M1 cache. | |
| `feeds.py` `quotes()` | Computes every symbol's quote on each call. | Compute only the symbols the page asks for (the watchlist). | |
| `chart.py` `encode_block()` | Converts the static pages' prices one by one in Python (`_scaled_ints`, `struct.pack(*values)`). | numpy, in one call per column. | Much faster for pages of up to 300,000 bars per TF. |

### 3.3 Maintainability

- `app.js` is 2,563 lines in one closure with shared globals (`S`, `cells`, `R`, `PR`, `OFF`).
  - Move the code into plain ES modules by concern: grid and cells, top bar and menus, drawings, watchlist, alerts,
    replay, practice, live, saving.
  - Do it gradually: each phase moves the code it touches. No build step; `window.WS` stays for the tests.
- Lists are repainted as whole HTML, with new `onclick`s on every paint: the watchlist every 5 s, the alerts list. Use
  event delegation on the list and update only the rows that changed.
- `alerts.py`:
  - `update()` accepts channels, repeat, cooldown, expiry and label without the checks `create()` makes. Use one
    validator for both; the edit dialog needs it.
  - `store.config()` re-reads `config.json` from disk every second in live mode (`_interval()`) and on every fire.
    Cache it by mtime.
  - `events.jsonl` grows without limit. Rotate it.
  - `check()` holds the store lock while it reads frames, so a slow first load blocks the alert API. Read frames outside
    the lock.
- The FTMO terminal's path is written in two places (`scripts/ChartLab.ps1` and priceData `live.TERMINAL`). Read it from
  priceData.
- `chart.validate()` checks time order in a Python loop (`chart.py` line 598). A numpy one-liner does the same.

### 3.4 Already right (keep)

- The server listens on localhost only, with Host / Origin checks.
- Workspace writes are atomic, with revisions (409 on a stale save).
- Secrets never reach the page.
- The browser keeps a backup of unsaved work.
- The alert engine arms new alerts and marks late fires LATE.
- The priceData-only rule is enforced in code.
- The static pipeline uses a compact encoding.
- The legacy demo (`engine.py`, `strategies.py`, `metrics.py`, `data.py`, `dukascopy.py`, `config.py`) is left alone: a
  demo, never quoted.

### 3.5 Test gaps

No test covers:
- a layout change after changed indicators;
- the magnet with a tool armed;
- the crosshair over a drawing;
- a speed budget.

Each fix in this plan adds its test, written to fail on today's code first.

## 4. Features

### 4.1 Watchlist from FTMO's symbols, download through priceData, live only for the watchlist (requests 3, 4)

**What you get**
- The Watchlist tab shows YOUR list, not all of priceData.
- "+" opens a symbol search: type to filter, grouped by FTMO's own folders (Forex, Metals, Indices, Energies, Crypto,
  Stocks, ...), with recent picks first.
- Remove a symbol with the row's ✕, the Delete key or right-click.
- Drag to reorder. Sections ("Majors", "Metals", ...). Several named lists.
- ↑ / ↓ walk the list and switch the active chart, as in TradingView.
- Columns: last, change, change %; also the live spread in live mode.
- Each row shows its state:
  - ● live;
  - ○ not live;
  - ⬇ being added to priceData, with progress;
  - ⚠ not in priceData.
- Picking a symbol priceData does not have shows a card: "XYZ is not in priceData yet. Add to priceData (about 8 min;
  needs the FTMO terminal closed)". There is no preview from another source: FTMO prices come from priceData only.

**priceData side.** These steps happen in priceData's repo, under its rules and tests. ChartLab only reads and asks.

| step | what | why |
|---|---|---|
| P-1 catalogue | The live layer writes `data/live/catalog.json` at each attach: the terminal's `symbols_get()` (name, description, FTMO folder, digits, point, contract size, currencies, trade mode) and each symbol's priceData name (`US30` ↔ `US30.cash`). | "The list comes from FTMO": the running terminal knows every symbol it offers, and no extra terminal session is needed. |
| P-2 symbol registry | One file that `SYMBOLS`, `BROKER_SYMBOL`, the dump script's `$brokerOf`, `ASSET_CLASS` and `FRESHNESS_GROUPS` all read, instead of five hand-kept lists. | Adding a symbol becomes a data change, not five code edits. |
| P-3 `scripts/add_symbol.py` | README "Add a New Symbol", end to end (detail below). | The procedure exists and is proven (EURGBP, US30, GER40, the 20 crosses). Automating it keeps every check. |
| P-4 costs | The tester's cost and spread probes run as the job's last step. Their numbers are PREPARED for review and adopted into `COST_MODELS` / `docs/COSTS.md` only after the review (the `ftmo-data` gauntlet). | Until then, ChartLab shows "no FTMO cost model yet" and quotes no cost. |
| P-5 live symbol set | `LiveSync.set_symbols(...)` at run time. An added symbol is opened, selected and caught up: settle, then repair from its last bar, so no hole is left. A removed symbol stops being polled; its live file stays. | Today the live layer syncs all 33 symbols every second. |

What P-3 does, in order:
1. It needs the FTMO terminal CLOSED. It never closes or kills one.
2. Spec probe.
3. Register the symbol (P-2).
4. Dump from 2019 to now (`run_dump_incremental.ps1`).
5. Run the audits as GATES: day and hour aggregates, spreads, sessions, bars per year, HTF vs M1. Any failure stops the
   job with the reason, and nothing reaches `data/clean`.
6. Build.
7. Verify in a second, fresh session.
8. Write the manifest and the quality report.

Each request has one status file: queued / waiting for the terminal to close / probing / dumping / verifying / built /
failed, with the reason.

**ChartLab side**
- `workspace/watchlists.json` holds the lists, sections and order. It is saved like the drawings (revision, browser
  backup).
- `GET /api/catalog` returns FTMO's symbols, which of them priceData holds, and their state.
- `POST /api/pricedata/add` writes the request through priceData's own function and never touches priceData's data.
  The watchlist shows the progress.
- The live set = the watchlist + the symbols on open charts + the symbols with active alerts (Q2). Otherwise an alert
  on a symbol you took off the list would go deaf. ChartLab sends the set to priceData whenever it changes.
- `pricedata.SYMBOLS` comes from priceData's registry.

**Edge cases**
- **The job and your terminal.** While a download waits or runs, the page's "Open FTMO terminal" button and the
  terminal-closed popup say "priceData is adding XYZ: keep the terminal closed until it finishes". Today both would ask
  you to reopen it.
- **Broker names with a suffix** (`.cash`).
- **A symbol FTMO stops offering:** kept, marked "no longer offered".
- **Asset classes without audit rules yet:** weekend symbols (BTC), index sessions, stocks (overnight gaps). The job
  refuses an asset class that priceData has no audit rules for, and says so.
- **A failed gate** leaves nothing behind but its report.

### 4.2 Timeframes: 3M, 6M, 1Y, 2Y, 3Y, custom, favourites (requests 5, 13)

Yes, it is cheap. Every one of these is built from bars priceData already has, in milliseconds, on the FTMO server
clock. The anchors are FIXED: paging in history or showing pre-clean years never moves a boundary.

| timeframe | id | built from | bars start at |
|---|---|---|---|
| 3 months | MN3 | MN | Jan, Apr, Jul, Oct 1st |
| 6 months | MN6 | MN | Jan and Jul 1st |
| 1 year | Y1 | MN | Jan 1st |
| 2 years | Y2 | MN | Jan 1st of even years (2022, 2024, 2026) |
| 3 years | Y3 | MN | Jan 1st of years divisible by 3 (2022–24, 2025–27) |
| N months (2, 4, 5, ...) | MN2, ... | MN | months counted from year 0, which is calendar-aligned when N divides 12 |
| N weeks | W2, ... | W1 | weeks counted from a fixed Sunday (FTMO's W1 opens on Sunday) |
| N days | D2, ... | D1 | N trading days counted from a fixed Monday (BTC: calendar days) |
| N minutes / hours (7m, 45m, 90m, 5h, ...) | M7, H5, ... | M1 | each server midnight; a period that does not divide the day gets a shorter last bar, and its tooltip says so |

- The forming bar comes from the live layer, as today. Replay and close-alerts use the same bins.
- Seconds are not possible: M1 is the finest bar.
- **Honest limit:** clean data starts 2022-01. So Y1 shows 5 candles (2022–2026, the last one forming), Y2 shows 3 and
  Y3 shows 2. Pre-clean years add one or two for context (FX only). Good for yearly levels, not for patterns.

**Typing and searching.**
- The TF menu gets a search box. As in TradingView, typing a number on the chart opens it.
- It reads `90` = 90 minutes, `4h`, `2d`, `3w`, `3mn` or `3 months`, `1y`, and the MT5 names (`M15`, `H4`, `MN3`).
- The list shows every reading as you type: `3` → 3 minutes, 3 hours, 3 days, 3 weeks, 3 months, 3 years. Enter takes
  the first.
- A custom TF you use once stays in a "recent" group.

**Favourites.**
- A ☆ beside every TF, in the menu and in the search.
- The starred TFs make up the top bar. Default: today's M1 M5 M15 M30 H1 H4 D1 W1.
- Saved in `layout.json` and shared by every window.

### 4.3 Layer order: price in front, drawings behind (request 9)

- Settings → Chart → **Layer order**:
  - "Price in front of drawings" (default) or "Drawings in front of price";
  - "Indicator lines in front of the price" or "behind the price".
- Per drawing, right-click → Visual order: bring to front, send to back, forward, backward (among drawings).
- The crosshair is always on top (B3). Session boxes stay behind everything.
- Built on lightweight-charts' three layers (bottom / normal / top) and the drawing library's `reorder`.

### 4.4 Alerts (request 10)

**Today:**
- price alerts on a level, a trend line or a rectangle: cross, cross up, cross down, above, below, enter, exit, close
  above / below on a TF;
- triggered intrabar on a touch, or on the bar close; once, or every N minutes; an expiry;
- channels: app, Telegram, e-mail, webhook (JSON, Discord, Slack, ntfy);
- an alert follows its drawing; live-feed health messages; LATE marking;
- the UI: a create dialog, a list with pause / resume / delete, "fired this session", and the right-click "Add alert at
  price" and "Alert on the selected drawing".

**A. Alert manager (first)**
- Edit an alert in the create dialog, filled in. A changed condition or geometry re-arms it.
- Clone; pause or resume all; delete the triggered ones.
- Search, filter (active, paused, triggered, expired, error; by symbol), sort (newest, name, last fired, distance).
- The list shows the live distance to the trigger ("12.4 pips away").
- A Log tab with every fired alert from `events.jsonl` (not only this session): each channel's result (sent, or failed
  with the reason), a filter, re-send.
- On the chart:
  - every alert shows as a dashed line or zone, with a bell on the price axis;
  - drag it to move the alert (it re-arms); right-click to edit, pause or delete;
  - a "+" on the price axis at the crosshair (add an alert or a horizontal line), and Alt+A at the crosshair price, as
    in TradingView.
- Messages take placeholders, TradingView style: `{{symbol}} {{tf}} {{price}} {{level}} {{time}} {{name}}`, in the text
  and in the webhook body. Presets save a message and its channels.
- Sound: a choice of sounds, "repeat until dismissed". A toast with "Show on chart".

**B. New conditions.** These live in the Python engine. Its indicator maths is checked against `core.js` on the same
bars, so the page and the engine cannot disagree.
- Price crossing an indicator line (EMA, SMA, a Bollinger band, ...), an indicator crossing a value (RSI > 70), or two
  lines crossing (EMA 20 × EMA 50), on a chosen TF.
- Moving up or down by X pips or X % within N bars or minutes.
- Rectangle: inside or outside, within the rectangle's own time span.
- Fib: a chosen level touched.
- Long / short position drawing: entry touched, stop hit, target hit.
- At a time (e.g. the London open, a news time): a reminder.
- Multi-condition: up to 3 conditions together, as TradingView's multi-condition alerts.
- Watchlist alert: one rule over every symbol of a list ("breaks yesterday's high", "touches the weekly open"), using
  the previous-period levels ChartLab already draws.
- Schedule: only during chosen sessions or hours, and quiet hours for Telegram and e-mail (the app still logs).

**C. Delivery**
- Unsent messages survive a restart (the outbox is saved to disk). Retries back off. A burst of fires becomes one digest
  (Telegram's rate limits).
- Telegram messages get a link that opens the chart at the bar (`http://127.0.0.1:8765/?symbol=...&tf=...&t=...`), and
  optionally a chart snapshot when a page is open.
- An "alerts engine stopped" message, and an optional daily heartbeat ("ChartLab alive, N alerts active").

### 4.5 Focus mode (request 11)

- A **Focus** button at the right of the top bar, and Shift+F. Esc or the button leaves Focus.
- Shown: the charts edge to edge with their legends, and the favourite tools bar (floating). A thin strip appears when
  the mouse touches the top edge: symbol, favourite TFs, layout, Focus off.
- Hidden: the top bar, the left tool strip, the side panel, the status footer, and the replay bar unless replay is on.
- A setting turns on browser full screen as well.
- Alerts still pop up. Each window remembers its Focus state.

### 4.6 Setups: where a system puts them (request 12)

Today: `workspace/setups/*.json` (`{clock, symbol, timeframe, rows}`), the Setups tab, `/api/setups`, paste.

**The guideline** goes in a new `docs/SETUPS_GUIDE.md`. The global notes (ChartLab section), `docs/AI_INTEGRATION.md`
and each system's `CLAUDE.md` (engulfingCore first) point to it.
- **Where:** `C:\personalCode\tradingProjects\chartlab\workspace\setups\<system>\<YYYY-MM-DD>_<study>.json`.
  - One folder per system (`engulfingCore`, `msnr`, ...), one file per run.
  - A system keeps its own outputs wherever it likes; this folder is the one place ChartLab reads.
  - The workspace is git-ignored: never commit it.
- **What:** one JSON document.
  - `meta`: `system`, `study`, `commit`, `generated_at` (UTC), `data_end` (the last priceData bar used), `notes`;
  - `clock` (required): `ftmo`, `utc` or `myt`;
  - `symbol` and `timeframe`;
  - `rows`, exactly as `setups.setups_from_rows` takes them: dir, entry_time, entry_price, stop, target, zone, label,
    id, exit_time, exit_price, net, net_unit, reason.
- **How:** `from chartlab import setups_io; setups_io.publish(system=..., study=..., rows=..., clock="ftmo", symbol=...,
  timeframe=..., meta=...)`.
  - It makes the same checks as the page, and refuses a bad row by name.
  - It writes atomically, so a half-written file never shows.
  - CLI twin: `python run.py publish-setups ...`.
- **In ChartLab:**
  - the Setups tab groups by system, then study, then symbol;
  - a new or rewritten file appears without a reload;
  - filter by side, result and date; step through with ↑ / ↓;
  - each setup opens on its symbol and TF, with its zone, entry, SL, TP and exit;
  - your review marks and notes are kept beside the file (`<file>.review.json`), so a re-run of the system does not
    erase them.
- A page is a picture, not evidence (unchanged).

### 4.7 More from TradingView (suggested)

Already there: undo / redo, locking, the object list, the long / short position tools, the fib, pattern and Gann tools,
crosshair and time sync across windows, a right-click menu (alert, horizontal line, copy price, reset, screenshot,
settings), sessions and period levels, replay, practice trades, screenshots, desktop notifications.

| suggestion | what | size |
|---|---|---|
| symbol search on typing | Start typing on a chart and the symbol search opens (categories, recent). | S |
| a number = a TF | Typing `15` or `4h` opens the TF box (§4.2). | S |
| date-range bar | 1D 5D 1M 3M 6M YTD 1Y All under each chart: sets a range and a fitting TF. | S |
| countdown to bar close | On the price label, in live mode. | S |
| data window | Open / high / low / close and every indicator under the cursor, in the side panel. | S |
| magnet on indicators | The magnet also snaps to indicator lines (TradingView added this). | S |
| copy / paste / clone drawings | Ctrl+C / Ctrl+V, Ctrl+drag. | S |
| scale | Invert; an "A" auto-fit button; lock the price-to-bar ratio. | S |
| keyboard sheet | Every key in Help, searchable. | S |
| drawing templates | Save a tool's style; set a default style per tool. | M |
| indicator templates | Save an indicator set; apply it to one chart or all. | M |
| compare a symbol | Overlay a second symbol on a percent scale. | M |

## 5. Phases

Each phase ends tested and documented (README, CHANGELOG, WORKSTATION_PLAN §11, NEXT-SESSION.md), and committed on its
own feature branch with a pull request.

| phase | contents | repo | size | release |
|---|---|---|---|---|
| 1 Fixes | B1–B4, layer order (§4.3) | ChartLab | M | v0.8.1 |
| 2 Speed | §3.2: incremental indicators, live and replay updates, O(n) indicators, keep-alive, binary bars, frame cache, push stream | ChartLab | L | v0.9.0 |
| 3 Desk | Focus, favourite TFs, new and custom TFs, symbol search on typing, date-range bar, countdown, data window | ChartLab | L | v0.9.0 |
| 4 Watchlist | P-1 catalogue, P-5 live set; the watchlist UI and its store | priceData + ChartLab | L | v0.10.0 |
| 5 Add a symbol | P-2 registry, P-3 job, P-4 costs; the "Add to priceData" button | priceData first, then ChartLab | L | v0.10.0 |
| 6 Alerts | A, then B, then C | ChartLab | L | v0.11.0 |
| 7 Setups | the guideline, `setups_io`, the Setups tab, the pointers | ChartLab + the notes | M | v0.11.0 |

The `app.js` split happens inside these phases (each phase moves what it touches), not as a separate rewrite. The order
can change: say which matters most.

**Files each phase touches**
1. `app.js` (`buildGrid`, `triad`, `layoutMenu`, `onCrosshair`, `makeSeries`, `chartLook`, the overlay, settings, help),
   `ws.css`, `viewer.html`, `review_viewer.html`, a NOTICE file in `lib/`, page tests.
2. `app.js` (`rebuildInds`, `liveApply`, `replayStep`, `setData`), `core.js` (the rolling functions, incremental
   helpers), `server.py` (HTTP/1.1, the stream, binary bars), `feeds.py` (frame cache, M1 LRU, quotes), `pricedata.py`
   (symbol list, manifest cache, `live_extension`), `chart.py` (`encode_block`), tests.
3. New page modules (focus, TF search, favourites, date range, countdown, data window), `index.html`, `ws.css`;
   `feeds.py` and `pricedata.py` (one TF builder instead of the fixed built list), `alerts.py` (close TFs),
   `server.py` (`/api/bins`), tests.
4. priceData: `price_data/live.py` (catalogue, `set_symbols`), its tests and `docs/LIVE.md`. ChartLab: `server.py`
   (`/api/catalog`, `/api/watchlists`, the live set), the watchlist module, tests.
5. priceData: the symbol registry, `scripts/add_symbol.py`, `run_dump_incremental.ps1`, `quality.py` and
   `update_data.py` reading the registry, `tests/test_symbols.py`, README, docs. ChartLab: `server.py`
   (`/api/pricedata/add`), `terminal.py` and `scripts/ChartLab.ps1` (the "keep it closed" text during a job), the page.
6. `alerts.py`, the alert routes in `server.py` (edit, log, presets), the alerts module, the Python ↔ `core.js`
   indicator parity tests, `tests/test_alerts.py`.
7. New `setups_io.py`, `cli.py` (`publish-setups`), `server.py` (setups grouped, folder watch), the setups module,
   `docs/SETUPS_GUIDE.md`, `docs/AI_INTEGRATION.md`, the pointer lines in the global notes and engulfingCore's
   `CLAUDE.md`.

## 6. How it is tested

- Every bug fix starts with a test that FAILS on today's code (the planted control), then passes.
- Page tests run in headless Edge (`tests/cdp.py`) on port 8799 with a scratch workspace, never on the owner's port
  8765 or workspace. Tests never send a real message.
- New timeframes:
  - compared with a hand-built reference on real priceData bars (open, high, low, close, volume);
  - anchors cut-tested: cut the data at a random minute, and every bin closed before the cut must be identical;
  - the forming bar, replay bins and close-alerts checked on each new TF.
- Speed: numbers before and after for a mouse move with 100,000 bars, one live minute on a 4-chart layout, bytes and ms
  per page of bars, requests per minute per window.
- priceData:
  - its own tests and the gauntlet;
  - the add-symbol job run once on a real new symbol with you there (terminal closed);
  - a planted bad dump (a fabricated whole-day bar) must be stopped by the gate.
- Alerts: the new conditions get planted controls (arming, no touch before creation). The indicator maths must be equal
  in Python and `core.js` on the same bars.
- The full suite (277) stays green.

## 7. Questions (the default is what happens if you say "go")

| # | question | default |
|---|---|---|
| Q1 | After a layout change, should every chart keep the SAME indicators (Sync → Indicators on), or should only new charts copy the active one? | New charts copy the active one, and Sync → Indicators is ON (you can switch it off). |
| Q2 | Live data for the watchlist only, or for the watchlist + open charts + symbols with active alerts? | The union, so an alert never goes deaf. |
| Q3 | Adding a symbol needs the FTMO terminal closed, about 8 min per symbol. Run queued additions as soon as you close it, or only with the morning refresh? | As soon as you close it. ChartLab tells you; it never closes the terminal. |
| Q4 | The symbol list: everything FTMO offers (incl. stock CFDs), or only FX, metals, indices, energies and crypto? | Everything, grouped by FTMO's folders. |
| Q5 | 2Y bars on even years, 3Y bars on years divisible by 3? | Yes. |
| Q6 | Magnet on Heikin Ashi: the real BID prices or the HA candle? | The real BID prices. |
| Q7 | Layer order: one setting for all charts, or per chart? | One setting. |
| Q8 | Alerts group B: which first? | Indicator, % move, time and watchlist alerts. |
| Q9 | Setups inbox in `chartlab\workspace\setups\<system>\`, with a pointer line in the global notes and in each system's `CLAUDE.md`? | Yes. |
| Q10 | Focus on Shift+F; browser full screen too? | Shift+F; full screen off. |

## 8. Rules kept

- FTMO bars and costs come from priceData only. Live and pre-clean bars are for display and alerts only, never a tested
  or quoted number. No other source previews a symbol priceData lacks.
- The live reader lives in priceData only. ChartLab never starts, closes or kills the FTMO terminal unasked.
- The owner's `PROJECT_SUMMARY.md`, `temp.txt` and `workspace/` are never committed or edited.
- The plan is approved before any code. Work goes on feature branches with pull requests. `NEXT-SESSION.md` stays
  current.

## 9. Sources (TradingView behaviour referred to)

- Custom intervals and favourite intervals:
  https://www.tradingview.com/support/solutions/43000543883-custom-chart-intervals-personalizing-your-analysis/
- Magnet modes (weak / strong; holding Ctrl turns the magnet off): https://in.tradingview.com/support/solutions/43000722509
- Magnet snapping to indicators: https://tradingview.com/blog/en/magnet-snaps-to-indicators-instantly-50979
- Multi-condition alerts: https://www.tradingview.com/blog/en/multi-condition-alerts-54525
- Watchlist alerts and notification schedules (a secondary source): https://chartwisehub.com/tradingview-q3-2026-updates/
- Libraries, checked on npm on 2026-12-07: the vendored lightweight-charts 5.3.0 and lightweight-charts-drawing 0.11.2
  are the latest versions. Neither offers an option for the drawing layer or the magnet reach, hence the start-up
  changes in B2 and B3.

## 10. Progress and results

Owner, 2026-12-07, after Phase 1: "proceed to complete everything just make sure do tests and check code efficiency
and time taken to execute the program and its speed and data integrity and everything is proper". One branch and
pull request per phase, stacked; each version below is one phase.

| phase | version | branch | state |
|---|---|---|---|
| 1 fixes B1-B4, layer order | 0.8.1 | `round5-phase1` | done, PR #7 |
| 2 speed | 0.9.0 | `round5-phase2` | done, PR #8 |
| 3 desk | 0.10.0 | `round5-phase3` | done, PR #9 |
| 4 watchlist + live set | 0.11.0 | `round5-phase4` | done, PR #10 (priceData PR #3) |
| 5 add a symbol through priceData | 0.12.0 | `round5-phase5` | done, PR #11 (priceData PR #4); first real addition: US100, 2026-12-09 |
| 6 alerts | 0.13.0 | `round5-phase6` | done, PR #12 |
| 7 setups guideline | 0.14.0 | `round5-phase7` | done, PR #13 |

PRs #7 to #10 (and priceData #3) were merged into `main` / `master` on 2026-12-07; each phase from 5 on branches from
`main` once the previous one is merged.

Versions: each phase is its own pull request, so each gets its own minor version (§5's column was written before
that): Phase 4 = 0.11.0, 5 = 0.12.0, 6 = 0.13.0, 7 = 0.14.0.

### Phase 2: measured (`python tests/bench_round5.py`)

| measured on this PC, 2026-12-07 | before (v0.8.1) | after (v0.9.0) |
|---|---|---|
| first chart of a symbol, EURUSD M1 (new server, empty cache) | 2,202 ms | 646 ms |
| the same once its converted frame is in the disk cache | — | 64 ms |
| first chart of a built timeframe, EURUSD H2 (empty cache / cached) | 1,700 ms | 501 ms / 10 ms |
| a symbol-name check (`parquet_path`) for one of the 24 symbols outside the old list | 4.0 ms | 0.03 ms |
| the watchlist's `quotes()` for all 33 symbols, warm | 107 ms | 1.8 ms |
| 200 small requests from one client | 223 ms (a new connection each) | 86 ms (keep-alive) |
| 100,000 M1 bars over HTTP | 162 ms, 4.76 MB JSON | 9 ms, 4.80 MB binary |
| a completed live bar on a 3,000-bar chart (EMA, BB, RSI) | 11 ms | 1.4 ms |
| a completed live bar on a 100,000-bar chart | 411 ms | 39 ms |
| the forming bar ticking, 100,000 bars | 1.8 ms (indicators did not follow it) | 15 ms (they do) |
| core.js on 100,000 bars: WMA 20 / Donchian 20 / RSI 14 | 4.7 / 14.3 / 6.8 ms | 2.2 / 9.2 / 2.8 ms |
| a static page's encoding, 300,000 bars | 1,301 ms | 450 ms |

Not built: the push stream (§3.2). With keep-alive a poll costs about 0.4 ms. The live layer syncs once a second
anyway.

### Phase 3: the desk (v0.10.0)

Built as planned in §4.2, §4.5 and §4.7 (the five S items), with these differences:
- the date-range bar is in the status bar and acts on the active chart (as TradingView's bottom bar does);
- the countdown is on the price axis of every live chart and also in the status bar;
- symbol categories wait for Phase 4's catalogue;
- the honest limit of §4.2, measured: without `--live`, Y1 shows the 4 complete years (2022-2025), Y2 2 and Y3 1;
  with `--live` the forming bar is added, folded from its whole M1;
- found on the way and fixed: the page read MN3 as 60 seconds; the favourite tools bar opened on the legend; a
  replayed bar longer than the replay buffer (MN3, Y1) would have been truncated, so `/api/bins` now sends its head.

| measured on this PC, 2026-12-07 (`python tests/bench_round5.py timeframes`) | time |
|---|---|
| fold EURUSD M1 (1,817,268 rows) to H2: MT5's `aggregate_m1` / the new `timeframes.build` (the same bars) | 203 / 189 ms |
| fold M1 to M7 / D1 to D2 / MN to MN3 | 246 / 3.0 / 4.5 ms |
| first open of EURUSD MN3 / Y1 / D2 / W2 (fresh feed, empty disk cache) | 146 / 77 / 99 / 63 ms |
| first open of EURUSD H5 / M7 (built from M1, which is read first) | 336 / 346 ms |
| the same from the disk cache, new feed: MN3 (with the catalogue read) / M7 | 70 / 18.5 ms |
| replay bins MN3 + Y1 for 40 days of M1, with the heads / the heads alone | 28 / 0.6 ms |
| Phase 2's figures re-run (cold M1 open, built H2, quotes, keep-alive, binary bars, core.js) | unchanged (within noise) |

### Phase 4: the watchlist and the live set (v0.11.0)

Built as planned in §4.1, ChartLab side and priceData's P-1 (catalogue) and P-5 (`set_symbols`; priceData PR #3).
P-2 to P-4 (adding a symbol to priceData) are Phase 5. Differences:
- the first list is the owner's 13 core symbols in sections, so the live layer syncs 13 symbols, not 33, until the
  list grows;
- "open charts" = the charts that ask `/api/live` (every chart following the newest bar does, every second, in every
  window); a symbol stays live 2 minutes after its last ask, so switching back and forth does not re-probe it;
- several lists: the ACTIVE list is the one that goes live;
- a symbol priceData lacks gets the card (no chart, no preview); its "Add to priceData" button comes with Phase 5;
- on a save conflict (two windows), the other window's version wins and is shown, with a warning.

| measured on this PC, 2026-12-07 (`python tests/bench_round5.py watch`) | time |
|---|---|
| the live layer's sync step (priceData's fake terminal), 33 symbols as before / the 13 of the default list / 2 | 142 / 56 / 9.5 ms |
| `set_symbols`: add a symbol while running (open, probe 1,440 minutes) and remove it | 13.7 ms |
| the watchlist store: a read (cached; the keeper reads it every 2 s) / a save (check + atomic write) | 0.03 / 1.9 ms |
| the catalogue view at FTMO's size (1,200 symbols) | 3.2 ms |
| the keeper's check when nothing changes (every 2 s) | 0.04 ms |
| `quotes()` for the 13 of the default list / for all 33 (the old watchlist), warm | 0.6 / 2.0 ms |

### Phase 5: adding a symbol through priceData (v0.12.0)

Built as planned in §4.1 (P-2 registry, P-3 job, P-4 costs, and the ChartLab side), with these differences:
- the job's priceData side is larger than §4.1's list: the dump goes into a STAGING root and is promoted only when every
  gate has passed (§4.1 step 3 "register" moved after the gates); the second session runs `update_data.py --symbols`
  inside the job's lock; a failure after the promotion rolls everything back (priceData `docs/ADD_SYMBOL.md`);
- one maintenance lock (priceData `price_data/jobs.py`) for the add job and `update_data.py`: the 06:30 refresh waits
  up to 90 minutes for an addition; the live layer PAUSES while a job runs (it saw the job's own terminal sessions
  and flipped `terminal_open`), and ChartLab shows the job's text;
- the card says "about 20 min" (`additions.ABOUT_MIN`), not §4.1's "about 8 min": two terminal sessions and two
  probes. A guess until the first real run;
- the classes the job adds by itself: fx (Forex / Exotics), metal, index_us (USD index CFDs), each only with its
  reference's sessions; crypto and the German index are refused with the reason (by hand, README);
- found on the way and fixed: `pricedata.package()` could hand a server thread the half-loaded package (control: the
  old look-up failed 8 of 8 rounds of an 8-thread race) and let a test's scratch copy take the real package's name
  (only `DEFAULT_ROOT` takes it now); the alerts' feed-down message asked to open the terminal during a job; two
  splice tests depended on the weekday of priceData's data end (the cut is now a Friday close).

Not run: a REAL addition. It needs the owner present with the FTMO terminal closed (§6); its timings go here then.

| measured on this PC, 2026-12-08 (`python tests/bench_round5.py add`) | time |
|---|---|
| `Additions.summary`, fresh (2 requests, the lock, the MT5 process list; every 3-5 s only while a request is active or the terminal is closed) | 16 ms |
| ... the MT5 process list alone (EnumProcesses; a Toolhelp snapshot measured the same) | 6.9 ms |
| `Additions.summary` / `busy_text`, cached 1 s | 0.001 / 0.002 ms |
| `jobs.current_job` (the paused live layer's look) | 0.25 ms |
| the catalogue view, 1,200 symbols, with the name map and the requests (Phase 4: 3.2 ms) | 3.9 ms |
| `registry.refresh`, nothing changed / `'EURSEK' in pricedata.SYMBOLS` | 0.025 / 0.035 ms |
| `pricedata.package()`, loaded | 0.001 ms |
| `feed.symbols()`, first / again (the manifest unchanged) | 120 / 0.05 ms |
| priceData's suite (138 tests, with the job end to end on a fake terminal) | 4 min 54 s |

### Phase 6: alerts (v0.13.0)

Built as planned in §4.4 (A manager, B conditions, C delivery), with these differences:
- the page's alert code moved out of `app.js` into its own module, `assets/workstation/alerts.js` (as `desk.js` and
  `watch.js`); `app.js` keeps thin hooks;
- the indicator maths for alerts is a Python port of `core.js` (`indicators.py`). A node test compares the two on the
  same real bars, line by line, so the engine and the chart cannot disagree;
- "within N bars" for moves is "within N minutes" (the engine walks M1);
- a watchlist alert keeps its state per symbol (armed, last fired, errors), and its symbols join the live set;
- multi-condition alerts are judged at one TF's bar close, all conditions on the same bar (TradingView's way);
- on the page, 3 or more alerts fired at once make one card, one sound and one desktop notification, as the server's
  digest. Found from the bench's catch-up pass, which made 10,697 fires at once; before, each one had its own sound and
  notification. Control in the test: 2 at once still give 2 cards and 2 sounds;
- found and fixed on the way: the engine read the wall clock inside a pass, so in a test a D1 bar closed by the clock
  was marked LATE. A pass now has one clock (`check(now)`). It also wrote each event and read the settings once per
  fire: one config read and one log append per pass took a catch-up of 4,434 fires from 3.0 s to 0.15 s.

Not built: the optional chart snapshot in Telegram messages (§4.4 C): the server would need a browser to draw one.

Checks (`tests/test_round5_alerts.py`, real priceData bars pinned at 2026-12-01):
- `indicators.py` = `core.js` through node on EURUSD H1, XAUUSD M15 and GBPJPY M1 (63 lines);
- the engine = an independent brute-force walk for every new condition. The reference computes the FTMO day and week
  from New York time with zoneinfo, not from `sources.py`;
- no look-ahead: the data cut at T gives the same fires up to T, at every fire's bar end, one minute before it and at
  server midnights (0 mismatches). Three planted leaks are each caught: an indicator one bar ahead, today's D1 high as
  "yesterday's", and a move window 5 minutes ahead;
- arming mid-bar and the D1 close by the clock, each against a planted control that fires early;
- delivery against a local fake endpoint (no real message), with a fake clock: backoff over a restart, give-up,
  digest, quiet hours, re-send, the stop and gap messages;
- the page in headless Edge: every kind made in the dialog, edit, search / sort / distance, bulk, drag, right-click,
  **+**, Alt+A, the card's Show on chart, the Log and Re-send, the link opening the chart at the bar, and a burst of
  six (one card, one sound; control: two at once give two). Screenshots
  were looked at; three faults found there were fixed (a label shown twice, a checkbox stretched across a row, the
  quiet-hours switch reading "no").

| measured on this PC, 2026-12-08 (`python tests/bench_round5.py alerts`, EURUSD and 6 symbols, real priceData bars) | time |
|---|---|
| one engine pass with 146 alerts and nothing new (100 levels, 20 zones, 16 indicator alerts on M15 to D1, the D1 / W1 / MN levels, a move, 2 watchlist alerts on 6 symbols, a reminder): every 15 s, every second live | 3.6 ms |
| the same pass cold, once per start (the frames read and the indicators computed first; frames are read outside the store lock) | 3.0 s |
| the distance snapshot (the page asks every 2 s live, 10 s otherwise) | 3.6 ms |
| a catch-up pass: 300 alerts over 2,000 M1 bars, 10,697 fires, each one logged (one append and one settings read per pass) | 664 ms |
| the Log over those 10,697 lines: the newest 100 / a page from the middle / a search with "failed only" | 0.07 / 0.49 / 9.4 ms |
| an alert edited (validated, saved atomically) | 3.0 ms |
| ChartLab's whole suite (400 tests, the page tests in headless Edge included) | 7 min 20 s |

### Phase 7: setups (v0.14.0)

Owner, 2026-12-09: "yes start phase 7". Built as §4.6 says, with these details:
- the file day is the **Malaysian** day of `meta.generated_at` (UTC). A run at 01:50 Malaysian time is filed under that
  day, not the UTC day before;
- the page module `assets/workstation/setups.js` (`app.js` keeps thin hooks: `showSetup`, `redrawSetup`, the keys);
- review marks are `good`, `bad`, `maybe`, plus a note per setup, saved with a revision. A stale write gets 409; the
  page then merges and writes again;
- the guideline `docs/SETUPS_GUIDE.md`. The global notes (ChartLab section), `docs/AI_INTEGRATION.md` and
  engulfingCore's `CLAUDE.md` point to it.

Found on the way (each with a test or a screenshot):
- drawing every row: 718 ms for 5,000 rows, 342 ms a filter. Now 200 at a time (51 / 36 ms);
- a failed review save would have retried at once in a loop. Now every 5 s with one message; a page test counts the
  requests (1 while the server is down);
- the screenshots at the panel's own width: wrapped dates, cut filter labels, a long study name scrolling sideways.

Found in a review pass before the PR (each with a test):
- an open trade's pandas `NaT` was written as the text "NaT" and refused; NaT and `pd.NA` are now null;
- Windows device names (`CON`, `NUL`) and names ending in a dot were accepted; now refused;
- a non-numeric review `base` gave a 500 (now 400);
- two threads publishing one study shared a temp-file name (now one per thread; 2 x 25 publishes at once land whole);
- a damaged rewrite of the open file was read again at every poll, with a message each time. Now a file that is
  itself bad (a 4xx answer) is read once per version; a failure that may pass (no answer, a 5xx) is tried once more
  15 s later. The page test fails on the old rule (a planted control);
- **publishing 5,000 rows with FTMO server-time strings took 10.9 s.** The benchmark had timed only UTC epochs. Every
  time went through pandas one at a time, and every GET of such a file paid the same again. `sources.to_utc_epoch`
  now reads the common inputs without pandas: 5,000 FTMO strings take 18 ms (2,700 before), the publish 190 ms, its
  GET 152 ms. It equals `ftmo_server_to_utc` (the rule checked against Dukascopy) on every 15-minute label 2019-2027
  and every minute of the four days around each switch, and equals the pandas path on every input form and clock.
  The same comparison with the spring switch one hour early finds the differences (`tests/test_sources.py`);
- the suite printed 20 `ResourceWarning`s: four test helpers did not close an HTTP error, and neither did the alert
  engine (Phase 6). A refused delivery (Telegram, its chat list, a webhook) left its response open until the garbage
  collector. `alerts.py` closes it where it is caught now; the new test fails on the old code.

Checks (`tests/test_round5_setups.py`, 17 tests):
- the published file, path and meta;
- each refusal named, with nothing written;
- numpy / pandas values;
- bare FTMO times equal an independent New-York-time + 7 h reference across both 2026 switches;
- the atomic write: a failure keeps the old file; a polling reader sees only whole files over 40 re-publishes; two
  writers of one study at once;
- the listing and its cache (a poll reads no file); names leaving the inbox refused;
- the review: revision, 409, kept over a re-run;
- the CLI;
- the page in headless Edge: grouping, a file appearing live, filters equal to Python's count, ↑ / ↓ / `]` moving
  the chart, marks and notes over a reload and a re-publish, a 409 merge, paging, no re-read while idle, the retry,
  a damaged rewrite read once and a passing failure tried again.

| measured on this PC, 2026-12-09 (`python tests/bench_round5.py setups`, real EURUSD M15 bars) | time |
|---|---|
| publish 5,000 rows with UTC epochs (every check, then the atomic write) | 145 ms |
| publish 5,000 rows with FTMO server-time strings (10.9 s before the scalar path) | 190 ms |
| the inbox listing, 201 files, cold (every file read once) | 115 ms |
| the inbox listing, a poll (cached: one stat per file) | 16 ms |
| `GET /api/setups` (201 files, cached) | 28 ms |
| `GET` one 5,000-row file, UTC / FTMO clock (parse + JSON) | 127 / 152 ms |
| the page: the 5,000-row list painted (the first 200 rows drawn; 718 ms when every row was drawn) | 52 ms |
| the page: a filter, 2,500 of 5,000 rows / 1,667 of 5,000 | 34 / 53 ms |
| the page: the next 200 rows, scrolled to | 68 ms |
| the page: a mark set (the row redrawn; the save runs after) | 49 ms |
| ChartLab's whole suite (420 tests, the page tests in headless Edge included) | 8 min 4 s |

### The first real addition: US100 (2026-12-09)

The owner chose US100 and closed the FTMO terminal; priceData's job (`python -u scripts/add_symbol.py US100.cash`)
ran 03:03 -> 03:44 MYT and **built** it: every gate passed, clean from 2022-01-01, 0 unexplained findings. The costs are
prepared, not adopted: until the owner adopts them, ChartLab says "no FTMO cost model yet" for US100. Record:
priceData `docs/ADD_SYMBOL.md` "The first real run".

| step | seconds |
|---|---|
| probe | 14.3 |
| dump from 2019 | 1,575.4: about 2 minutes of dump, then the terminal hung on exit (below) |
| gates / build / promote | 7.4 / 30.2 / 159.6 |
| second session | 639.6 |
| costs | 53.2 |
| total | 2,494.9 (41.6 min; about 17.5 min without the hang; priceData's estimate is 20) |

- ⚠ **The terminal hung on exit.** Its journal said `Terminal stopped with 0` at 03:06:00, after five `LiveUpdate
  timeout on stop`. The `terminal64` process stayed alive, and the dump launcher waits on it without limit. The
  process (the job's own `/config:`) was ended by hand at 03:29, and the job then passed. The daily refresh uses the
  same launcher. A grace-period fix is proposed in priceData, waiting for the owner's go.
- Two tests assumed "priceData lacks US100": ChartLab's `test_round5_add` (its scratch root now leaves out the
  symbols its tests add by hand) and priceData's registry snapshot (it now pins the hand-kept part, and a new test
  checks each job-added symbol).
