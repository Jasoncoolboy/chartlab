# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.21.0] - 2026-12-13

The H4 broker-day switch. Owner, 2026-12-13: "clocks i dont mind using only myt, just the h4 needs to have switch to
display the other variants". Why H4 differs between platforms, and which provider cuts its day where: priceData
`docs/SOURCES.md`.

### Added
- **H4 on another broker's day**, next to FTMO's own `H4` (its day starts 17:00 New York):
  * `H4@UTC`: the UTC day of Dukascopy, Binance and Exness. Its bars open at 00:00, 04:00, 08:00 ... MYT.
  * `H4@EU`: XM's day, 00:00 GMT+2 / +3 on the EU DST dates. It equals FTMO's H4 except in the weeks the US and
    EU DST dates disagree.
  * `H4@CME`: the CME day, 17:00 Chicago.
  * Built from priceData's clean M1 by priceData's `price_data/clocks.py`. ChartLab keeps no copy of the clock
    rule; priceData PR #14 adds the UTC-level `utc_starts` / `utc_ends` it uses.
- **The H4 day selector.** On H4 a selector beside the H4 button offers FTMO (17:00 NY), UTC / MYT grid,
  XM (EU DST) and CME (17:00 Chicago). The H4 button then names the variant.
  * The timeframe menu lists the variants in a group of their own.
  * The time axis keeps its zone (MYT by default): only the bars change.
- **Everything a timeframe does works on the variants:** paging, live bars and the forming bar, replay, the
  countdown, the data window and alerts.
  * A static export carries priceData's native timeframes only, and lists a variant as skipped, as it does M7.
- **Names.** `timeframes.canonical("h4@utc")` is `H4@UTC` (`M240@utc` too). `H4@FTMO` and `H4@` are plain `H4`.
  Any other base or clock is refused by name. core.js `tfCanonical` follows the same rule.
- `pricedata.clocks_module()` (priceData's clocks, or None before 2026-12-13) and `pricedata.label_utc()`.

### Fixed (before release)
- BTCUSD's `H4@EU` / `H4@CME` bar of 06:00Z on the US autumn Sunday (one a year) showed at 05:00Z.
  * Cause: FTMO's server clock repeats 08:00-08:59 that day, and a label there converts to its first pass.
  * `label_utc` now reads such a label on the pass that lies on its clock's grid. Only one can, since the two passes
    are an hour apart.
  * `bar_end` of a variant works on UTC itself.

### Tests
- `tests/test_h4_clocks.py` (13). Each check carries a planted control that fails:
  * the names, in Python and core.js;
  * the frames equal priceData `load(..., clock=...)` bar for bar on EURUSD, XAUUSD and BTCUSD (control: another
    clock differs). The times differ only on BTCUSD's five repeated-hour bars, each an hour later;
  * every bar opens on its clock's grid, on EURUSD, BTCUSD and GER40. Control: FTMO's H4 is on neither the UTC nor
    the CME grid, and is off the EU grid exactly in the DST-mismatch weeks;
  * plain H4 is unchanged;
  * replay bins put every minute in the bar that holds it, across the repeated hour too;
  * `bar_end` closes each bar where its clock does (3 / 4 / 5 h); core.js `barEnd` agrees on all 59,647 bars
    (control: another clock's rule disagrees on every one);
  * a cut at a Friday close shows complete bins only, each equal to the uncut fold; the live bars equal the uncut
    fold; the forming bar folds its bin;
  * the page in headless Edge: the selector switches the chart to each variant's bars.
- `test_timeframes.py` `test_bin_heads_hold_the_part_before_the_window` picked its window as "50 days of M1 back".
  With priceData ending 2026-12-11 that start fell 11 hours into a quarter, leaving a 667-minute MN3 head where it
  asserts weeks; it failed on `main` too. The window now starts 45 days into that quarter, on any data end.
- Whole suite: 513 tests, about 15 minutes.

## [0.20.0] - 2026-12-10

Round 8 (`docs/ROUND8_PLAN.md`). Owner, 2026-12-10 evening: "when i draw something make sure to add the timeframe it
was drawn on for reference purpose please. be able to transparent the line or turn it and keep fill or line only".

### Added
- **The timeframe a drawing was drawn on.**
  * A drawing placed on a chart gets `tf` (that chart's timeframe) and `at` (UTC epoch seconds), in the same undo step,
    saved with it in `workspace/drawings/<SYMBOL>.json`.
  * It is shown as a chip at the start of the style bar (the tooltip has the date), in the Objects list, and in the
    settings dialog's title.
  * Drawings from before 0.20.0 say "timeframe not recorded"; loading, editing or undoing never invents one.
- **Line opacity and line on / off.**
  * The style bar's line button opens a pop-over with the colour, an opacity slider (the colour's alpha) and, for
    shapes with a fill, "draw the outline" on / off. The width list also offers "No line (fill only)".
  * With the fill on / off, a shape is line only, fill only or both, and each tool remembers it for new drawings.
  * Turning the outline back on restores the width it had.
  * A fill-only shape is still selected by a click on its edge.
  * The settings dialog has the line opacity, and a width of 0 for shapes.
- Tests: `tests/test_round8.py` (5). They cover:
  * drawing by mouse, the stamp in one undo step, save and reload;
  * the chip, the Objects list and the dialog title;
  * a whole-drawing drag keeping the stamp;
  * the older-drawing control;
  * line off / opacity / back, remembered per tool;
  * selection by the edge;
  * a pixel probe: a full-opacity outline is seen, a 30 % one is blended and never pure, no line draws nothing.

### Changed
- priceData's live layer (priceData PR #11; ChartLab needs no change for it):
  * It attaches to the FTMO terminal only once the terminal has run 20 s. MetaTrader5's `initialize` stopped the whole
    ChartLab process for 2.4 to 5.7 s while a freshly started terminal got ready.
  * Until then the LIVE badge says STARTING, and its tooltip shows when it will connect.
  * Its `integrity` no longer stays `warn` for a whole run after a reopen.

## [0.19.1] - 2026-12-10

### Fixed
- On the % (and indexed) price scale, a light line no longer crosses the chart at the first visible bar's price
  (owner, 2026-12-10 evening: "a white line ... as i scroll it moves accordingly to the first price"). It was
  lightweight-charts' base line (`baseLineVisible`, on by default), now off on the price series and every indicator
  series. Linear and Log never drew it. Test: a pixel probe of the pane finds no such row, and the probe sees the line
  (91 % of a row) when the library's default is put back (`tests/test_round7_phase2.py`).

## [0.19.0] - 2026-12-10

Round 7, Phase 2 (`docs/ROUND7_PLAN.md`). Owner, 2026-12-10:
- "when draw rectangle and press on it no pop up or anything to change its style or colour";
- "a measure tool to quickly from point a to point b or while form point a to wherever the cursor goes it
  calculates the price change, percentage and pips and points. do a nice clean one";
- "when add symbol then press Add to priceData no progress no ntg showing if running or what please cater for it".

### Added

- **Drawing style bar** (`assets/workstation/drawstyle.js`). Click a drawing and a small bar floats over it:
  - line colour, fill colour + opacity (shapes), text colour + size (text tools), line width, line style;
  - lock, ⚙, delete;
  - a palette of 36 colours plus a custom colour; drag the bar by its grip.

  Each change is an ordinary drawing change: saved, one undo step, sent to the other charts and windows.
  ⚙ or a double-click opens every setting of the drawing:
  - the changes show at once;
  - **Apply** saves them as one change;
  - **Cancel**, Esc or ✕ put the drawing back;
  - **Reset to default** gives the tool's own style back.

  New drawings of a tool start with the last style chosen for it (`drawStyles` in the layout, like the favourite
  tools). The setup drawings keep the tool's own style.
  The bar is off while a drawing tool places points. The first full test run caught it floating over the chart and
  taking the next tool's click (`test_round5_fixes`); the new test fails without the fix.
- **Measure tool** (`assets/workstation/measure.js`). Shift+click a chart, or the ruler on the tool bar and then a
  click, to set A. The box then follows the cursor and shows:
  - the price change and its %;
  - pips (priceData's pip) and points (the instrument's smallest step);
  - the bars and the time between.

  A second click fixes B. A third click, Esc, or a new symbol or timeframe clears it. The magnet snaps both ends,
  like the crosshair and the drawings (Ctrl flips it). Nothing is saved. Clicks are read from the chart's own
  pointer events: lightweight-charts drops a click that comes within its double-click time, so a quick A-then-B
  lost B.
- **Adding a symbol: the card says what is happening** (`watch.js`, `adding.py`):
  - before the click, priceData's own check (`GET /api/pricedata/check`, read-only). A symbol its job cannot add
    gets the reason in a red box and no button. The **+** search marks it ⊘ (`cannot_add` in `/api/catalog`,
    priceData's `classify`);
  - after the click, a step list (`GET /api/pricedata/progress`). Each step shows ✓ done with its time, the running
    one with its time and the expected time, or the ones to come. Also shown:
    - a progress bar and "about N min left";
    - the job's last log lines and the files it has staged;
    - why it waits (another priceData job, an open MT5 terminal);
  - **Start again** (`POST /api/pricedata/start`, priceData's `ensure_runner`) when a queued request has had nothing
    running it for 20 s;
  - a failed step in red with the reason; the steps never run are marked;
  - the status bar: **⬇ Adding SYM · step · N min** while anything is added (click: the card).

  The expected times come from US100, priceData's first addition (2026-12-09): probe 14 s, checks 7 s, build 190 s,
  second session 640 s, costs 53 s. US100's download took 26 min, but its terminal hung for 24 of them after the
  download finished. priceData's dump now ends a hung terminal after 60 s, so about 3 min is expected.
  ChartLab only reads priceData's files.

### Changed

- The add card no longer offers "Add to priceData" for a symbol priceData's job refuses; the refusal used to appear
  only after the click, as small text.

## [0.18.0] - 2026-12-10

Round 7, Phase 1 (`docs/ROUND7_PLAN.md`). Owner, 2026-12-10:
- "keep candle and line on top as an icon, keep other types in a dropdown";
- "keep lin as default and no need show on top bar keep selection inside settings";
- "time also keep selection in setting keep myt as default";
- "cant resize the right pane";
- "when changing time frame taking few seconds to reflect changes compared to prior was faster".

### Changed

- **Top bar:**
  - Candles and Line are icon buttons;
  - ▾ opens every chart type with its icon: Candles, Bars, Hollow candles, Heikin Ashi, Line, Area;
  - while a chart shows a type from that menu, ▾ shows the type's icon, highlighted;
  - Lin / Log / % and MYT / UTC are no longer on the top bar.
- **⚙ Settings › Appearance:**
  - **Time zone**: MYT (the default) or UTC;
  - **Price scale**: Linear (the default), Logarithmic or Percent, for every chart of the window;
  - the old "Price scale" (right or left) is now **Price scale side**;
  - **Reset to defaults** also gives back Linear and MYT.
- The chart's right-click menu has a **Price scale** row (Lin, Log, %).
- **Data notes** are asked 1 s after a chart settles, and only for the symbol and timeframe it still shows. The
  server's notes check (the whole frame against M1) costs 0.6-1.4 s of CPU the first time a timeframe is opened. Asked
  at once, as before, it competed with the NEXT switch. The old notes are cleared at once.
- The server keeps the notes check on disk next to the frame cache (`cache/frames/*.notes.json`). The cache key is the
  same source-file stamp plus the M1 file the check compares with, so a refresh invalidates it. A restart finds it
  again: EURUSD H4 took 956 ms computed and 9 ms from disk.
- **The feed's locks:** a frame being read from parquet, or extended with the live tail, no longer holds up a request
  for another frame that is already cached:
  - the shared lock now only guards the caches;
  - each frame is built under its own lock, so it is still built once.

  Tested: a cached frame answered in under 0.2 s while another frame took a planted 1 s to build.
- While a chart loads, a centred **"Loading XAUUSD H4…"** label with a spinner shows after 150 ms, so a fast switch
  never flickers. A page of older bars keeps the small corner text.

### Added

- **The side panel resizes:**
  - drag its left edge, from 200 px to 60 % of the window;
  - a double-click gives back 260 px;
  - the width is saved with the window's layout.
- **Timing instruments** (`timing.py`), for the slow switches that could not be reproduced here:
  - `/api/info` `timing`: per API path the count, median and maximum time;
  - the requests running now;
  - a **stall monitor**: a heartbeat thread that wakes every 100 ms. When it wakes more than 300 ms late, the whole
    process stalled. It records how late, the requests running, and the line every other thread is on.
  - slow requests (over 1 s) and stalls go to `workspace/logs/slow.jsonl`, rotated at 1 MB.
  - The page keeps its last 20 chart loads in `WS.debug().switches`: request ms and total ms.

### Measured (`docs/ROUND7_PLAN.md` §2)

A timeframe switch, click to bars on the chart, headless Edge, on this PC:

| setup | time |
|---|---|
| not live | 10-279 ms |
| live (a stub live layer on the real priceData root, push stream on) | 10-371 ms |
| the same with the live tails dropped every 3 s, 4 charts or XAUUSD | 9-417 ms |

The owner's slow session overlapped the scheduled priceData refresh (13:49), which rewrote every data file. One cause
needs the FTMO terminal to test: the in-process live layer's MT5 calls holding Python's lock while a freshly started
terminal is slow. The stall monitor will show it on the next live run.

## [0.17.1] - 2026-12-09

### Fixed

- **Pages › Saved pages** listed each file by its id (`XAUUSD_H1_eab7b126`); it now shows the name (`XAUUSD_H1`), the
  id stays in the address. Seen when looking at the page tabs in a browser after the release.

### Docs

- Round 6 Q9 closed (owner, 2026-12-09): zones FROM Python projects drawn on the Workstation, as a feature or an
  indicator, is kept as a future plan (NEXT-SESSION "Future plan"); nothing built, nothing asked.
- The priceData hand-over after the fix of priceData PR #6 was seen (NEXT-SESSION).

## [0.17.0] - 2026-12-09

Round 6, Phase 3: static pages in closable tabs (`docs/ROUND6_PLAN.md` §5). Owner, 2026-12-09: "yes opening static chart in workstation would be good maybe like in a tab which can be closed and not disrupt usual analysis and or drawings", then "yes go with defaults" (Q7: a page's own drawings are not saved).

### Added

- **Page tabs** (`assets/workstation/pages.js`): a strip above the desk once a page is open. **Charts** (the desk) is always first and never closed. Each opened page has a tab with × (a middle click closes it too).
- **Opening a page:**
  - **Pages** in the top bar: *Open file…* (`.html` pages, `.json` specs, several at once), *Saved pages and exports…* (open, delete a saved page's file);
  - drop a `.html` / `.json` file anywhere on the Workstation;
  - **Export** now opens its page in a tab (it used to open a browser tab);
  - `?page=<id>` in the address.
- **`pages.py`** + routes:
  - `POST /api/pages?name=&kind=html|spec` keeps the raw page (up to 64 MB) in `workspace/pages/<id>.html`; a spec is checked (`chart.validate`, a bad one refused by name) and rendered with the library inlined. `id` = the name's slug + the first 8 hex digits of the content's SHA-256, so the same file twice is one page.
  - `GET /api/pages` (the saved pages + the exports, newest first), `DELETE /api/pages/{id}`, `GET /pages/{id}.html`, `GET /pages/lib/lightweight-charts.standalone.production.js` (for a page rendered with `lib/`).
  - Refused: not HTML, not UTF-8, empty, over 64 MB (413), a bad spec, a bad id or a path out of the folder (400), another origin (403).
- Open tabs are kept with the window's layout (`pages`), so they come back after a reload or a restart (the desk in front).

### Isolation

- Each page runs in `<iframe sandbox="allow-scripts allow-downloads allow-popups">` WITHOUT same-origin, and the server sends the same sandbox as a Content-Security-Policy (a page opened on its own is sandboxed too). Its requests carry `Origin: null` and are refused; it cannot read the desk's storage. Its own drawings stay in the page and go with the tab.
- While a page is in front:
  - the desk's keys do nothing (Delete, `/`, Shift+B... would act on charts you cannot see);
  - a top-bar control (symbol, timeframe, Alert, Replay, Layout, Go to...) first brings Charts to the front, then acts; Pages, ⚙ and ? stay on the page;
  - live charts skip painting: a pushed bar marks the chart, and the moment Charts is in front again every live chart takes what came meanwhile (not at the next tick). Live data, alerts, the watchlist and the push stream keep running.
- Closing a tab removes its frame (the page's memory goes with it).

### Tests

`tests/test_round6_pages.py` (8; headless Edge, a temp workspace and a free port).
- The API: kept, served sandboxed, listed, deleted; the same file twice is one page; a spec rendered (library inlined) and a bad one refused by name; every refusal.
- Open (a dropped file, Export), switch back and forth, close: the drawings and alerts files are byte-identical and the window's layout is the same but for `pages` and its save stamp. Delete and `/` do nothing while a page is in front; **control:** with the desk in front the same keys do act.
- **Planted page:** after its tab is saved it tries to PUT `/api/layout`, POST an alert, read `/api/layout` and read `localStorage`: all four are refused and the layout and alerts files stay byte-identical. **Control (power):** the same writes from the desk's own origin go through.
- Live bars handed in while a page is in front are not painted then (the chart is marked) and are on the chart, equal to the feed, as soon as Charts is shown.
- Tabs come back after a reload; `?page=` opens one; a EURUSD page shows 5 decimals.

| measured on this PC, 2026-12-09 (`tests/test_round6_pages.py`, headless Edge) | |
|---|---|
| a 34.4 MB spec (real EURUSD M1 + M5 + M15) kept and rendered into a 31.0 MB page | 2.8 s |
| that page opened in its tab (the frame's load event) | 1.6 s |
| back on Charts: live bars handed in meanwhile on the chart (the test checks every 0.25 s) | 0.26-0.27 s |
| ChartLab's whole suite (472 tests) | 11 min 0 s |

## [0.16.0] - 2026-12-09

Round 6, Phase 2: the push stream (`docs/ROUND6_PLAN.md` §4). Owner, 2026-12-09: "whats the usefulness of push stream rather than polling? if better efficiency please do proceed to do that. ofcourse always would prefer the live version", then "yes go with defaults" (Q6: the priceData hook in its own PR; Q8: pictures, then the stream, then page tabs). Needs priceData PR #9 (`LiveSync.wait_pass`, merged first); with an older priceData the hub looks every 200 ms.

### Added

- **`GET /api/stream`** (`stream.py`), live mode only: Server-Sent Events, one connection per window. Each message carries only what changed:
  - `bars`: per chart, the `/api/live` answer plus `id` and `after`;
  - `events` (fired alerts), `quotes` (only the changed ones), `distance` (every 2 s while wanted), `status` (on change);
  - `hello` first, `ping` every 15 s when nothing else went.
- **One hub thread** computes every stream's messages, each answer once per pass.
  - It wakes when priceData's live layer ends a pass (`LiveSync.wait_pass`) and when an alert is logged (the alert store's new `listeners`).
  - Each stream has a bounded queue (200): a window that stops reading loses only its own stream, and the hub never waits for it.
- **The page** (`assets/workstation/stream.js`):
  - The stream is opened in live mode and opened again when what it needs changes (charts, the watchlist's symbols, the alert sequence, distances). Each time it starts from each chart's last complete bar.
  - A `bars` message is applied only when the chart holds the bar it continues from (`after`) and can take it now. Otherwise the chart is marked and asks `/api/live` itself: a message is never applied over a gap. A hidden window keeps its stream and catches up when shown.
  - While the stream is healthy, the 1 s `/api/live`, `/api/alerts/events` and the 2 s / 5 s distance and quote polls are skipped.
  - Fallback: 20 s without a message, or 3 errors in a row, sends the page back to polling; the stream is tried again every 30 s. `?stream=0` keeps a window on polling. `/api/info` has `stream` (available, passes, wake-ups).
- `srv.requests`: requests per path (the before / after measure).

### Changed

- The server's sockets use TCP_NODELAY (`disable_nagle_algorithm`): a stream message is one small write and should not wait for the previous one's ACK.
- `app.js`: `Cell.lastDone()` and `Cell.liveTake()` (the `rev` reload and the bars, shared by polling and the stream).

### Tests

`tests/test_round6_stream.py` (16).
- **Same bars both ways:** fed by the stream, a chart ends equal to a chart fed by polling and to the feed's bars + forming bar at every step. This is checked on M1 / M5 / H1 / D1 and on the page in headless Edge, with no `/api/live` call needed.
- **Power:** a PLANTED hub that drops one bar of a burst fails the same check, in Python and on the page; polling stays right.
- Reconnect, and a new server every third step: nothing lost or doubled.
- Messages:
  - `rev`, status, events once each, quotes only when changed, distances every 2 s;
  - a page from before a restart (a sequence past the store's) is not replayed.
- A stalled window is dropped (queue full) without slowing the hub.
- Wake-up: 2 ms with `wait_pass`, about 105 ms with a 200 ms look; with priceData's REAL LiveSync on its fake terminal, each pass reaches the stream.
- HTTP:
  - Server-Sent Events with no Content-Length;
  - refusals: 400 for bad charts, 403 for another origin, 409 without live mode;
  - closing the server ends every stream and the hub's threads.
- The page: fallback to polling and back; pushed alerts with no poll.

| measured on this PC, 2026-12-09 (`tests/test_round6_stream.py`, real EURUSD bars, headless Edge) | polling (v0.15.0) | push stream (v0.16.0) |
|---|---|---|
| requests per minute, one live window, nothing changing | 138-144 | 6 (the Setups inbox list, not part of the stream) |
| a live pass to the chart: the forming bar drawn (median / max of 10) | 803-878 / 1,017-1,029 ms | 16-21 / 26-27 ms |
| a fired alert on the page (median of 5, timed inside the page) | 0-1 s (a poll every second) | 8 ms |
| the hub woken after a pass: `wait_pass` / an older priceData (200 ms look) | - | 2.1 / 105-109 ms |
| priceData's REAL LiveSync (its fake terminal): a pass to the stream, the pass itself included | - | 23 ms |
| one hub pass (status, 1 chart, events, quotes) | - | 3.5-5 ms |
| ChartLab's whole suite (464 tests) | | 10 min 35 s |

## [0.15.0] - 2026-12-09

Round 6, Phase 1: a chart picture with each alert (`docs/ROUND6_PLAN.md` §3). Owner, 2026-12-09: "prepare to send chart picture if browser exists in server support. or else no no need send pic auto detect please", then "yes go with defaults" (Q1-Q5: older price alerts M15; candles + the alert's marks, not the owner's drawings; 120 bars; Telegram and e-mail, the webhook stays text; a digest carries up to 10).

### Added

- **Chart pictures** (`pictures.py`). When a headless browser is found (Microsoft Edge, else Google Chrome; `CHARTLAB_BROWSER` = a path or `off`), each Telegram and e-mail alert carries a PNG of the chart at the moment it fired.
  - The picture's timeframe is a bar alert's own. A price alert uses the timeframe of the chart it was made on (stored as `chart_tf` from now on), and older alerts use M15.
  - It shows 120 bars ending at the fired bar. That bar is built from M1 up to the fire minute; for an intrabar touch it also includes the minute still forming then. **No bar after the fire is drawn.**
  - It marks the alert's level, zone, trend line, previous-period level or indicator (an oscillator and its threshold on their own scale), and the fired bar with an amber line.
  - The recipe is fixed when the alert fires (`ev["pic"]`), so editing or deleting the alert later does not change the picture.
- **Sending.**
  - Telegram (`sendPhoto` / `sendMediaGroup`, multipart, stdlib): the message is the picture's caption when it fits 1,024 characters. Otherwise the text goes first and the picture follows; a digest gets an album of up to 10.
  - A picture Telegram refuses (4xx) still lets the text go, and the Log says so. A 5xx is tried again later, the whole message.
  - E-mail: the PNG is attached. The webhook stays text.
- **The sender makes the picture, never the check pass.**
  - One browser session per pass, 20 s per picture.
  - Saved as `workspace/alerts/pictures/<seq>.png` and reused by retries, the other channel and the Log's **Re-send**.
  - Deleted after 30 days.
  - A picture that fails never stops the text: "sent; picture failed: <why>".
- **Alert channels > Chart pictures**: the browser found (or why not), a switch per channel (config `pictures`), and **Telegram / E-mail test + picture** (`POST /api/alerts/test` `{channel, picture: true}`). `GET` / `PUT /api/alerts/config` return `picture_status`; the engine's status carries `pictures`.
- The static viewer:
  - **picture mode** `?shot=1` (the chart and a caption line only; `window.__chartlabSettled` once the view settled);
  - an indicator's `scale` / `precision` with explicit `values` (its own scale at the bottom; `docs/CHART_SPEC.md`).

### Changed

- `browser.py`: the headless driver moved into the package from `tests/cdp.py` (product code never imports from `tests/`). It also finds Google Chrome, and starts the browser without a console window. `tests/cdp.py` re-exports it.
- `tests/test_alerts.py`'s Telegram text-path test turns pictures off explicitly. The picture path has its own tests.

### Tests

`tests/test_round6_pictures.py` (25). Every channel points at a local fake endpoint.
- **No look-ahead, shown by cutting the data:**
  - `cut_bars` on the full data equals `cut_bars` on the data as it stood at the fire, at 300 random fire minutes (M1 / M15 / H1, intrabar too);
  - the engine's whole picture spec (bars and marks) equals the cut data on priceData's real bars at 24 random minutes, 16 H1 closes (RSI vs 60, EMA 9 vs 21) and 12 minutes around FTMO server midnights (a previous-day high);
  - a PLANTED leak (the fired bin taken whole from the finished frame) is caught in 238 of 243 synthetic fires and on real data.
- Digits: EURUSD 5, XAUUSD 2, closes unrounded.
- The senders: caption, long text, album (10 max), a refused picture, a 5xx, e-mail attachments, the webhook.
- The engine: made once, a failed picture, no browser, switched off, a digest, and the check pass never waits. Control: the planted slow picture slows the sender.
- The page: the panel, the switches, a test picture, and `chart_tf` from the dialog.

`tests/test_round5_fixes.py::test_b3_crosshair_visible_over_a_filled_rectangle` failed once in a full run: its rectangle was the last 40 bars' own high and low, 14 px tall in that run's view, so the pixel probe had 6 rows to look at and found none. The test fault is fixed: the rectangle's prices now come from pixels (25 % to 65 % of the pane), and the probe refuses a rectangle under 100 px. It passed 3 runs in 3.

| measured on this PC, 2026-12-09 (`python tests/bench_round6.py pictures`, real EURUSD bars, Microsoft Edge) | time |
|---|---|
| the picture's spec (bars cut at the fire + the marks): a level on M15 / RSI 14 vs 70 on H1, median of 20 | 2 / 3 ms |
| the first picture of a sender pass (the headless browser starts) | 1,311 ms |
| each next picture in the same pass (a digest's album) | 368 ms |
| PNG size (1000 x 560) | 25 kB |
| the sender, one Telegram message, text only (local fake endpoint) | 3 ms |
| the sender, one Telegram message + its picture (made and sent) | 1,563 ms |
| the check pass (what fires the alert): never waits for a picture (control: a planted 2 s picture slows the sender only) | unchanged |
| ChartLab's whole suite (448 tests, the page tests in headless Edge included) | 9 min 31 s |

## [0.14.1] - 2026-12-09

Two fixes found while resolving the known intermittent test failure (`test_round5_desk.py::test_typed_timeframe_on_a_chart`, owner 2026-12-09: "resolve the known intermitten test failure please"). It had two separate causes; both were real page faults, not test faults.

### Fixed

- **The page sometimes never started** (its scripts failed with `ERR_CONNECTION_REFUSED`). The stdlib server listens with a backlog of 5; on Windows a full backlog refuses the connection instead of retrying, and the page opens about ten requests at once. `ChartLabServer.request_queue_size` = 128. Fresh page loads: 2 never started in 30 before, 0 in 60 after. Test `tests/test_round5_fixes.py::ListenBacklogTest`: 40 connections to a server that accepts none all wait; the control (backlog 5) is refused on Windows, and the test fails on the v0.14.0 server.
- **"Value is null" thrown inside lightweight-charts 5.3.0** after a timeframe switch or older bars being loaded, with the mouse on the chart. The library re-indexes a line series when the time scale shifts but keeps that series' cached CONFLATED rows at the old indices (seen: rows at 2,631-5,582, cached conflated rows at 49-2,997, the same 2,951 rows shifted). The hover hit test, which runs inside `setData` while the crosshair is on the chart, read them and threw. The throw aborted the load before the indicators were rebuilt, so the stale line stayed and every later mouse move threw again. The page now removes the indicator series BEFORE the price series' bars change (`Cell.dropInds`, in `setData`, `page` and `makeSeries`). Conflation stays on: turning it off for the indicators removed the throw too, but made a zoomed-out 103,000-bar paint 7x slower (median 39 -> 281 ms). Stress: 200 fast timeframe switches under a moving mouse threw 677-781 times before, 0 in 600 after. Test `tests/test_round5_fixes.py::test_timeframe_switches_under_a_moving_crosshair_never_throw` wraps the library's conflated-rows getter and records any row whose index the series lacks; it fails on the v0.14.0 page.
- The desk test file passed 20 runs in 20 with the backlog fix; the "Value is null" stress above covers the rest (it threw only under fast switches with the mouse moving).

### Changed

- `tests/cdp.py` keeps the top 14 stack frames of every page exception in `b.errors` (minified names, file:line:column).

## [0.14.0] - 2026-12-09

Round 5, Phase 7: where a system puts its setups (plan §4.6, request 12). Owner, 2026-12-09: "yes start phase 7". The guideline is `docs/SETUPS_GUIDE.md`; the global notes, `docs/AI_INTEGRATION.md` and engulfingCore's `CLAUDE.md` point to it. Data integrity: `tests/test_round5_setups.py`. Bare FTMO times reach the page as an independent New-York-time + 7 h reference gives them across both 2026 DST switches; a refused row writes nothing; a reader never sees half a file.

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

### Added

- **`setups_io.publish(system, study, rows, clock=, symbol=, timeframe=, meta=)`**: one file per study run, `workspace/setups/<system>/<YYYY-MM-DD>_<study>.json` (the Malaysian day of `meta.generated_at`), with `meta` (`system`, `study`, `generated_at` UTC, `commit`, `data_end`, `notes`). The rows get the page's own checks, on the very text that is written; a fault refuses the whole file, names the row and its id, and writes nothing. numpy / pandas values (Timestamp, `datetime64`, NaN) are converted. The write is atomic (a temp file in the folder, then one rename). `setups_io.check(...)` checks without writing.
- **`python run.py publish-setups`**, the CLI twin: a rows list or a whole document; the flags name the run.
- **The Setups tab** (`assets/workstation/setups.js`, moved out of `app.js` like `alerts.js`): systems, then studies (newest date first), then symbol chips with counts; filters by side, result (win, loss, flat, no result), review mark and date (the day on screen); "N shown of M"; ↑ / ↓ with the list focused and `[` / `]` step through what is shown, and the chart goes to each setup's symbol and timeframe. The listing's `stamp` is polled (3 s while the tab is open, 15 s otherwise, nothing while the page is hidden): a new file appears without a reload, and a rewritten open file is read again in place (the current setup, the filters and the chart's view kept; the setup redrawn from the new file). A file removed from the inbox says so. 200 rows are drawn at a time, more as the list scrolls.
- **Review marks and notes** (✓ good, ✗ bad, ? unsure, and a note per setup) in `<file>.review.json` beside the file, with a revision: `GET|PUT /api/setup-review?name=`; a stale `base` gets 409 and the saved review, the page puts its own edits on top and saves again (both windows' marks kept). A re-run of the study keeps the review (marks follow the ids). A failed save is tried again every 5 s, and closing the tab before then asks first.
- `GET /api/setups` lists `<system>/<date>_<study>` files with their system, study, date, count, symbols, timeframe, clock and meta (or the error of a damaged file); old flat files are still listed. Cached per file by (mtime, size): a poll reads no file. `GET /api/setups/<system>/<name>` adds `review`, `meta`, `mtime`.
- `tests/test_round5_setups.py` (17 tests) and `python tests/bench_round5.py setups`.

### Changed

- A setups name that would leave the inbox (`..`, three parts, `x.review`) is refused with 400; so are Windows device names (`CON`, `NUL`, ...) and names ending in a dot.
- **`sources.to_utc_epoch` reads the common inputs without pandas** (a bare ISO string, a naive datetime or Timestamp, an epoch number): 5,000 FTMO server-time strings take 18 ms (2,700 before); publishing 5,000 FTMO-clock setup rows 190 ms (10.9 s), its `GET` 152 ms. Every page and `rows` call that converts trades or zones gains the same. Anything else goes through pandas as before. `tests/test_sources.py` proves it equal to `ftmo_server_to_utc` on every 15-minute label 2019-2027 and every minute of the four days around each switch, and to the pandas path on every input form and clock; a planted one-hour error in the spring switch is caught.
- `tests/test_round5_add.py`: its scratch priceData root leaves out the symbols the tests add by hand. The owner's first real addition (US100, 2026-12-09; priceData `docs/ADD_SYMBOL.md`) made "priceData lacks US100" false.

### Found on the way

- The first version drew every row of a file: 718 ms to paint 5,000 rows, 342 ms per filter. Now 200 rows at a time (51 ms, 36 ms); one click handler for the whole list instead of one per row.
- A review save that failed (server stopped) would have been retried at once, in a loop: now every 5 s, one message (a page test counts the requests).
- The screenshots at the side panel's own width (260 px) showed the date and time split over two lines and filter labels cut; rows are now two lines with long labels cut with an ellipsis, and a long name never widens the panel.
- The benchmark had timed only UTC epochs, so the FTMO case (the common one) went unmeasured: 10.9 s to publish 5,000 rows. It is in `bench_round5.py setups` now, with a check that both files reach the page as the same UTC instants.
- A review pass before the PR: an open trade's pandas `NaT` was written as the text "NaT" and refused (now null, like `pd.NA`); a non-numeric review `base` gave a 500 (now 400); two threads publishing one study shared a temp-file name (now one per thread, tested with 2 x 25 publishes at once); a damaged rewrite of the open file was read again at every poll with a message each time. Now a 4xx (the file itself) is read once per version, and a failure that may pass (no answer, a 5xx) is tried once more 15 s later; the page test fails on the old rule.
- The suite printed 20 `ResourceWarning`s ("Implicitly cleaning up <HTTPError ...>"). Four test helpers did not close an HTTP error, and neither did the alert engine: a refused delivery (Telegram, its chat list, a webhook) left its response open until the garbage collector. `alerts.py` closes it where it is caught now; `TestDelivery.test_a_refused_send_closes_its_response_at_once` fails on the old code.

## [0.13.0] - 2026-12-09

Round 5, Phase 6: alerts (plan §4.4 A to C, request 10). Owner, 2026-12-08: "continue next phase". The server still
judges every alert on priceData's M1 BID bars (with `--live`, the live layer: display and alerts only). Data integrity:
`tests/test_round5_alerts.py`. Every new condition equals an independent brute-force walk on real bars pinned at
2026-12-01. Cutting the data at T gives the same fires up to T, and three planted leaks are each caught. Arming
mid-bar and a D1 bar closed by the clock are each checked with a planted control.

| measured on this PC, 2026-12-08 (`python tests/bench_round5.py alerts`, EURUSD and 6 symbols, real priceData bars) | time |
|---|---|
| one engine pass with 146 alerts and nothing new (100 levels, 20 zones, 16 indicator alerts on M15 to D1, the D1 / W1 / MN levels, a move, 2 watchlist alerts on 6 symbols, a reminder): every 15 s, every second live | 3.6 ms |
| the same pass cold, once per start (the frames read and the indicators computed first; frames are read outside the store lock) | 3.0 s |
| the distance snapshot (the page asks every 2 s live, 10 s otherwise) | 3.6 ms |
| a catch-up pass: 300 alerts over 2,000 M1 bars, 10,697 fires, each one logged (one append and one settings read per pass) | 664 ms |
| the Log over those 10,697 lines: the newest 100 / a page from the middle / a search with "failed only" | 0.07 / 0.49 / 9.4 ms |
| an alert edited (validated, saved atomically) | 3.0 ms |
| ChartLab's whole suite (400 tests, the page tests in headless Edge included) | 7 min 20 s |

### Added

- **Alert manager** (`assets/workstation/alerts.js`, the page's alert module, moved out of `app.js`):
  - edit an alert in the create dialog, filled in; a changed condition, level, timeframe, trigger or scope arms it
    again;
  - clone; pause, resume or delete the ones shown; delete the triggered ones;
  - search, filter by status and symbol, sort by newest, name, last fired or distance;
  - the live distance to the trigger, "12.4 pips away ↑" (`/api/alerts/distance`: every 2 s live, 10 s otherwise, only
    while the list or a period line needs it).
- **Log** tab: every fired alert from `events.jsonl` (rotated at 5 MB, one old file kept). Each channel's result,
  search, "failed only", paging and **Re-send** (`/api/alerts/log`, `/api/alerts/resend`).
- **On the chart:**
  - every alert is a dashed line or zone with a bell on the price axis; a zone is drawn only over its own time span
    when it has one, and a previous-period level at its current value;
  - drag a level alert to move it (armed again); right-click near it to edit, pause or delete;
  - a **+** at the crosshair next to the price axis adds an alert or a horizontal line there;
  - **Alt+A** opens the dialog at the crosshair's price.
- **New conditions** (`alerts.py`). The indicator maths is in `indicators.py`, equal to `core.js` (checked through
  node on real bars):
  - indicators: price crossing a line, a line crossing a value, or two lines crossing, judged when a chosen TF's bar
    closes. The lines are SMA, EMA, WMA, Bollinger, Donchian, RSI, MACD, ATR, Stochastic and volume;
  - a move: up, down or either by X pips or X % within N minutes, intrabar;
  - previous-period levels: the last D1 / W1 / MN high, low, close or mid, or the period's open;
  - a time reminder: once, or daily at a time in a zone on chosen weekdays;
  - up to 3 conditions together on one bar of a TF;
  - a rectangle within its own time span (inside, outside, enter, exit), a fib level, a long / short position's entry,
    stop or target;
  - an hours-and-weekdays schedule per alert;
  - W1 / MN bar closes.
- **Watchlist alerts**: one rule over every symbol of a list (a previous-period level, an indicator, a move or several
  conditions), with state per symbol. They fire once per symbol and period by default. A list's symbols join the live
  set.
- **Messages:**
  - placeholders `{{symbol}} {{tf}} {{price}} {{close}} {{high}} {{low}} {{level}} {{time}} {{name}} {{cond}}
    {{list}} {{link}}`;
  - presets (a message and its channels);
  - the webhook format "message": the body is the message, sent as JSON when it parses;
  - a link to the chart at the bar. The page opens at `?symbol&tf&t`.
- **Delivery:**
  - an outbox on disk (`workspace/alerts/outbox.json`) that survives a restart;
  - a failed send is retried after 5 s, 30 s, 2, 10 and 30 min, then given up (the log says so);
  - 3 or more messages due at once on Telegram or e-mail go as one digest;
  - quiet hours per channel (the page still shows and logs the alert);
  - "ChartLab stopped" on a clean stop, "was not running from A to B" after a gap, and an optional daily heartbeat.
- **Fired alerts on the page:** four sounds and "repeat until dismissed". A card per fired alert has **Show on chart**,
  which opens M5 at the bar for an M1 alert. Three or more fired at once (a refresh delivering hours of bars, a
  watchlist rule at a new day) are one card, one sound and one desktop notification, as the server's digest. The card
  lists the newest five with **Show** and opens the **Log** for the rest.

### Changed

- The engine times a whole pass by one clock (`check(now)`: detection, LATE and the outbox). It reads the settings
  once per pass and appends a pass's events in one write: a catch-up of 4,434 fires went from 3.0 s to 0.15 s.
- `feeds.py`: `bin_open` / `bar_end`, and `complete_frames` (the engine sees complete bars only).
- `tests/test_alerts.py`: W1 / MN bar-close alerts are allowed now; the bad-request case uses the timeframe X9.

### Fixed

- `feeds.py`: a damaged frame-cache file left its handle open until garbage collection, because `np.load` opened it
  and did not close it on a `BadZipFile`. The suite showed it as a `ResourceWarning`. The cache now opens the file
  itself. Control: the damaged-cache test shows the warning without the fix and none with it.

### Not built

- §4.4 C's optional chart snapshot in Telegram messages. The server would need a browser to draw one.

## [0.12.0] - 2026-12-08

Round 5, Phase 5: adding a symbol through priceData (plan §4.1, P-2 to P-4). Owner, 2026-12-07: "a symbol priceData
lacks is downloaded through priceData"; Q3: a queued addition runs "as soon as you close it" (the FTMO terminal), and
ChartLab never closes it. ChartLab only ASKS: priceData's own job (`scripts/add_symbol.py`, priceData PR #4 with the
symbol registry and the maintenance lock) does the work, with every check of priceData's README "Add a New Symbol".
With an older priceData the card says to add the symbol by hand, as before. ⛔ **No real addition has been run yet**:
the first one needs the owner present with the FTMO terminal closed (plan §6). Data integrity:
`tests/test_round5_add.py`, priceData `tests/test_add_symbol.py`.

| measured on this PC, 2026-12-08 (`python tests/bench_round5.py add`) | time |
|---|---|
| `Additions.summary`, fresh: 2 requests, priceData's lock and the MT5 process list (the page asks every 3 s while a request is active, every 5 s while the terminal is closed) | 16 ms |
| ... of which the MT5 process list (`jobs.mt5_terminals`; a Toolhelp snapshot measured the same, 6.6 ms) | 6.9 ms |
| `Additions.summary` / `busy_text`, cached 1 s (the popup's check while the terminal is closed) | 0.001 / 0.002 ms |
| `jobs.current_job` (priceData's paused live layer looks every few seconds) | 0.25 ms |
| the catalogue view at FTMO's size (1,200 symbols) with the name map and the requests (0.11.0: 3.2 ms without them) | 3.9 ms |
| `registry.refresh` when nothing changed (one `stat`) / `'EURSEK' in pricedata.SYMBOLS` | 0.025 / 0.035 ms |
| `pricedata.package()` once loaded (the fast path, no lock) | 0.001 ms |
| `feed.symbols()`: the first (geometry from `COST_MODELS` or the registry) / again (the manifest's stamp unchanged) | 120 / 0.05 ms |

### Added

- **Add to priceData** (the ⚠ card of a symbol priceData lacks, `assets/workstation/watch.js`): the button asks
  priceData; the row shows ⬇ and priceData's step (queued, waiting for the FTMO terminal to close, probing FTMO's spec,
  downloading from 2019, checking every bar, building, verifying in a fresh session, probing costs); **Cancel** while
  queued or waiting; the reason when priceData refuses (only FX, metals and USD index CFDs; the rest by hand) or a
  check fails, with **Try again**. Once built, the symbol list reloads and the row gets its chart, without a restart;
  a row named with FTMO's name (`US100.cash`) takes priceData's (`US100`). The **+** search marks a symbol being added.
- `adding.py`: ChartLab's one reader of priceData's requests and its maintenance lock. Its `busy_text` is the one
  "keep the FTMO terminal closed until it finishes" text, used by the banner, the popup, `/api/terminal/open` and the
  launcher (`python run.py busy`).
- API: `GET /api/pricedata/additions`, `POST /api/pricedata/add`, `POST /api/pricedata/cancel` (JSON `{symbol}`;
  400 with priceData's reason, 501 for a priceData without the add job); `/api/info` `additions`; `/api/catalog` rows
  carry `adding`, and FTMO's names map to priceData's through its registry (`US30.cash` = `US30`).
- **While priceData works** (an addition or a refresh holds its lock): the popup shows an OK note, never the question
  to open the terminal, and asks once the job has ended; the banner says keep it closed, with no button;
  `/api/terminal/open` answers 409; the launcher shows an OK / Cancel box and does not offer the terminal
  (`-PriceData`, `-Answer OK`). priceData's live layer reports the new state **PAUSED** (badge, banner) instead of
  attaching to the job's own terminal sessions.
- **No FTMO cost model yet**: a symbol priceData added has no cost until a person adopts its prepared costs.
  `/api/costs` answers `pending` with priceData's reason; digits / point / pip come from the registry's probed spec;
  the position tool's label says so, practice orders on it are refused, and `pricedata.cost_model` raises
  `pricedata.CostsPending`.
- `pricedata.SYMBOLS` is priceData's registry (a live sequence: a symbol added appears in a running process; an
  older priceData: the manifest's list, then the old nine); `pricedata.broker_names`, `costs_pending`, `geometry`,
  `registry_module`, `additions_module`, `jobs_module`.

### Fixed

- `pricedata.package()` could hand a server thread the HALF-LOADED priceData package (it sits in `sys.modules`
  before its code has run): `/api/symbols` failed with `no attribute 'COST_MODELS'` when the page's first requests
  arrived together (found by the new page test). The look-up and the load now hold one lock; a loaded package is
  returned at once. Control: the old look-up failed 8 of 8 rounds of an 8-thread race.
- `pricedata.package()` gave the name `price_data` to whichever priceData root it loaded FIRST. A test's scratch copy
  could then shadow the real package for the rest of the process (priceData's own `import price_data` got it), and
  once its folder was deleted the registry could not find its `symbols.json` (FileNotFoundError; found when pytest
  ran `test_round5_watch`'s end-to-end test after `test_live_feed`). Only the real priceData (`DEFAULT_ROOT`) takes
  the name now. Control: the old rule serves the deleted copy in the new test's scenario.
- The alerts' "live feed DOWN" message no longer says "Open the FTMO terminal again" while priceData needs it closed.
- `feed.symbols()` is rebuilt when priceData's manifest changes, so a symbol added appears without a restart.
- Tests that depended on the weekday of priceData's data end: `make_root`'s default cut is the close of the latest
  Friday with at least 4 days of bars after its weekend (it was "108 h before the end", a Friday close only when
  priceData ends on a Thursday; the 2026-12-08 refresh moved the end to a Tuesday and two splice tests failed).
  `test_pipeline` expects priceData's own later `clean_from` for GER40 (2023-01-01) now that `SYMBOLS` covers all 33.

### Tests

- `tests/test_round5_add.py` (17): requests, refusals with priceData's reason, cancel, the busy text from priceData's
  lock, an older priceData (unavailable, not an error); the popup during a job (control: without a job it asks at
  once); the API on a scratch priceData root; a cost-pending symbol listed without a restart with no cost quoted;
  `pricedata.SYMBOLS` = the registry, its fallbacks; the package race and the package name (controls above); the
  page in headless Edge.
- `tests/test_live_feed.py`: the feed-down message while PAUSED (control: a plain closed terminal still asks to open
  it). `tests/test_live_resume.py`: `/api/terminal/open` no longer depends on the real priceData lock.
- Full suite: 360 pass in 5 min 46 s (priceData's: 138 in 4 min 54 s).

## [0.11.0] - 2026-12-07

Round 5, Phase 4: the watchlist and the live set (plan §4.1). Owner, 2026-12-07: "a watchlist ... from FTMO's
symbols", "live data only for the watchlist"; Q2: the live set is the watchlist + the open charts + the symbols with
active alerts, so an alert never goes deaf. Needs priceData's catalogue and `LiveSync.set_symbols` (priceData PR #3);
with an older priceData the live layer keeps syncing every symbol, as before. Data integrity:
`tests/test_round5_watch.py`, with an end-to-end run through priceData's real `LiveSync`.

| measured on this PC, 2026-12-07 (`python tests/bench_round5.py watch`) | time |
|---|---|
| the live layer's sync step (priceData's fake terminal), 33 symbols as before / the 13 of the default list / 2 | 142 / 56 / 9.5 ms |
| `set_symbols`: add a symbol while running (open, probe 1,440 minutes) and remove it | 13.7 ms |
| the watchlist store: a read (cached; the keeper reads it every 2 s) / a save (check + atomic write) | 0.03 / 1.9 ms |
| the catalogue view at FTMO's size (1,200 symbols) | 3.2 ms |
| the keeper's check when nothing changes (every 2 s) | 0.04 ms |
| `quotes()` for the 13 of the default list / for all 33 (the old watchlist), warm | 0.6 / 2.0 ms |

### Added

- **Your watchlists** (`watchlists.py`, `workspace/watchlists.json`, `GET|PUT /api/watchlists`): several named lists,
  sections, your order; saved like the drawings (kept in the browser until the server confirms, a stale write is
  refused with 409, retried by itself, re-sent after a reload). The first list is the owner's 13 core symbols in
  sections (Majors, Crosses, Metals, Indices, Crypto); the 20 G8 crosses are a search away.
- **The Watchlist panel** (`assets/workstation/watch.js`):
  - **+** searches every symbol FTMO offers, grouped by FTMO's folders, with recent picks first;
  - remove a row with its ✕, the Delete key or a right-click; drag to reorder; sections (collapse, rename, remove);
  - ↑ / ↓ walk the list and switch the active chart (only while the list has the focus, so the chart keeps its keys);
  - columns: last, change, change %, and the live spread in live mode (display only; costs come from priceData);
  - state: ● live, ○ not live, ⚠ not in priceData (a card says so: no chart and no preview from another source),
    ⊘ FTMO no longer lists it.
- **The catalogue** (`GET /api/catalog`): priceData's `data/live/catalog.json` (written by the live layer at each
  attach from the terminal's own symbol list) joined with what priceData holds (`US30.cash` = `US30`). Before the
  live layer has ever attached, priceData's own symbols with a guessed group.
- **The live set** (`watchlists.LiveSetKeeper`): every 2 s, or at once when a chart opens on a symbol outside it or
  the list is saved, priceData's live layer is told the active list + the charts asking `/api/live` (kept 2 minutes
  after the last ask) + the active alerts. A symbol added is caught up from its last bar with no hole (priceData's
  settle and repair). `serve --live` starts with that set (`watchlists.initial_set`). `/api/info` shows it.
- **Categories in the top symbol search**: each hit shows its FTMO group, and typing a group finds its symbols.
- `/api/quotes` adds `bid`, `ask` and `sp` (spread in pips) in live mode and leaves out a symbol priceData lacks.

### Tests

- `tests/test_round5_watch.py` (18):
  - the store: the default list, revisions and 409, refusals with the reason, a broken file kept;
  - the catalogue; the keeper (union, linger, held only, an empty wish, an older priceData, a refusal);
  - END TO END through priceData's real `LiveSync` on its fake terminal: a chart on a symbol outside the set brings it
    in, every minute from the clean end equal to the terminal's, and it leaves after the linger; planted control:
    without the chart's ask the symbol is never read;
  - the HTTP API; the page in headless Edge (add from the catalogue, ✕ / Delete, drag, ↑ / ↓, lists, sections, the
    not-in-priceData card, prices equal to `/api/quotes`, a failed save retried and re-sent after a reload, the leave
    prompt; control: the server lacks the change while the save fails).
- `tests/cdp.py` accepts a page's dialogs (a person clicking OK / Leave) and records them in `dialogs`.
- Full suite: 343 pass.

## [0.10.0] - 2026-12-07

Round 5, Phase 3: the desk (plan §4.2, §4.5, §4.7). Owner, 2026-12-07: "3M 6M 1Y 2Y 3Y ... custom timeframes", "add
favorite timeframes on the top bar", "a focus button", and the TradingView extras. Data integrity:
`tests/test_timeframes.py` (an independent reference, planted wrong anchors, cut tests, live, replay) and
`tests/test_round5_desk.py` (the page, every bar compared with the feed).

| measured on this PC, 2026-12-07 (`python tests/bench_round5.py timeframes`) | time |
|---|---|
| fold EURUSD M1 (1,817,268 rows) to H2: MT5's `aggregate_m1` / the new `timeframes.build` (the same bars) | 203 / 189 ms |
| fold M1 to M7 / D1 to D2 / MN to MN3 | 246 / 3.0 / 4.5 ms |
| first open of EURUSD MN3 / Y1 / D2 / W2 (fresh feed, empty disk cache) | 146 / 77 / 99 / 63 ms |
| first open of EURUSD H5 / M7 (built from M1, which is read first) | 336 / 346 ms |
| the same from the disk cache, new feed: MN3 (with the catalogue read) / M7 | 70 / 18.5 ms |
| replay bins MN3 + Y1 for 40 days of M1, with the heads / the heads alone | 28 / 0.6 ms |
| Phase 2's figures re-run (cold M1 open, built H2, quotes, keep-alive, binary bars, core.js) | unchanged (within noise) |

### Added

- **Any timeframe** (`timeframes.py`): `M<n>` `H<n>` `D<n>` `W<n>` `MN<n>` `Y<n>`, built from priceData's M1, D1, W1 or
  MN on the FTMO server clock. The anchors are fixed, so paging or pre-clean years never move a boundary:
  - minutes and hours restart at each server midnight; a period that does not divide the day has a shorter last bar,
    and the timeframe box says so;
  - `D<n>` counts trading days from a fixed Monday, or calendar days for a symbol that trades at weekends (BTCUSD);
  - `W<n>` counts weeks from a fixed Sunday;
  - `MN<n>` counts months from year 0, so MN3 and MN6 are calendar quarters and halves;
  - `Y<n>` starts on years divisible by n (Y2 on even years, Y3 on 2022, 2025).
  The menu adds MN3, MN6, Y1, Y2 and Y3 (owner Q5). The fold equals an independent datetime reference on real EURUSD
  and BTCUSD; MT5's built M2..H12 are unchanged bar for bar; D / W / MN / Y from their source equal the same fold of
  M1. Live mode splices and forms them like any other timeframe.
- **The timeframe box**: type `90`, `4h`, `2d`, `3w`, `3mn`, `3 months`, `1y` or an MT5 name. Every reading is listed
  as you type, Enter takes the first, and a digit typed on a chart opens it. Recent custom timeframes are kept. Python
  and core.js read typed text the same way (a parity test).
- **Favourite timeframes**: a ☆ beside every timeframe in the menu; the starred ones make the top bar (default
  M1 M5 M15 M30 H1 H4 D1 W1), saved with the layout.
- **Symbol search as you type**: a letter typed on a chart opens it, recent symbols come first, arrows and Enter.
- **Date-range bar** in the status bar: 1D 5D 1M 3M 6M YTD 1Y 5Y All set the active chart's timeframe and span,
  ending at that timeframe's newest bar.
- **Countdown to the bar's close** on every live chart, under the last-price label (TradingView's place) and in the
  status bar. It is the server clock's close, the same as the Python fold's (a parity test on real bars across DST).
- **Data window** (side panel, Data): the bar under the crosshair (open, high, low, close, change, range, body, tick
  volume, its open and close times) and every indicator value.
- **Focus mode**: Shift+F or ⛶ shows only the charts and the favourite tools; the top bar slides in from the top
  edge; Esc leaves. Each window remembers it. Browser full screen only when Settings ask (off by default, owner Q10).
- `/api/bins` returns `heads`: the part of each timeframe's bin before the first M1 sent. A forming MN3 or Y1 bar in
  replay is the whole bar, not the 33 days of M1 a replay buffer holds (a page test against the feed's M1; control:
  without the head the open differs).

### Fixed

- The page read any timeframe it did not know as one month, and MN3 as 60 seconds (`tfSec`).
- The favourite tools bar opened on top of the first chart's legend; it now starts at the top centre.

### Not done, and why

- Symbol categories in the search wait for Phase 4's catalogue (priceData P-1).
- Without `--live`, MN3 / Y1 show complete bars only, as every native frame does: priceData has no forming bar. With
  `--live` (the launcher's mode) the forming quarter or year is drawn from its whole M1.
## [0.9.0] - 2026-12-07

Round 5, Phase 2: speed (plan §3.2). Owner, 2026-12-07: "make sure do tests and check code efficiency and time taken
to execute the program and its speed and data integrity". Every change keeps each bar exactly the bar priceData holds,
shown by `tests/test_round5_speed.py` (planted controls included). Numbers from `python tests/bench_round5.py`:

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

### Changed

- **The page updates only what changed.** A live minute, the forming bar and a replay step put only the changed bars
  and indicator values on the chart (`Cell.applyTail`), instead of rebuilding every series. Indicators now follow the
  forming bar. Bars or times that do not line up fall back to a full rebuild. A page test checks that after 120 live
  steps the chart and every indicator series equal a full rebuild, in candles, Heikin Ashi and line. Two planted
  defects (indicators left behind, a wrong bar) are caught.
- **Bars travel as binary** (`&fmt=bin`, `feeds.pack_binary` / `core.js decodeBin`): little-endian float64, exactly
  the frame's doubles. Python and core.js both decode them to the JSON answer, bit for bit. Errors stay JSON.
- **HTTP/1.1 keep-alive.** A request body the server did not read is read or the connection closed, so it can never
  become the next request (tested). Idle connections close after 60 s; clients that drop a connection no longer print
  tracebacks.
- **A disk cache of converted frames** in `workspace/cache/frames/` (git-ignored, at most 3 GB, least recently used
  first out). A file is used only if it was made from the same source files (path, modification time, size), the same
  manifest and the same conversion code. It must also pass the checks a fresh load makes: times strictly rising, equal
  lengths, finite prices, high >= low. A rewritten parquet, a truncated file and a file with times going backwards
  were each planted, and each was rebuilt.
- **priceData's symbol list is read once per manifest version** (`pricedata.symbols`). Checking a name had parsed the
  523 KB manifest each time, 8 times per built timeframe. A missed name is re-checked against a fresh read before it
  is refused, and the error lists priceData's own symbols.
- **The M1 used to build M2..H12 is kept for 3 symbols** (it was 1, so two symbols on built timeframes reloaded M1 in
  turn). Live mode reuses it for built timeframes instead of reading parquet every minute.
- **core.js: O(n) rolling maths.** WMA and the standard deviation use running sums, recomputed exactly every 256 bars
  so rounding cannot drift. Highest / lowest use a monotonic queue (exact). RSI is one pass with bit-identical values.
  Node tests compare each with the plain loop it replaced on 100,000 bars at three price levels. The cut test (no
  look-ahead) and the pandas parity test still pass.
- **Static pages: faster encoding.** `chart.encode_block` packs with `array` and checks each distinct price once for
  the precision (the same bytes). `chart.validate` finds the first out-of-order time without a Python index loop.
  Still standard library only.

### Not done, and why

- The server-sent events stream (plan §3.2) was not built. With keep-alive a poll costs about 0.4 ms. The live layer
  itself syncs once a second, so a push would not show a bar sooner. Polling stays.
## [0.8.1] - 2026-12-07

Round 5, Phase 1 (owner, 2026-12-07; plan `docs/ROUND5_PLAN.md`, approved with every default). Each fix has a page test
in `tests/test_round5_fixes.py` that failed on 0.8.0 first.

### Fixed

- **B1, a layout change did not carry the chart's changes.** Owner: "when i change layout it doesnt reflect the
  changes i have done on my chart to the others".
  - A chart a layout adds is now a copy of the active chart: indicators with their settings, chart type, scale, on
    the next timeframe of the sequence that the symbol does not show yet. The triads copy it too.
  - A chart hidden by a smaller layout no longer comes back later with its old settings.
  - New **Sync > Indicators & chart type**, on by default: an indicator added, edited, hidden or removed, the chart
    type and the scale are made on every chart of the window. Turning it on gives every chart the active chart's.
    With it off, the indicators dialog offers "Copy this chart's indicators to all charts".
  - A chart maximised in the old layout is no longer left maximised.
- **B2, the magnet while drawing.** Owner: "when drawing tool active not magneting properly to the candle high low
  open or close".
  - The crosshair snapped only with no tool armed, and the drawing plugin had its own rule: a 50 px reach and a scan
    of every bar on each mouse move. Now one rule serves both (`CLCore.snapBar`, a binary search): the bar under the
    pointer, its real BID open / high / low / close, within the weak reach or always (strong).
  - With a tool armed the crosshair sits on the snapped price before the first click, and a ring marks it.
  - Heikin Ashi and line charts snap to real prices. Ctrl flips the magnet, Shift turns it off while placing.
  - The weak reach is a setting (Settings > Layer order and magnet, 4–80 px, default 20).
- **B3, the crosshair disappeared over a rectangle.** The chart library paints its crosshair before the "top" layer,
  and the drawings and ChartLab's level lines were on that layer. They are now below the crosshair.
- **B4, the TradingView logo on every chart.** It is off, here and in the static viewers. The chart library's licence
  credit (its NOTICE and a link to tradingview.com) is in Help in the workstation and in the static viewers' footer.
  The NOTICE is vendored as `assets/workstation/lib/NOTICE-lightweight-charts.txt`.

### Added

- **Layer order** (Settings > Layer order and magnet). Owner: "by default price always on foreground and drawings on
  background".
  - Drawings sit behind the candles by default, or in front of them.
  - Indicator lines sit in front of the price by default, or behind it.
  - The crosshair stays on top either way.
  - A selected drawing's right-click menu brings it forward or to the front, or sends it backward or to the back.

### Changed

- `tests/cdp.py`: waits while Edge still holds its DevToolsActivePort file. Reading it mid-write raised a
  PermissionError.
## [0.8.0] - 2026-12-04

### Added

- **Desktop launcher.** Owner, 2026-12-04: "a shortcut to desktop for warning me if ftmo not open and to open it
  before run the script which will run the chartlab and then after run successful open a tab in edge".
  - Files: `scripts/ChartLab.ps1` and `scripts/make_shortcut.ps1`, which puts **ChartLab** on the desktop (icon
    `assets/chartlab.ico`).
  - ChartLab already running: only a new Edge tab opens.
  - FTMO terminal not open: a warning on top of every window. **Yes** opens the terminal. **No** starts ChartLab
    anyway, and live starts by itself once the terminal is open. **Cancel** stops.
  - ChartLab runs `serve --live` in a minimized window, "ChartLab live"; closing it stops ChartLab.
  - The page opens in Edge once the server answers. Otherwise a popup says why.
  - Log: `workspace/launcher.log`.
- **The FTMO terminal closing mid-run.** Owner: "pop up for me to open up and run accordingly without any
  interruption".
  - `terminal.py` shows a popup on top of every window, once per close: "ChartLab - FTMO terminal closed".
    - **Yes** opens the terminal through explorer.exe, so the terminal outlives ChartLab.
    - The popup closes itself when the terminal is back.
    - `serve --no-popup` turns it off.
  - The page shows a banner with an **Open FTMO terminal** button (`POST /api/terminal/open`, same-origin JSON).
  - ChartLab keeps running. priceData's live layer:
    - re-attaches within seconds;
    - catches up the missed minutes once two reads agree;
    - fills minutes the terminal downloads late;
    - replaces revised ones.
  - The page reloads a chart whose symbol changed behind its newest bar (`rev`).
  - The alert engine checks bars inserted or revised behind its cursor and marks those messages **LATE**.
  - The "live feed DOWN" message says to open the terminal.
- **Drawings and layout are never lost silently.** Owner: "auto save of the drawings", "haven't saved chart drawings
  or changes before closing the tab".
  - Every change is kept in this browser at once (localStorage) until the server confirms it.
  - A failed save is retried after 2, 5 and 10 s. The status-bar badge shows **✓ Saved / Saving… / ⚠ Not saved**;
    click it to retry.
  - The page saves when the tab is hidden or closed (keepalive). Closing a tab with an unsaved change asks first.
  - A change the server never got comes back when the page opens again in the same window, and is saved. If the file
    changed meanwhile, the conflict banner offers the choice.
  - Practice journals are covered too.
- **Favourite tools bar.** Owner: "essential drawings", "favourite feature to only show which drawings i
  favourited".
  - A floating, draggable bar of favourite tools. It starts with the essentials: trend line, horizontal line,
    horizontal ray, vertical line, rectangle, fib retracement, long / short position, text and price range.
  - A ☆ / ★ in every tool menu adds or removes a tool.
  - The ★ button in the tool strip shows or hides the bar. Right-click it for the list or "Back to the essentials".
  - Kept in `layout.json` (`favTools`).
  - New keys: **Alt+T** trend line, **Alt+H** horizontal line, **Alt+J** horizontal ray, **Alt+V** vertical line,
    **Alt+F** fib retracement, **Alt+Shift+R** rectangle. Alt+R still resets the chart.

### Fixed (found by the real close / reopen run, 2026-12-04)

- **`/api/live` did not answer for more than 5 s** while priceData's live layer attached to the terminal that was
  starting: the attach held its lock. The attach now runs without the lock (priceData, with a test that fails on the
  old code).
- **A bar revised behind the alert cursor was never re-checked.** After the reopen, 19 crosses' 17:34 server minute
  (the one the terminal closed in) first came back without its last ~20 s, and was revised a minute later. A touch in
  those seconds would have been missed. Revised bars are now checked like inserted ones (marked LATE), and a bar that
  already fired never fires again; there is a planted control.
- **Closing ChartLab's window could block the next start.** The killed writer leaves its lock, and Windows may give
  its pid to another process. priceData now takes such a lock over.

### Tests

- `tests/test_live_resume.py`:
  - the popup;
  - opening the terminal and its API;
  - change times in UTC;
  - alerts on inserted and on revised bars, each with a planted control;
  - the page banner and the reload, also with a planted control.
- `tests/test_saves_favourites.py`, in headless Edge on real EURUSD:
  - a failed save is kept, the tab asks before closing, and the retry lands in the file;
  - the restore and the conflict "Keep mine";
  - favourites kept in `layout.json` across a reload, the bar arms its tools, and the Alt keys.
- The launcher's Cancel / No / already-running branches, and its real dialog under Windows PowerShell 5.1.
- Suite: 277 tests.

## [0.7.0] - 2026-12-04

### Added

- **Live mode** (owner, 2026-12-03/04: a live feed for the alerts; the reader "in pricedata only"; "sync it
  accordingly rather than when refresh it replaces"; the refresh "as it is currently"; "intrabar as it touches").
  `python run.py serve --live` runs priceData's live layer (`price_data/live.py`: the one read-only reader of the
  owner's RUNNING FTMO terminal; it never starts one) inside the server. `pricedata.live_module` / `live_extension`;
  `feeds.PriceDataFeed(live=)` splices the live bars onto every frame (native and built timeframes, complete bins only;
  only the small tail is re-spliced when the live file changes), and adds `forming(symbol, tf)` (the bar still forming
  on any timeframe = the frame's M1 of its bin folded with the terminal's forming minute), `tick`, `live_status`,
  `live_bars` and `quotes`. New routes `/api/live` and `/api/quotes`; `/api/info` says `live`.
- **Alerts in real time**: the engine checks every second in live mode; `trigger` = `touch` (default: the M1 bar still
  forming, fires as price touches, once per bar, never again when that bar completes) or `close`; the dialog offers
  both. **Feed health**: the live layer down or stale for a minute sends one "live feed DOWN" and one "back" message
  on the active alerts' channels. Messages say whether they fired intrabar and that the bar came from the live layer.
- **The page in live mode**: every chart that shows the newest bars polls `/api/live` about once a second, updates the
  forming bar in place and appends bars that complete; a **● LIVE** badge (state, account, integrity in its tooltip),
  `LIVE` in the legend, faster alert-event polling, and the watchlist on the live BID (every 5 s).

### Fixed

- **An alert could fire on a touch made before it existed.** `since` is the minute an alert is made in, and its high /
  low so far counted. Seen on the first real run: an "at or below" alert fired 2 s after it was made, on that minute's
  earlier low. Alerts are now **armed** when created, resumed or moved. On the minute that holds that moment, only
  price seen after arming counts: a high / low beyond those at the engine's first look, and the closes since. A cross
  is measured from the price at arming. Without that first look (no live layer, or the minute already over) the
  minute is skipped, so without `--live` the first bar checked is the next one, as the docs always said. A moved
  drawing re-arms its alert.
- The engine's status reports the interval it really uses (1 s in live mode).

### Tests

- `test_live_feed.py` (13):
  - on real EURUSD cut 4.5 days before its end, the live frames equal priceData's NATIVE M1, M5, M15, M30, H1, H4,
    D1, W1 and MN bar for bar, and a built H2 equals the uncut build;
  - the forming bar = a brute-force fold;
  - touch timing equals an independent walk (dense and sparse checks); a planted look-ahead fires early and is
    caught; close-trigger alerts wait for the complete bar;
  - arming, with a planted control: the old minute-floored rule fires on the pre-arming high;
  - feed health; `/api/live` and `/api/quotes`;
  - the page in headless Edge follows a growing live layer on M5 and H1: its bars always equal the feed's bars plus
    its forming bar, and the badge shows the state.
- priceData's own `tests/test_live.py` (18) tests the writer.
- Suite: 260 tests pass.
- Real run on the FTMO terminal (account 1515290012):
  - the page followed the live layer: 9 forming-bar states in 25 s, equal to the feed;
  - three of four alerts set 1-3 points from the price fired intrabar on real touches, the earliest within about a
    second;
  - the watchlist matched the chart.

## [0.6.0] - 2026-12-03

### Added

- **Alerts** (owner, 2026-12-02: "an alert system where if we are running the chart and set an alert it could send to
  my telegram or email or something"). `alerts.py`: a store (`workspace/alerts/`), an engine thread on priceData M1 BID
  bars (re-read on a file change; close alerts only on complete bars), and senders for Telegram, SMTP e-mail and
  webhooks (JSON, Discord, Slack, ntfy). Level, trend-line (follows its drawing) and zone alerts; once or every time
  with a cool-down; expiry. The page: Alert dialog, right-click, an Alerts tab (pause, delete, log, channels with
  *Send test* and *Find my chat id*), alert lines on the chart, a desktop notification and a sound. Secrets stay in a
  git-ignored file or the environment and are never returned to the page or written into errors.
- **Session boxes** (Tokyo, London, New York, Sydney; each market's local time, DST included) and **previous day / week /
  month high-low** on the FTMO server calendar, drawn in the chart's own render pass; causal in replay.
- **Replay scrub slider** (500 bars of the active chart, or a day to a year) and **practice trades** in replay: market /
  limit / stop with stop and target, walked on priceData M1 BID with priceData's FTMO costs (spread once, commission
  on both deals at the fill price, slippage per market fill), net R, stats and a journal in `workspace/practice/`.
- **Look and View**: dark / light theme, colours, grid, crosshair, font, price-scale side, watermark, legend; a View
  menu to show or hide grid, drawings, indicators, sessions, levels, alerts, trades, the setup overlay; a right-click
  menu; a PNG screenshot; maximise one chart of a layout (Alt+Enter).
- **Simultaneous edits**: drawings carry a revision; a save over a newer one is refused (409) and the chart offers keep
  mine / load theirs / merge; other windows editing a symbol show a notice.
- **More bars on a chart**: 500k / 300k / 200k / 120k by layout (a setting up to 2 million; about 1 KB a bar, measured:
  364,403 EURUSD M5 bars = 365 MB of heap, loaded in 5.5 s), pages sized by the zoom (up to 100k), *Load all*.
  `/api/bars` returns `total`; `/api/costs` returns `commission_line` (commission in pips at any price, equal to
  priceData's `commission_pips`).
- Tests: `test_alerts.py` (15: the engine equals a brute-force walk on real M1 / H1; fake Telegram / webhook / SMTP, no
  real message), core node tests 17 (server clock, sessions across London DST, levels with a planted-leak control,
  practice fills / exits / costs, cut tests), page tests 11 -> 17 (look and visibility, sessions and levels against
  priceData D1 / W1 and causal in replay, the scrub slider cut test, a practice trade against an independent M1
  re-walk, alerts from the page incl. a drawing link, the conflict banner and merge).

### Changed

- The global notes and seven engulfingCore scripts used `sys.path.insert(0, r"C:\personalCode")` for ChartLab; the
  folder that contains it is `C:\personalCode\tradingProjects` (engulfingCore's copies left for the owner to commit).

## [0.5.0] - 2026-12-02

### Added

- **Workstation** (owner, 2026-12-02: "an advanced charting tool replacement of TradingView", then: the local
  workstation, keep making frozen static pages, a setups list that shows a clicked setup on the chart, "the best of the
  best" library, "multi screen or multi chart on one screen"). `python run.py serve` starts a local server
  (`server.py`, 127.0.0.1 only, Host / Origin checked) with a priceData feed (`feeds.py`) and a new page
  (`assets/workstation/`): any of 33 symbols on 21 timeframes (MT5's M2..H12 built from M1 on the FTMO server clock),
  paging both ways, six chart styles, Lin / Log / %, MYT / UTC, ten indicators in panes, 71 drawing tools saved per symbol
  in UTC, a position tool with the net R after priceData's costs, 1 to 8 charts on a screen with sync, synced extra
  windows, causal multi-timeframe bar replay from M1, a setups panel and Export to a static page. README "Workstation".
- `pricedata.BUILT_RULES` / `BUILT_SEC`: `aggregate_m1` and `bin_end` also build MT5's M2 M3 M4 M6 M10 M12 M20 H2 H3 H6
  H8 H12.
- Vendored for the workstation only: lightweight-charts 5.3.0 (Apache-2.0) and lightweight-charts-drawing 0.11.2 (MIT),
  chosen on a benchmark on real EURUSD M1 (docs/WORKSTATION_PLAN.md). The static viewers keep lightweight-charts 4.2.0:
  engulfingCore's pages call its v4 API through `ChartLab.api()`.
- Tests: `test_workstation_server.py` (16), `test_workstation_page.py` (11: headless Edge through the real server, the
  replay cut test M5..MN across both US DST switches with its audit power, drawings in UTC, setups, export, a second
  window; node: indicators causal with a planted leak, values equal a pandas reference with planted defects caught).
  Suite 198 -> 225.

### Fixed

- README and `docs/AI_INTEGRATION.md`: the folder that contains `chartlab` is `C:\personalCode\tradingProjects`, not
  `C:\personalCode`.

## [0.4.3] - 2026-10-29

### Added

- **Level-line zones** (engulfingCore owner, 2026-10-29: "the yellow line showing screenshot entry please make it
  thinner"). A zone with `style: "line"`, or one whose `low` equals its `high`, is one price level: both viewers draw a
  single stroke of the zone's `width` (default 1 px; 0.5 px in the review theme) and no fill. A zero-height zone used to be
  stroked as a rectangle — two edges about a pixel apart — which read as a thick band. `style` must be `"box"` or
  `"line"` and `width` more than 0 and at most 6 px (`zones_from_rows` raises, `validate` reports). `debug().painted.zones`
  carries `style` / `width` for a line. Tests: `tests/test_level_lines.py` (spec checks + both viewers in headless Edge).

## [0.4.2] - 2026-10-13

### Changed

- **Soft magnet reach 6 → 20 px** (owner, engulfingCore session 29: "the 6 pixel is too close, maybe make it 20px").
  The crosshair stays free and snaps to the hovered candle's high, low or close when the pointer is within 20 screen
  pixels of one (spec `magnetPx` / `chart.spec(..., magnet_px=)` / `?magnet=<px>` still override it; `0` = never).
  The viewer test now checks the 20 px reach: 15 px off the close snaps, half-way between close and high stays free.

## [0.4.1] - 2026-10-13

A free crosshair with a soft magnet, and clearer zone boxes (owner, engulfingCore session 28).

### Changed

- **Crosshair: free, with a soft magnet.** The viewer used lightweight-charts' Magnet mode, which pulled the
  crosshair to the candle's close at all times ("the cross hair is sticking to the price close, need it to be
  free so i can glance the area which price moves"). It now follows the pointer and snaps to the hovered
  candle's high, low or close only when the pointer is within `magnetPx` screen pixels of one (default 6;
  spec `magnetPx`, `chart.spec(..., magnet_px=)`, `?magnet=<px>`; `0` = never snaps). A **Magnet** box in the
  toolbar turns the snap off and on (remembered). The status bar and the price-axis label show the snapped price.
- **Zone boxes clearer.** The fill is a little more opaque (0.22, was 0.12; spec `zoneOpacity`,
  `chart.spec(..., zone_opacity=)`, or a zone's own `opacity`), the border is drawn at 0.85 (was 0.6) and the
  label solid. An `rgb(...)` / `rgba(...)` colour is now parsed: before, it was used unchanged for the fill,
  the border and the label, so a zone handed in as `rgba(..., 0.16)` (engulfingCore's setup pages) had a border
  and label as faint as its fill.

### Added

- `window.ChartLab.debug()` gives `crosshair` (`{time, y, pointer, price, snapped}`), `magnetPx`, `magnetOn`,
  `zoneOpacity`, and each painted zone's `fill` / `line` colours. Tests: the snap through the chart's own mouse
  handler (high / low / close within 6 px, free in between and 12 px off the close, `magnet_px=0`), the zone
  alphas (rgba and hex colours, page and zone opacity), the new spec fields' checks.

## [0.4.0] - 2026-09-27

FTMO bars and costs from priceData only (clean years, pre-clean years opt-in and labelled, costs
from `COST_MODELS`), a data badge on every page, overlays that stay on their price and time, and
the fixes for the 2026-09-23 System 3 page issues.

### priceData is the one source of FTMO bars and costs (owner rule 2026-09-26; switched 2026-09-27)

- **Clean years only.** Pages use priceData's `data/clean` (its verified-clean years, from
  `clean_from` = 2022-01-01); a `start` before it raises a `DataWarning` saying what was left out.
  `pre_clean=True` / `--pre-clean` (`load_frame`, `build_spec`, `chart`, `setup`, `rows`) adds, for
  context only, the earlier years whose *prices* priceData verified (`pricedata.pre_clean_from`: FX
  from 2020-01-01, GBPUSD from 2019-01-02; none for XAUUSD/XAGUSD/BTCUSD). The repaired years before
  them are never loaded, and the page labels pre-clean bars. Checked on the real data: those years
  match M1 on M5…MN (48 frames), and priceData's M1 detectors find no day or hour aggregate there
  (positive control: 256 / 3,826 on the raw 2019 / 2021 dumps).
- **priceData's own verdict is read** from its manifest (`pricedata.verification_status`,
  `describe_verification`): a failed or missing `htf_verified` raises a `DataWarning`. A short window
  that M1 cannot check on W1/MN is covered by that verdict (`covered_by_pricedata`), so it no longer
  reads "NOT verified"; a missing M1 file still does.
- **Data notes on the page** — spec field `notes` (`chart.notes_from_rows`; text or `{level: info|warn,
  text}`), a footer badge (`✓ Data` / amber `⚠ Data: N warnings`) that lists them when clicked.
  `build_spec` writes them (`pricedata.page_notes`); `setup` / `rows` write each page's own (its bars'
  M1 check, a pre-clean label only where the page shows pre-clean bars); Dukascopy pages say they are
  not FTMO data, and FTMO bars read from a file say they are not priceData's. Closes the known limit
  "data warnings go to the terminal only".
- **Costs from `COST_MODELS`.** `CostConfig` fields left at `None` are filled from priceData's
  `COST_MODELS` for its `symbol` (`config.ftmo_costs`, `pricedata.cost_model`, `pricedata.package`):
  no copied cost number is left in ChartLab. The XAUUSD values are unchanged (0.0007 %/side, $0.05
  slippage, swap −83 / −8.3). FX symbols get their flat $/lot commission; non-USD-quoted symbols and
  BTCUSD's percent-of-price swap are refused (the engine books USD with a fixed swap per night).
- **`backtest --source ftmo --symbol …`**: the legacy demo runs on priceData's clean years (ask = BID +
  priceData's spread) and prints the costs it used. It had never run end to end before; it now does
  (XAUUSD 2022-01 → 2026-09 in ~20 s; commission and swap totals reconcile by hand). Never quote it.
- `rows` names `--pre-clean` when a row falls before the clean data.

### Fixed (2026-09-27)
- **Zones, trades and drawings drifted off their price and time on zoom / pan** (reported on generated
  setup pages: "the drawn zone moved away and came back only after resetting the drawings"). They were
  painted on a canvas over the chart, repainted on the time-range event — which fires before the price
  axis re-scales — and never on a price-axis drag or zoom, which fires no event. They are now painted
  inside the chart's own render pass (a series primitive, lightweight-charts 4.2 `attachPrimitive`),
  with the scales of the frame being drawn, so they cannot drift. Measured on one probe: the old viewer
  was 338 px off after a pan/zoom, 126 px after a price-axis change and 2,190 px after a timeframe
  switch; the new one 0 px (`tests/test_viewer.py` `TestOverlaysStayPut`, which also draws a rectangle
  with the Rectangle tool). The `#overlay` canvas is now only the drawing tools' input layer.
- **A timeframe switch kept the bar numbers, not the time window** (bars 40–160 of M15 became bars
  40–160 of H1, days later). It now opens on the bars that contain the old window, at least 20 wide.
- **`bars="m1"` no longer shows the bar still forming** when M1 ends inside it: bins that end after
  `pricedata.complete_until` (the latest end of any native bar — priceData's dumper writes only complete
  bars — or the minute after the last M1 bar) are dropped. On the real data the newest M1-built bar now
  equals the native newest bar on all 9 symbols × M5…MN; a native file with a hole at its tail does not
  pull the cut-off back.

### Added (2026-09-27)
- `window.ChartLab.frame()` (a Promise resolved after the chart has painted the overlay again),
  `ChartLab.api()` (`{chart, series}`), and `debug().now` (where each zone / trade / drawing belongs
  under the current scales, to compare with `painted`, which now also lists `drawings`).
- `tests/test_viewer.py` runs `requestAnimationFrame` on a 16 ms timer: headless Chromium under a
  virtual-time budget stops producing animation frames after load (measured), and the chart paints in them.

Fixes for the issues found generating 80 System 3 setup pages on 2026-09-23 (`todo.md`).

### Fixed
- **Overlays off the timeframe's grid were silently not drawn.** A trade or zone time that is not a
  bar of the timeframe on screen (an M1-precise fill on an M15 page, an M15 entry on the H1 button)
  is now drawn at the bar that contains it; the Trades drawer keeps the exact minute. A zone that
  starts before the page and ends after it is drawn across it (it vanished), and an open trade whose
  entry has scrolled off the left keeps its line.
- **Short windows opened squeezed into the right of the chart** ("opens fully zoomed out"): the
  initial fit only ran when bars were off screen, which a ~105-bar window never is at the default
  7 px per bar. The page now re-applies its opening view until the chart's width settles and keeps
  the time range on resize.
- **`net` was always printed as dollars** (−1.07 R read `−$1`). See `netUnit` below.
- **Zone labels ran past their box.** They are cut to the box with `…`; the full label shows in the
  status bar when the cursor is inside the zone.
- **Legacy engine swap timing.** Swap was charged only on a bar stamped exactly 00:00 of the data
  clock (UTC on Dukascopy frames), tripled on the Tue→Wed night, and never at all on FTMO gold
  (no bar at 00:00 server: break 23:50–01:05). It now rolls over at **00:00 FTMO server time** —
  one night per weekday that ends with the position open, ×3 for Wednesday's (Wed→Thu, tester-verified
  XAUUSD −83 → −249), none at the weekend — and is charged before the bar's orders, so a position
  closed at the first bar after the rollover pays it and one opened there does not.
  `BacktestConfig.data_clock` (`"utc"` default, `"ftmo"`) names the bars' clock.

### Added
- Spec field **`view`** `{from, to}` (UTC): the time range a page opens on (`chart.norm_view`,
  `spec(view=)`, `pricedata.build_spec(view=, clock=)`). Setup pages open on their pre/post window.
- Trade field **`netUnit`**: `"$"` (default), `"R"` (`−1.07R`) or `"pips"` (`+12.3 pips`); rows take
  `net_unit`. Unknown units are refused (`chart.norm_net_unit`).
- **Pages built from M1** — `pricedata.load_frame(..., bars="m1")`, `build_spec(bars="m1")`,
  CLI `--bars m1` on `chart` / `setup` / `rows`: every timeframe aggregated from priceData M1 on the
  FTMO server clock (MT5's grid, priceData's own rules), then converted to UTC.
- **Native bars checked against M1 by default.** `pricedata.check_vs_m1` reports missing, mismatched
  and orphan bars against the M1 build (no M1 file = "NOT verified", never clean); `build_spec` raises
  a `pricedata.DataWarning`, and `setup` / `rows` print it over the bars the pages show with the number
  of pages affected. `verify_m1=False` / `--no-m1-check` turns it off. On real data it reproduces
  priceData's `verify_htf_vs_m1.py` count for count (EURUSD M30 65 / H1 32 / H4 8 missing from
  2026-09-21, GBPUSD 82 / 41 / 10, USDJPY H1 41 / H4 10, a wrong D1 bar on all three) and finds 2025
  clean on every timeframe.
- `setups.page_windows`: the bars each setup page shows per timeframe (same cut as `slice_spec`).
- `window.ChartLab.debug()` reports `painted` (the trades and zones actually drawn, with x positions),
  `view`, `width`; `window.ChartLab.setTF(tf)`.
- `tests/test_viewer.py` loads pages in headless Edge/Chrome and checks what is drawn (skipped without a
  browser; `CHARTLAB_BROWSER`); `tests/test_engine.py` covers swap timing in both clocks.

### Changed
- Legacy backtest cost defaults (`CostConfig`) are now FTMO's measured XAUUSD costs: commission 0.0007 % of notional
  per side (new field `commission_pct_side`, added to the flat `commission_per_side_per_lot`), slippage $0.05 per fill,
  swap -83 / -8.3 USD per lot per night. Source: FTMO account probe 2026-09-18 and MT5 tester cost probe 2026-09-23
  (`testEGEA/results/mt5/egbook_costprobe.csv`). The engine is still a demo. *(Superseded 2026-09-27: these were
  hand copies; `CostConfig` now reads them from priceData's `COST_MODELS`, above.)*
- ⚠ A cost file saved before `commission_pct_side` existed gets the 0.0007 % default **added** to its flat
  commission; `CostConfig.from_json` now warns. FX files should set `commission_pct_side: 0` and
  `commission_per_side_per_lot: 2.5`.

## [0.3.0] - 2026-09-20

Usable from other systems on FTMO or Dukascopy data: UTC inside, Malaysian time on screen,
and 5-digit FX fixed.

### Added

- **Two sources, identified and converted to UTC** (`sources.py`). `ftmo` (priceData) labels are
  FTMO server time - UTC+2, UTC+3 during US DST - and are converted to true UTC; `dukascopy`
  is already UTC. `detect` / `resolve` identify a frame from its tag, column shape, then a
  weekend fingerprint, print the evidence, and refuse to guess (`--source auto`, `--assume`).
  The rule was verified against real Dukascopy H4 at the same UTC instant (XAUUSD 0.79 % of the
  bar range over 9,905 buckets; in the US/EU-DST-disagreement weeks 0.69 % vs 20.0 % for the EU
  rule on GBPUSD) and against every D1 bar of all 9 symbols opening at 17:00 New York.
- **Malaysian time as a display overlay.** The page opens in MYT (UTC+8) with MYT | UTC buttons;
  `?tz=UTC`, the spec's `tz` field and a remembered choice pick the zone. The data is never
  shifted. New spec fields `tz` and `source`; `chart.to_iso(seconds, tz, suffix)`.
- `clock` (`ftmo` | `utc` | `myt`) is **required** wherever times are handed in with a source's
  bars - `pricedata.build_spec` trades/zones/equity, `setups_from_rows`, `--clock` - because a
  wrong guess is a silent 2-3 hour error. Zone-carrying times (`...Z`, `+08:00`) are absolute.
- `pricedata.py`: strict loader + `build_spec` for the clean bars in `C:\personalCode\tradingProjects\priceData`
  (native timeframes, `PRICEDATA_ROOT` / `root=`). Refuses unsorted, duplicated, NaN,
  incoherent-OHLC or timezone-aware files, and re-checks after the UTC conversion.
- `precision` spec field (0-8), inferred from the bars (`chart.infer_precision`) and used
  for the price axis, legends, trade labels and indicator series.
- `setups.setups_from_rows` + `python run.py rows`: setup pages from another system's rows,
  with wrong-side stop/target, missing fields/clock, duplicate ids and out-of-range triggers
  refused by name. `--extra-tfs` adds timeframe buttons cut to each setup's window.
- `chart`/`setup`/`rows` accept `--source ftmo|dukascopy|auto`, `--symbol`, `--root`, `--tz`,
  `--extra-tfs`; `chart` adds `--max-bars`; `setup`/`rows` accept an absolute `--out`.
- `export.ohlc_columns` / `export.to_bid_frame`: priceData (`Open/High/...`), lowercase and
  `bid_*` frames all work. 80 new tests (130 total), including bar-for-bar checks against the
  real priceData parquet and the FTMO->UTC rule against the real Dukascopy library.

### Changed

- **All times in a spec are true UTC.** (Not yet released, so nothing to migrate.) Bars from
  priceData are converted; setup ids built by the finders carry UTC stamps; CLI `--start/--end`
  are UTC.
- Compact encoding stores prices at `10**precision` with the scale in the block (`s`)
  instead of a fixed `1e4`; lossless for FX, and BTC no longer overflows above 214,748.
  Overflow raises `ValueError` instead of a bare `struct.error`. Pages from 0.2.0 still decode.
- `setups` no longer hard-codes `XAUUSD` or 0.5 lots; the symbol comes from the setup or
  `--symbol`, and lots are shown only when given. Catalog and page titles show times in the
  display zone and escape labels.
- `backtest` prints a warning: legacy Dukascopy XAUUSD only, costs are not the measured FTMO costs.
- `--source pricedata` is now `--source ftmo` (the old name still works).

### Fixed

- **5-digit FX was unreadable and distorted.** The viewer showed 2-3 decimals on the axis and
  legends (`1.146`), and the exporter and compact encoder rounded to 4 dp - one whole pip - which
  altered 45% of EURUSD M15 candle bodies by more than 20%. Setup finders rounded entry, stop,
  target and zone edges to 4 dp the same way.
- `export.bars_block` raised `KeyError: 'open'` on priceData frames.
- Docs: removed "the viewer has no volume pane" and "round prices to 4 decimals", the reference
  to a non-existent `configs/`, and `python3` spellings that do not work on Windows.

## [0.2.0] - 2026-09-18

Hardening pass plus optional volume and oscillator indicators.

### Added

- Volume histogram in the viewer, shown only when a timeframe carries a
  `volume` series; `chart --volume` includes it from the pipeline.
- RSI and MACD indicator types, computed by the viewer on their own price
  scale; `parse_indicators` accepts `RSI14` and `MACD`.
- `from-csv` accepts `--zones`, `--stats` and `--inds` so the standalone CLI
  can build fully annotated pages.
- Print stylesheet that hides the toolbar, footer and drawer.

### Changed

- `validate` now rejects null/NaN OHLC, duplicate timestamps, and equity or
  indicator length mismatches instead of letting the viewer fail.
- `encode_block` raises clear errors for null/NaN prices and out-of-range
  timestamps.
- `parse_indicators` no longer crashes on bare `SMA`/`EMA`, maps `MA50` to
  `SMA(50)`, and reports unsupported names.
- `bars_from_csv` names missing columns instead of raising `IndexError`.
- `gallery` escapes its title/subtitle; the viewer escapes legend text.
- Viewer color helper passes non-hex colors through instead of producing
  invalid `rgba(NaN,...)`.

## [0.1.0] - 2026-09-16

Initial public release: a lean, dependency-light toolkit for turning real
market bars and backtest output into self-contained, offline HTML charts.

### Added

- `chart.py` - a single-file, standard-library-only spec-to-HTML renderer plus
  `render`, `validate`, `from-csv` and `loader` subcommands. The JSON spec is
  the stable integration contract.
- Backtest engine (`engine.py`, `strategies.py`, `metrics.py`) driven by
  precomputed indicators and cost models, with MT5-compatible semantics
  (closed-bar signals, next-bar fills, intrabar SL/TP, daily swap and
  mark-to-market equity).
- `setups.py` catalog/multi-page rendering that shares a single vendored
  `lib/` directory across nested output folders.
- `chart.normalize()` - coerces raw specs (ISO timestamps, compact OHLC keys,
  trade/zone aliases) into canonical form; applied automatically by
  `render`, `validate` and the CLI.
- Stats panel: `chart.stats_from_rows()` and `export.stats_block()` render a
  tone-aware metrics panel (list, mapping or tone-alias inputs).
- Trades drawer: lazily renders large trade tables in 250-row chunks, with
  hover highlighting and click-to-zoom on the chart.
- Runtime loading: `chart.render_loader()` and `chart.py loader` emit a page
  that fetches its spec from a URL (`?spec=` override supported).
- Compact payloads: `chart.encode_block()` and `render(..., compact=True)`
  base64-encode time/price integers for roughly 3x smaller JSON, decoded
  transparently by the viewer.
- Standard-library-only test suite (`tests/test_chart.py`, 33 tests).

### Notes

- The viewer vendors Lightweight Charts and opens zoomed out on every page.
- Volume is omitted from the payload by default; enable with
  `include_volume=True`.
- Readable JSON remains the default payload format; compact encoding is
  opt-in.

[Unreleased]: https://github.com/Jasoncoolboy/chartlab/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/Jasoncoolboy/chartlab/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Jasoncoolboy/chartlab/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Jasoncoolboy/chartlab/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Jasoncoolboy/chartlab/releases/tag/v0.1.0
