# ChartLab

Review charts: [shared navigation and presentation](docs/REVIEW_NAVIGATION.md) documents free panning, embedded timeframe controls and the opt-in `reviewPresentation` theme.

ChartLab turns a plain JSON description of price data into an **offline, interactive,
TradingView-style HTML chart** — no CDN, no network, no server required.

It comes in three layers:

1. **The generator** (`chart.py` + `assets/`) — standard library only. Copy these two
   things into any project and you can emit charts. See
   [`docs/CHART_SPEC.md`](docs/CHART_SPEC.md) and
   [`docs/AI_INTEGRATION.md`](docs/AI_INTEGRATION.md).
2. **The data adapters** (`sources.py`, `pricedata.py`, `export.py`, `setups.py`) — read
   the two data sources this research uses, **FTMO** (`C:\personalCode\tradingProjects\priceData`) and
   **Dukascopy**, identify which one a file is, convert everything to true UTC, build
   charts and per-setup pages, and turn **another system's setup rows** into pages.
   Requires `pandas`, `numpy`, `pyarrow`.
3. **A legacy research pipeline** (`data.py`, `dukascopy.py`, `engine.py`, `strategies.py`,
   `metrics.py`) — a backtester demo on Dukascopy XAUUSD or priceData FTMO bars. Its costs are read
   from priceData's `COST_MODELS`, but ⛔ do not quote its numbers (see [Legacy pipeline](#legacy-pipeline)).

## Time: UTC inside, Malaysian time on screen

**Everything inside ChartLab is true UTC** — every frame index, every spec time, every setup.
Session timings (Asia / London / New York) are UTC based, so a downstream system can do
`df.index.hour` on a ChartLab frame and mean it. **Malaysian time (MYT, UTC+8, no DST) is only
a display setting**: the page opens in MYT and has **MYT | UTC** buttons in the toolbar. The
data is never rewritten; switching only changes how the axis, crosshair, trades drawer, header
and footer show times (the footer names the zone). `?tz=UTC` in the URL opens it in UTC, the
spec's `tz` field sets the starting zone, and the viewer remembers the last choice.

| source | how it is recognised | labels in the raw data | ChartLab does |
|---|---|---|---|
| **`ftmo`** (priceData) | `df.attrs['source']`, `SpreadPts` column | FTMO server time: **UTC+2, UTC+3 during US DST** | converts to UTC |
| **`dukascopy`** | tag, `bid_*`/`ask_*` columns, website CSV `Gmt time`, weekend fingerprint | UTC | nothing |

**The FTMO rule** — server time is UTC+3 from the 2nd Sunday of March 07:00Z to the 1st Sunday
of November 06:00Z, UTC+2 otherwise (FTMO follows the US calendar: its daily bar opens at 17:00
New York). It was checked, not assumed: converted FTMO H1 matches **real Dukascopy H4 at the
same UTC instant** to 0.79 % of the bar range (XAUUSD, 9,905 buckets); in the weeks where the
US and EU DST calendars disagree it is 0.69 % off against 20.0 % for the EU rule (GBPUSD);
and every converted D1 bar of all 9 symbols (~2,000 each) opens at exactly 17:00 New York.
`tests/test_sources.py` re-runs all three.
A single time handed in (a setup row, a trade, a zone) takes a scalar path without pandas since v0.14.0
(publishing 5,000 FTMO-clock setup rows: 10.9 s -> 0.19 s); the same file proves it equal to the vectorised rule on
every 15-minute label 2019-2027 and every minute around each switch.
BTCUSD trades through the switch weekends, so its few switch-hour bars that land on one UTC
stamp are merged (counted in `df.attrs['utc_conversion']`), never dropped.

**Times you hand in carry a clock too.** Trades, zones, equity and setup rows have times, and
a wrong guess is a silent 2–3 hour error, so `clock` is **required** whenever you pass any:
`ftmo` (FTMO server time — what an FTMO-based system's own timestamps are), `utc`, or `myt`.
A time that carries its own zone (`…Z`, `+08:00`, an aware datetime) is absolute and unaffected.

### Identifying FTMO vs Dukascopy

`--source auto --data FILE` (or `sources.detect(df)` / `sources.resolve(df)`) reads, in order:
an explicit tag → the column shape → a **weekend fingerprint** (FTMO server-time labels of
FX/metals never fall on a Sunday — 0.00 % across the 8 FX/metal symbols at every timeframe M1–D1; UTC labels do,
the Sunday-evening open — 3.2 % of H4 and 16.6 % of D1 bars in real Dukascopy data), and prints
the evidence. It **never guesses silently**: a tag-less frame that only looks like a weekday-only
feed, crypto (which trades weekends) and weekly frames give no answer and are refused with
`--assume ftmo|dukascopy` as the way out. A declared source that contradicts a tagged frame is
refused, and a frame already converted to UTC is never converted twice.

## What the chart page gives you

- Candlesticks across multiple timeframes with a timeframe switcher.
- **MYT / UTC display switch** (see above).
- Prices at the instrument's own precision — 5-digit FX, 3-digit JPY, 2-digit gold —
  inferred from the bars, or set with the spec's `precision` field.
- A **free crosshair with a soft magnet**: it follows the pointer, and snaps to the candle's high, low
  or close only when the pointer comes within 20 pixels of one (spec `magnetPx`, default 20; `?magnet=0`
  in the URL or the **Magnet** box in the toolbar turns the snap off; the box is remembered).
- Trades (entry/exit, SL/TP, P/L in `$`, `R` or pips) and rectangular **zones** drawn on the price
  axis (fill opacity: spec `zoneOpacity`, default 0.22, or a zone's own `opacity`; the border stays
  strong whatever alpha the zone's colour carries). A trade or zone time that is not a bar of the timeframe on screen (an M1 fill on an M15
  page, an M15 entry on the H1 button) is drawn at the bar that contains it. Zone labels are cut
  to the box; the full label shows in the status bar under the cursor.
- Provider indicators (SMA / EMA / Bollinger / RSI / MACD) as toggle chips — never user-added.
- Optional metrics panel (`stats`) and a **Trades** drawer listing every overlay trade.
- A **data badge** in the footer (spec `notes`): what the bars are and how they were checked —
  `✓ Data` when every note is informational, amber `⚠ Data: N warnings` when one warns (bars that
  disagree with M1, a failed priceData verification, pre-clean years on the page). Click it for the list.
- Optional equity pane synchronised with the main chart.
- Optional volume histogram, shown only when the spec carries a `volume` series.
- Three drawing tools: **Hand**, **Rectangle**, **Horizontal line**. Zones, trades and drawings are
  painted inside the chart's own frame, so they stay on their price and time through any zoom, pan,
  price-axis drag or timeframe switch; a timeframe switch keeps the time window on screen.
- Opens fitted to its bars, or on the spec's `view` (setup pages open on their own window);
  scroll to zoom, drag to pan, arrow keys to step, **Fit** / double-click for every bar.
- Debug handle in the console: `window.ChartLab.debug()` (includes `tz`, `tzOffset`, the visible
  range, `painted` — the trades, zones and drawings actually drawn in the last frame, with their
  positions — and `now`, where they belong under the current scales);
  `window.ChartLab.setTF("H1")` switches timeframe; `window.ChartLab.frame()` resolves after the next paint.

## Workstation: a local TradingView-style desk (v0.14.0)

```bash
python run.py serve --open          # http://127.0.0.1:8765/ ; --port, --workspace, --root (priceData)
python run.py serve --live --open   # + live mode: the running FTMO terminal, charts and alerts in real time
```

**Desktop shortcut (v0.8.0).** The desktop shortcut **ChartLab** runs `scripts\ChartLab.ps1`. Make the shortcut once
with `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1`. The launcher:
- opens a new Edge tab if ChartLab already runs;
- warns when the FTMO terminal is not open. **Yes** opens it, **No** starts anyway (live starts by itself once the
  terminal is open), **Cancel** stops;
- starts `serve --live` in a minimized window, "ChartLab live" (close it to stop ChartLab);
- opens the page in Edge once it answers, or shows a popup with the reason.

While priceData is adding a symbol (or refreshing), the launcher does not offer the terminal: an **OK / Cancel** box says
"keep the FTMO terminal closed until it finishes" (OK starts ChartLab without it, v0.12.0).

Log: `workspace/launcher.log`. Switches for tests: `-Port`, `-Workspace`, `-PriceData`, `-Answer Yes|No|OK|Cancel`,
`-NoBrowser`.

A local server charts **any symbol priceData holds on any timeframe on demand** (34 on 2026-12-09: the first 33 and US100; and every one it adds: the
list is priceData's registry, `price_data/symbols.json`; the 26 timeframes in the menu, or any typed one), and the page talks only to
it. It listens on 127.0.0.1 only and checks the Host and Origin of every request. The static pages above stay as they
are; the workstation can freeze a chart into one (**Export**). Plan, library benchmark and status:
`docs/WORKSTATION_PLAN.md`.

| | |
|---|---|
| **Data** | priceData only: FTMO BID, the clean years from 2022 (the price-verified FX pre-clean years on request, labelled). Native M1 M5 M15 M30 H1 H4 D1 W1 MN, plus MT5's M2 M3 M4 M6 M10 M12 M20 H2 H3 H6 H8 H12 built from M1 on the FTMO server clock (server-midnight grid), and (v0.10.0) MN3 MN6 Y1 Y2 Y3 and any typed `M<n>` `H<n>` `D<n>` `W<n>` `MN<n>` `Y<n>` (`timeframes.py`: fixed anchors; minutes / hours restart at server midnight, `D<n>` counts trading days from a fixed Monday, calendar days for BTCUSD, `W<n>` weeks from a fixed Sunday, `MN<n>` months from year 0, `Y<n>` years divisible by n). **H4 on another broker's day** (v0.21.0): on H4 a selector beside the H4 button switches between FTMO's own H4 (17:00 New York), `H4@UTC` (Dukascopy, Binance, Exness: bars at 00:00, 04:00 ... MYT), `H4@EU` (XM) and `H4@CME` (17:00 Chicago), folded from the clean M1 by priceData's `price_data/clocks.py`; the axis keeps its zone. Scrolling pages bars in (3,000 a page, more when zoomed out, up to 100,000). A chart keeps 500,000 bars when it is alone on screen, 300,000 with two charts, 200,000 with up to four, 120,000 beyond (Settings > Data: up to 2 million; about 1 KB of browser memory a bar, measured); **Load all** (right-click) pulls a whole history that fits. The data badge carries priceData's verdict and ChartLab's M1 check. |
| **Charts** | candles and line as icons on the top bar, every type in its ▾ menu (bars, hollow, Heikin Ashi, area; v0.18.0) · price scale Lin (default) / Log / % and time zone MYT (default) / UTC (UTC inside) in ⚙ Settings, for every chart of the window (the scale also in the chart's right-click menu) · the side panel's width: drag its left edge (double-click: 260 px) · magnet (v0.8.1): weak (snaps within 20 px, Settings), strong (always), off; the crosshair and the drawing tools snap by one rule to the real BID open / high / low / close of the bar under the pointer (Heikin Ashi too), also while a tool is armed, where a ring marks the price the point will take; Ctrl flips it, Shift turns it off while placing |
| **Look and View** | ⚙ settings: dark / light theme, background, candle colours, grid (vertical / horizontal / colour), crosshair style, font size, price scale left or right, **layer order** (v0.8.1: drawings behind the price by default or in front of it; indicator lines in front of the price by default or behind it; the crosshair always on top) and the weak magnet's reach; saved per window and shared with the other windows. **View** turns on and off: grid, drawings, indicators, session boxes, previous-period levels, alert lines, practice trades, the setup overlay, the watermark, the legend. Right-click a chart: alert at that price, a horizontal line, buy / sell limit or stop in replay, copy the price, reset the view, hide drawings / indicators / grid, screenshot (PNG), maximise, settings. **Alt+Enter** maximises the active chart of a layout. |
| **Sessions and levels** | Tokyo, London and New York boxes (Sydney available) in each market's own local time, daylight saving included, on timeframes up to H1: the high-low of the bars that opened in the session; names, hours, zones and colours editable. Previous day / week / month high and low (PDH PDL, PWH PWL, PMH PML) on the FTMO server calendar (the day starts at 17:00 New York; W1 opens Sunday 00:00 server as MT5 builds it), up to H4 / D1 / W1. In replay both read only bars that opened before the cursor; a period counts once it has ended (node cut tests with a planted leak, page test against priceData's D1 / W1). |
| **Indicators** | SMA EMA WMA Bollinger Donchian on price; RSI MACD ATR Stochastic Volume in their own panes; parameters, colour, hide, remove; with Sync > Indicators & chart type (on by default, v0.8.1) every chart of the window gets the same indicators, chart type and scale, otherwise the dialog offers "Copy this chart's indicators to all charts". Computed in the page from the chart's bars: bar i reads bars up to i (node cut test with a planted leak), values equal a pandas reference on real bars. |
| **Drawings** | 71 TradingView-style tools from lightweight-charts-drawing: lines and channels, fib / Gann / pitchforks, patterns and Elliott waves, long / short position, ranges, anchored VWAP, volume profile, shapes, brushes, text. Undo / redo, Objects list (find, hide, lock, delete); right-click a selected drawing to bring it forward / to the front or send it backward / to the back (v0.8.1). **Style bar** (v0.19.0): click a drawing and a small bar floats over it with line colour, fill colour + opacity, text colour + size, line width, line style, lock, ⚙ and delete; ⚙ or a double-click opens every setting with a live preview (Apply, Cancel, Reset to default). New drawings of a tool start with the last style chosen for it (kept with the layout). **Timeframe and line** (v0.20.0): every drawing records the timeframe it was drawn on (the bar's chip, the Objects list, the settings title; older drawings say "not recorded"); the line has an opacity and, on shapes, an on / off switch, so a shape is line only, fill only or both. **Measure** (v0.19.0): Shift+click A (or the ruler on the tool bar, then a click); the box follows the cursor with the price change, %, pips, points, bars and time; a second click fixes B, a third click or Esc clears it; the magnet snaps both ends; nothing is saved. Saved per symbol in `workspace/drawings/<SYMBOL>.json` in **UTC**, so Python can read the zones you draw. |
| **Position tool** | target and stop in price, % and pips; the RR and the **net R after priceData's FTMO costs** (market entry: the target pays 1 market fill, the stop 2). The drawing library's own P&L (a walk on BID bars without spread or costs) is not shown. |
| **Layouts** | 1, 2, 2 stacked, 1 + 2, 3, 2 × 2, 3 × 2, 4 × 2 charts on a screen, and the triads D1·H4·H1, H4·H1·M15, W1·D1·H4. A chart a layout adds is a copy of the active chart (indicators, chart type, scale) on the next timeframe (v0.8.1). Sync crosshair, scroll / zoom, symbol, replay time, indicators & chart type. **New window** opens another window that stays in sync (a second screen). Each window keeps its own layout in `workspace/layout.json`. |
| **Replay** | click a bar or type a time, then play (0.5 to 10 a second) or step one bar of the active chart, or 1 / 5 / 15 / 60 minutes. One UTC cursor drives every chart and window; on every timeframe the bar still forming is built from the M1 bars that opened before the cursor. Indicators and setup marks see only what is known by then. Tested bar for bar against `pricedata.aggregate_m1` on M1 cut at the cursor, M5 to MN, across both US DST switches. The **slider** spans 500 bars of the active chart (or a day to a year) around the start: forward up to two days it folds the M1 bars in, further or backwards it rebuilds every chart at the new cursor (page-tested causal). |
| **Practice trades** | in replay, **Trade** tab or **Shift+B / Shift+S**: market, limit or stop orders with a stop (required, its R; empty = 2 × ATR14 in pips) and an optional target, in pips or prices; break-even, close, cancel. An order acts from the next M1 bar (the one opening at the cursor); fills and exits are walked on priceData's M1 BID bars with **priceData's FTMO costs**: the spread once (a long buys the ask, a short's stop and target trigger on the ask), commission on both deals at the fill price, slippage per market fill (stops and market orders), a stop wins a bar that holds both. Net R, win rate, PF and drawdown in the tab; the journal is saved in `workspace/practice/`. Going back in time saves the session and starts a new one (a trade cannot be taken twice). Page test: a trade's fill, exit and net R equal an independent re-walk of priceData M1. |
| **Alerts** | 🔔 **Alert**, right-click > Add alert, **Alt+A** (at the crosshair's price) or the **+** next to the price axis at the crosshair; a drawing's alert (right-click a line, ray, rectangle, fib or long / short position). **On** (v0.13.0): a price level, a trend line, a zone or rectangle (inside / outside its own time span, or price only), a fib level, a position's entry / stop / target; an **indicator** (price crossing an EMA, SMA, Bollinger band, ..., an indicator crossing a value such as RSI 70, or two lines crossing, judged when a chosen TF's bar closes, with the chart's own maths: `indicators.py` = `core.js`); a **move** of X pips or X % within N minutes; a **previous-period level** (the last day's / week's / month's high, low, close, mid, or this period's open); a **time** (a reminder: once, or daily at a time in a zone on chosen days); up to **3 conditions** on one bar; and **one rule over every symbol of a watchlist** (once per symbol and period by default). **When**: intrabar as price touches or when the M1 bar closes; once, once per period, or every time with a cool-down; only between two times on chosen days; an expiry. **Manage**: the side panel lists them (search, filter by status or symbol, sort by newest, name, last fired or distance; the live distance, "12.4 pips away ↑"); edit one in the dialog (a changed condition or level arms it again), clone, pause / resume / delete the ones shown, delete the triggered ones. On the chart each alert is a dashed line or zone with a bell on the price axis: drag a level to move it (armed again), right-click it to edit, pause or delete. The **Log** tab holds every fired alert (`workspace/alerts/events.jsonl`, rotated) with each channel's result, a search, "failed only" and **Re-send**. Messages take `{{symbol}} {{tf}} {{price}} {{close}} {{high}} {{low}} {{level}} {{time}} {{name}} {{cond}} {{list}} {{link}}` and saved presets; each links to the chart at the bar (`?symbol=…&tf=…&t=…`). A fired alert shows a card with **Show on chart**; four sounds, and "repeat until dismissed". Three or more fired at once are one card (the newest five, then the Log), one sound and one notification. Checked by the server (`alerts.py`) on priceData M1 BID bars, so it works with the page closed: with `--live` every second and intrabar (see **Live mode**); without it every 15 s, firing when **priceData gets the bar** (`update_data.py`). Only price from the moment an alert is armed counts. Sent to this page (notification + sound), **Telegram** (a bot token + chat id; *Find my chat id*), **e-mail** (SMTP, e.g. a Gmail app password) or a **webhook** (JSON, the message itself as the body, Discord, Slack, ntfy); *Send test* on each. Unsent messages wait in `workspace/alerts/outbox.json` (kept over a restart) and are tried again after 5 s, 30 s, 2, 10 and 30 min; 3 or more due at once on Telegram or e-mail go as one digest; quiet hours hold the channels they name (the page still shows and logs the alert); a "ChartLab stopped" message, "was not running from A to B" after a gap, and an optional daily heartbeat. Settings in `workspace/alerts/config.json` (git-ignored) or the environment (`CHARTLAB_TELEGRAM_TOKEN`, `CHARTLAB_TELEGRAM_CHAT_ID`, `CHARTLAB_SMTP_PASSWORD`); the page never gets the token or password back. **Chart pictures** (v0.15.0): when a headless browser is found on this PC (Microsoft Edge, else Google Chrome; `CHARTLAB_BROWSER` = a path or `off`), every Telegram and e-mail alert carries a picture of the chart at the moment it fired: 120 bars of the alert's own timeframe (a price alert: the chart it was made on, M15 for older ones), the fired bar as it stood at the fire minute (no later bar is drawn), the alert's level, zone, line, period level or indicator marked. Telegram: the message is the picture's caption (a long one goes first, then the picture; a digest gets an album of up to 10); e-mail: attached. The webhook stays text. Made once in the sender, never in the check, and reused by retries and **Re-send** (`workspace/alerts/pictures/`, 30 days); a picture that fails or is refused never stops the text. *Alert channels > Chart pictures* shows the browser, a switch per channel and **Telegram / E-mail test + picture**. No browser: text only, as before. |
| **Live mode** | `python run.py serve --live` (v0.7.0): the server runs priceData's live layer (`price_data/live.py`, the one reader of the owner's RUNNING FTMO terminal; it never starts one, and there is one writer per priceData folder, so do not also run priceData's `scripts/live_sync.py`). Every chart showing the newest bars follows it: the bar still forming is drawn and updated about every second, bars that complete are appended, the watchlist shows the live BID against the last day's close, and a **● LIVE** badge in the status bar shows the layer's state (down, stale or an integrity warning in its tooltip). Alerts are checked every second and fire **intrabar, as price touches** (the default; *when the M1 bar closes* in the dialog), once per bar. An alert is **armed** when it is created, resumed or moved: on that minute only price seen after arming counts, so it never fires on a touch from before it existed (found on the first real run). The live feed going down or coming back for a minute sends one message on the active alerts' channels. **Push stream** (v0.16.0): a live window keeps ONE connection open (`/api/stream`, Server-Sent Events) and the server sends what changed the moment priceData's live layer ends a pass (priceData's `LiveSync.wait_pass`): new and forming bars, fired alerts, quotes, alert distances, the live status. A pass reaches the chart in about 20 ms instead of up to a second, an alert's card in about 10 ms, and an idle window makes 6 requests a minute instead of about 140. A message is never applied over a gap (the chart asks `/api/live` itself); after 20 s of silence or 3 errors the page goes back to polling (`/api/live` every second, `/api/quotes`, `/api/alerts/events`) and tries the stream again every 30 s; `?stream=0` keeps a window on polling. Live bars are for display and alerts only, never a tested or quoted number. Without `--live` nothing changes. |
| **Terminal closed** (v0.8.0) | when the FTMO terminal closes while ChartLab runs live, ChartLab keeps running. A popup on top of every window asks to open it again (Yes), once per close, and closes itself when the terminal is back. The page shows a banner with an **Open FTMO terminal** button. The live layer re-attaches within seconds of the terminal being back and catches up the minutes missed meanwhile once two reads agree. For 10 minutes it fills any minute the terminal downloads late and replaces revised ones. Charts whose bars changed reload; alerts check those bars and say **LATE** in the message. `--no-popup` turns the popup off. |
| **Saving** (v0.8.0) | drawings, the layout and practice journals save themselves. Every change is also kept in this browser at once, until the server confirms it. A failed save is retried by itself (2, 5, 10 s). The status-bar badge shows **✓ Saved / Saving… / ⚠ Not saved**; click it to retry. The page saves when the tab is hidden or closed. Closing a tab that still holds an unsaved change asks first. A change the server never got (a tab closed mid-save, the server stopped) comes back when the page opens again in the same window, and is saved. If the file changed meanwhile, the banner below offers the choice. |
| **Favourite tools** (v0.8.0) | a floating bar (drag it by its grip) with only your favourite tools. It starts with the essentials: trend line, horizontal line, horizontal ray, vertical line, rectangle, fib retracement, long / short position, text and price range. The ☆ / ★ beside every tool in the tool menus adds or removes it. The ★ button in the tool strip shows or hides the bar; right-click it for the list or "Back to the essentials". Kept in `layout.json` (`favTools`). |
| **Two windows, one symbol** | drawings are saved with the revision they were loaded at. If another window, browser or script saved that symbol's drawings since, the save is refused (409) and a banner offers **Keep mine / Load theirs / Merge both**; nothing is lost silently. While a window edits a symbol's drawings, the others show a notice on that symbol's charts. |
| **Setups** (v0.14.0) | a system publishes its setups with one call, `setups_io.publish(system, study, rows, clock=..., symbol=..., timeframe=...)` (or `python run.py publish-setups`), into `workspace/setups/<system>/<date>_<study>.json`; the guideline is **`docs/SETUPS_GUIDE.md`**. Every row gets the page's own checks first: a bad row is refused by name and nothing is written; the write is atomic. The tab groups by system, then study (newest first), then symbol (chips with counts); filters by side, result, your mark and date; ↑ / ↓ (the list focused) or `[` `]` step through what is shown, and the chart goes to each setup's symbol and timeframe with its zone, entry, SL, TP and exit. A new or rewritten file shows within 3 s without a reload (a rewritten open file keeps your place and redraws the setup). ✓ ✗ ? marks and a note per setup are saved beside the file (`<file>.review.json`, with a revision: two windows' marks are merged), so a re-run keeps them. 200 rows are drawn at a time, so a 5,000-row file opens at once. Old flat files (`workspace/setups/<name>.json`) and **Paste** still work. Link: `/?setups=<system>/<date>_<study>&setup=<id>`. |
| **Watchlist** (v0.11.0) | your lists (`workspace/watchlists.json`), several of them, with sections; the first holds the 13 core symbols. **+** searches every symbol FTMO offers, grouped by FTMO's folders (the live layer's catalogue). ✕, Delete or right-click removes a row; drag to reorder; ↑ / ↓ walk the list and switch the chart. Last, change, change % and, in live mode, the spread in pips (display only). ● live, ○ not live, ⚠ not in priceData (no chart until priceData adds it: FTMO prices come from priceData only), ⊘ no longer listed by FTMO. **Live data only for what you look at**: the live layer syncs the active list + the open charts + the symbols with active alerts (it was every symbol); a symbol added is caught up with no missing minute. |
| **Add to priceData** (v0.12.0) | a ⚠ row's card has **Add to priceData**: ChartLab asks priceData (`price_data/additions.py`) and priceData's own job (`scripts/add_symbol.py`) does the work: it waits until the FTMO terminal is closed (it never closes one), downloads the symbol from 2019, checks every bar (the same gates and cleaning as priceData's 33) and verifies it again in a second session. The row shows ⬇ and the step (queued, waiting for the FTMO terminal to close, downloading from 2019, checking every bar, ...); **Cancel** while it has not started; the reason when priceData refuses (FX, metals and USD index CFDs only) or a check fails. **v0.19.0:** the card asks priceData first (its own check, read-only): a symbol its job cannot add gets the reason in a red box and no button, and **+** marks it ⊘. Once asked, the card lists every step (✓ done with its time, the running one with its time and the expected time, the ones to come), a progress bar, the job's last log lines, why it waits (another priceData job, an open terminal) and **Start again** when nothing runs a queued request; a failed step is red. The status bar shows **⬇ Adding SYM · step · N min** (click: the card). When it is built the row gets its chart, with no restart. While priceData works, the banner, the popup and the launcher say **keep the FTMO terminal closed until it finishes** and offer no button to open it; the live layer shows **PAUSED**. A new symbol's costs are prepared for review, not adopted: until a person adopts them, the position tool, practice trades and `/api/costs` say **no FTMO cost model yet** and quote no cost (priceData `docs/ADD_SYMBOL.md`). |
| **Desk** (v0.10.0) | **timeframe box** (▾, or type a digit on a chart): `90`, `4h`, `2d`, `3w`, `3mn`, `1y`, MT5 names; recent custom ones kept; ☆ makes a timeframe a **favourite** on the top bar. **Symbol search** as you type (or type a letter on a chart). **Date range** in the status bar: 1D 5D 1M 3M 6M YTD 1Y 5Y All. **Countdown** to the bar's close under the last-price label of every live chart. **Data window** (side panel, Data): the bar and every indicator value under the crosshair. **Focus** (Shift+F or ⛶): only the charts; the top bar slides in from the top edge; Esc leaves; full screen only if Settings say so. |
| **Export** | freezes the active chart (its view, its rectangles, horizontal lines and positions, the setup on show) into a static ChartLab page in `workspace/exports/`; it opens in a page tab (v0.17.0). |
| **Page tabs** (v0.17.0) | static pages next to the desk without disturbing it: **Pages** › *Open file…* (a `.html` page, e.g. an engulfingCore setup page, or a `.json` spec), *Saved pages and exports…*, or drop a file anywhere on the Workstation; `?page=<id>` opens one. A tab strip appears: **Charts** (the desk, never closed) and one tab per page with ×. The file is kept in `workspace/pages/`; open tabs come back after a reload. Each page runs sandboxed (no same-origin): it can never write your layout, drawings or alerts nor read the desk's storage, and its own drawings go with the tab. While a page is in front the desk's keys are off, a top-bar control brings Charts back before it acts, and live charts catch up the moment Charts is shown. |

Keys: **Alt+G** go to a date · **Alt+R** latest bars · **Esc** cursor · **Del** remove the selected drawing · **Ctrl+Z / Ctrl+Y**
· **/** indicators · **Shift+R** replay · **Space** play / pause · **Shift+→** step · **Shift+B / Shift+S** practice buy / sell
· **Alt+A** alert · **Alt+Enter** maximise · **[ ]** setups (**↑ ↓** in the Setups list) · **← →** pan · **+ −** zoom · tools: **Alt+T** trend
line, **Alt+H** horizontal line, **Alt+J** horizontal ray, **Alt+V** vertical line, **Alt+F** fib retracement,
**Alt+Shift+R** rectangle · **a digit** the timeframe box · **a letter** symbol search · **Shift+F** Focus.

API (JSON, times in UTC epoch seconds; HTTP/1.1 keep-alive): `GET /api/symbols`, `/api/bars?symbol&tf[&before|&after][&limit][&pre_clean=1][&fmt=bin]`,
`/api/range`, `/api/bins` (replay; `heads`: each bin's part before the window), `/api/notes`, `/api/costs?symbol[&price]`, `GET|PUT /api/drawings/<SYMBOL>`,
`GET|PUT /api/layout`, `GET /api/live?symbol&tf[&after]` (live mode: the complete bars after `after`, the bar forming, the tick, the layer's status), `GET /api/stream?charts=SYM:TF:last,...[&seq&quotes=A,B&distance=1]` (live mode: Server-Sent Events `hello`, `bars` = the `/api/live` answer + `id` + `after`, `events`, `quotes`, `distance`, `status`, `ping`, `close`; 409 without live mode), `GET /api/quotes` (the watchlist; live: `bid`, `ask`, `sp`), `GET|PUT /api/watchlists` (a stale `base` gets 409), `GET /api/catalog` (FTMO's symbols + what priceData holds + what is live + what priceData is adding), `GET /api/pricedata/additions` (priceData's requests, its job, the "keep the terminal closed" text), `POST /api/pricedata/add|cancel` (`{symbol}`; 400 with priceData's reason, 501 for a priceData without the add job), `GET /api/setups` (the inbox: systems, studies, a `stamp` that changes with any file), `/api/setups/<system>/<date>_<study>`, `GET|PUT /api/setup-review?name=` (a stale `base` gets 409), `POST /api/setups/parse`, `/api/export`, `POST /api/pages?name=&kind=html|spec` (the raw page or spec as the body, up to 64 MB) / `GET /api/pages` / `DELETE /api/pages/{id}` / `GET /pages/{id}.html` (sandboxed by a Content-Security-Policy), `GET|POST
/api/alerts`, `POST /api/terminal/open` (live mode: start the FTMO terminal; 409 while priceData needs it closed), `PUT|DELETE /api/alerts/<id>` (an edit re-arms it), `POST /api/alerts/<id>/clone`, `POST /api/alerts/bulk` (`{action, ids}`), `GET /api/alerts/events?since`, `GET /api/alerts/log?before&limit&q&symbol&alert&failed`, `POST /api/alerts/resend` (`{seq, channels}`), `GET /api/alerts/distance`, `GET /api/alerts/meta`, `GET|PUT /api/alerts/config`, `POST
/api/alerts/check|test|chats`, `GET /api/practice`, `GET|PUT /api/practice/<name>`. A drawings PUT may carry `base` (the
revision it was loaded at): a stale one gets 409 with the saved drawings. `&fmt=bin` on `/api/bars`, `/api/range` and `/api/bins` answers in binary (`feeds.pack_binary`: a uint32 header length, a JSON header naming the arrays, then little-endian float64 arrays; `core.js decodeBin` reads it): the same numbers, about 15 times faster for 100,000 bars. Converted frames are cached in `workspace/cache/frames/` (checked against their source files on every use; delete the folder at any time). The workspace
folder (`--workspace`, default `chartlab/workspace`) is git-ignored. Libraries: lightweight-charts 5.3.0 and
lightweight-charts-drawing 0.11.2, vendored and pinned (`assets/workstation/lib/README.md`). Test handle in the console:
`WS.debug()`.

A chart is a picture, not evidence: the workstation draws what it is given and checks no system for look-ahead.

Commands below use `python`. On macOS/Linux use `python3`; on Windows `python3` is often
only a Microsoft Store shim, so `python` is the safe spelling.

## Quick start (generator only, no dependencies)

Extract the zip and run from inside the folder:

```bash
# Render the bundled example spec
python chart.py render examples/sample_spec.json out.html

# Bundle everything into one shareable file (no lib/ folder needed)
python chart.py render examples/sample_spec.json out.html --inline-lib

# Build a page straight from CSV files (optional zones/stats/indicators)
python chart.py from-csv \
  --bars bars.csv --trades trades.csv --equity equity.csv \
  --zones zones.json --stats stats.json --inds "SMA50,RSI14,MACD" \
  --symbol XAUUSD --timeframe D1 --out page.html

# Check a spec before rendering
python chart.py validate examples/sample_spec.json

# Roughly 3x smaller page (bars base64-encoded, not human-readable)
python chart.py render examples/sample_spec.json out.html --compact

# A page that fetches its spec JSON at runtime (must be served over HTTP)
python chart.py loader specs/xau.json loader.html --title "XAUUSD"
```

`python -m chart <command>` is equivalent if the current directory is on `sys.path`.

The generator does not know which clock your numbers are in: **its times are UTC epochs**
(a naive timestamp is read as UTC). Convert first if yours are not.

```python
from chart import spec, render, validate

s = spec(
    "XAUUSD",
    {"D1": {"time": [1704067200, 1704153600],          # epoch seconds, UTC
            "open": [2050, 2054], "high": [2056, 2060],
            "low":  [2048, 2051], "close": [2054, 2058]}},
    trades=[{"dir": "long", "entryTime": 1704067200, "entryPrice": 2050,
             "exitTime": 1704153600, "exitPrice": 2058, "net": 400}],
    zones=[{"start": 1704067200, "end": 1704153600, "low": 2048, "high": 2060,
            "label": "Range"}],
    tz="MYT",                                          # how the page DISPLAYS them (default)
)
assert not validate(s)
render(s, "xauusd_d1.html", title="XAUUSD D1")
```

### Adopting the generator in another project

Copy just the reusable unit — nothing else is required:

```bash
cp chart.py  /path/to/your_project/
cp -r assets /path/to/your_project/
```

Then `import chart` and call `render(...)`. The viewer template and the vendored
Lightweight-Charts build live in `assets/`; you can point elsewhere with
`render(s, out, viewer=..., lib=...)`.

## Using it from another system (FTMO or Dukascopy data)

**FTMO bars and FTMO costs come from `C:\personalCode\tradingProjects\priceData` and nowhere else** (owner rule
2026-09-26): bars from `data/clean/{SYM}/{SYM}_{TF}.parquet` (native, BID, 9 symbols × M1…MN), costs
from its `price_data.COST_MODELS` (`pricedata.cost_model(symbol)`; evidence in priceData's
`docs/COSTS.md`). Override the folder with `PRICEDATA_ROOT` or `root=`. The loader refuses a file that
is unsorted, has duplicate stamps, NaNs, incoherent OHLC or a timezone. Frames and `start=`/`end=`
windows you get back are **UTC**.

**Clean years only.** `data/clean` holds only priceData's verified-clean years, from each symbol's
`clean_from` (**2022-01-01** for all nine), and that is all a page gets. A `start` before it raises a
`pricedata.DataWarning` saying what was left out. `pre_clean=True` (CLI `--pre-clean`) adds, **for
context only**, the earlier years whose *prices* priceData verified clean (`pricedata.pre_clean_from`:
EURUSD/USDJPY/USDCAD/AUDUSD/NZDUSD from 2020-01-01, GBPUSD from 2019-01-02; their spreads were
placeholders, which a chart never uses). XAUUSD, XAGUSD and BTCUSD have none, and the repaired years
before those dates are never loaded. A page that shows pre-clean bars says so in its data badge. Checked
2026-09-27: those FX years match their M1 on every timeframe (M5…MN, 48 frames), and priceData's own M1
detectors find no whole-day or whole-hour aggregate in them (they find 256 / 3,826 on the raw 2019 /
2021 dumps). Never test or quote a number on pre-clean bars.

**Native bars are checked against M1.** A native M5…MN file can miss bars that M1 has (priceData's
2026-09-23 refresh left EURUSD/GBPUSD/USDJPY M30–D1 holes from 2026-09-21; repaired 2026-09-26). `build_spec` compares
every native timeframe with the same bars built from M1 over the page's window and raises a
`pricedata.DataWarning` naming what is missing or different (a frame without an M1 file is
"NOT verified", never clean). It also reads **priceData's own verdict** from its manifest
(`pricedata.verification_status`: `htf_verified` per timeframe) and warns when it failed or is missing;
a short window that M1 cannot check on W1/MN is covered by that verdict. Both go on the page as data
notes. `bars="m1"` (CLI `--bars m1`) builds every timeframe from M1 instead:
bins cut on the FTMO server clock (MT5's grid), then converted to UTC. `verify_m1=False` /
`--no-m1-check` skips the check. `pricedata.check_vs_m1(symbol, {tf: frame})` is the check itself.
A bar still forming when M1 ends is left out of an M1 build, as the native files leave it out
(`pricedata.complete_until`).

### Route A — Python, in-process

```python
import sys
sys.path.insert(0, r"C:\personalCode\tradingProjects")   # the folder that CONTAINS "chartlab"
from chartlab import pricedata, chart

spec = pricedata.build_spec(
    "EURUSD", ["M15", "H1", "H4", "D1"],            # native bars, converted to UTC
    max_bars=3000,                                  # most recent N per timeframe
    clock="ftmo",                                   # REQUIRED with zones/trades: their clock
    zones=[{"start": "2026-09-15 08:00", "end": "2026-09-15 12:00",
            "low": 1.1600, "high": 1.1620, "label": "my zone"}],
    trades=[{"dir": "long", "entryTime": "2026-09-15 12:15", "entryPrice": 1.16210,
             "sl": 1.1605, "tp": 1.1650}],
    indicators="EMA50,RSI14",
    tz="MYT")                                       # display zone the page opens in
chart.render(spec, r"C:\out\eurusd.html", inline_lib=True)
```

The same frames, for your own session logic (`df.index.hour` is UTC):
`pricedata.load_frame("EURUSD", "M15")`; `clock="server"` returns FTMO's raw labels instead.

Only need the renderer and have your own bars? `sys.path.insert(0, r"C:\personalCode\tradingProjects\chartlab")`
then `import chart` — standard library only, no pandas (times must be UTC epochs).

### Route B — CLI (any language)

```bash
python run.py chart --symbol EURUSD --timeframe M15 --extra-tfs H1 H4 D1 \
  --max-bars 3000 --inds "EMA50,RSI14" --volume --name eurusd_m15

# a file from either source: identify it, print the evidence, convert to UTC, chart it
python run.py chart --source auto --data XAUUSD_H4.csv --symbol XAUUSD
python run.py chart --source auto --assume ftmo --data mystery.parquet --symbol EURUSD
```

`--source` is `ftmo` (default; reads the priceData folder — `pricedata` is the old name),
`dukascopy` (a local M1 parquet from `--data`) or `auto`. Pages land in `out/charts/`
(git-ignored). Add `--trades-file/--zones-file/--equity-file/--stats-file` for overlays
(then `--clock` is required), `--tz UTC` to open in UTC. `--start/--end` are UTC.

### Setups from another system's rows

Your engine writes a JSON list of setups; ChartLab draws one page each (bars around the
trigger, the trade with SL/TP, the zone(s), a timeframe button per `--extra-tfs`) plus a catalog:

```bash
python run.py rows --rows my_setups.json --symbol EURUSD --timeframe M15 \
  --clock ftmo --extra-tfs H1 H4 D1 --pre 60 --post 45 --label "my system" \
  --out C:\somewhere\my_system_pages          # absolute = self-contained folder
```

or in Python: `setups.setups_from_rows(rows, "M15", clock="ftmo", symbol="EURUSD")` →
`setups.render_pages(df, found, out_dir, symbol="EURUSD", extra_frames={...}, tz="MYT")`.
`--clock` (`ftmo` = your rows are in FTMO server time, `utc`, `myt`) is required.

For the Workstation's **Setups** tab, publish the same rows into its inbox instead: `setups_io.publish(system, study, rows, clock=..., symbol=..., timeframe=...)` or `python run.py publish-setups ...` (the guideline: `docs/SETUPS_GUIDE.md`).

| key (aliases) | | |
|---|---|---|
| `dir` (`direction`, `side`) | required | `long`/`short`, `1`/`-1`, `buy`/`sell` |
| `entry_time` (`fill`) | required | epoch s, ISO string or datetime, in `--clock` |
| `entry_price` (`entry`, `price`) | required | |
| `arm` (`trigger_time`, `time`) | | centres the window; default = entry time |
| `stop` (`sl`), `target` (`tp`) | | a long stop must be below the entry, target above (reverse for shorts) — otherwise the row is refused |
| `zone` (`zones`) | | one zone or a list: `start`, `end`, `low`, `high`, optional `label`, `color`, `opacity` |
| `label`, `id` (`ref`), `symbol`, `lots` | | ids become file names; duplicates are refused |
| `exit_time`, `exit_price`, `net`, `reason` | | draws the outcome when present |
| `net_unit` (`netUnit`) | | unit of `net`: `$` (default), `R` or `pips` — so −1.07 R reads `−1.07R`, not `−$1` |

With native FTMO bars, `rows` and `setup` compare every page timeframe with M1 over the bars the
pages show and print what disagrees and how many pages show it; `--bars m1` builds the pages from M1.
Each page's data badge carries its own verdict (priceData's, plus what the M1 check found on *that*
page's bars), and a pre-clean label only on the pages that show pre-clean bars. A row before
2022-01-01 is refused as outside the bars unless `--pre-clean` is given (FX only, see above).
Times that are M1-precise (fills, zone ends) need no snapping: the page draws them at the containing bar.

What this is **not**: a zone is one rectangle here. If a page must show a zone's life stages
(area → formed → live → spent) or engine-drawn refs/bands, use the MSNR_ea reference generator
described in the `setup-chart-generator` skill.

`--extra-tfs` views are cut to the setup's window: the left edge is the bar *containing* the
window start (widened to 40 of that timeframe's own bars), the right edge is never extended,
and a view over 5,000 bars is skipped. A higher-timeframe candle that contains the trigger is
drawn with its final high/low — that is a review page showing the outcome, not what was
knowable at the trigger. A setup whose trigger falls outside the bars is refused rather than
clamped. Setup ids built by the finders (`donch20-202601042200-S`) carry **UTC** stamps.

The built-in `python run.py setup --kind donchian|macross ...` finders take the same
`--symbol/--extra-tfs/--root/--source/--tz` flags and are demonstration strategies, not
research results.

## Legacy pipeline

`download`, `build`, `resample`, `backtest` (and `--source dukascopy` on `chart`/`setup`)
use a local Dukascopy XAUUSD M1 parquet under `data/parquet/` (UTC). `backtest --source ftmo`
runs on priceData's clean years instead (`--symbol` EURUSD, GBPUSD, AUDUSD, NZDUSD, XAUUSD or XAGUSD:
the engine books P/L in USD with a fixed swap per night): BID bars, with the ask = BID + priceData's
typical spread, so the spread is paid once per round trip.

**Costs come from priceData's `COST_MODELS`** — `CostConfig(symbol=...)` fills every cost field left at
`None` from it (`config.ftmo_costs`): contract size, commission per side (flat $ per lot for FX,
percent of notional for metals, both deals), slippage per market fill (`slippage_pip_per_fill` × pip),
and swap in USD per lot per night (swap points × point × contract). ChartLab keeps no copy of a cost
number; the command prints the values it used. Swap is charged at **00:00 FTMO server time** for each
weekday that ends with the position open, ×3 for Wednesday's (Wed→Thu) rollover, none at the weekend
(`BacktestConfig.data_clock` = `"utc"` for UTC bars, `"ftmo"` for server-time bars).
A cost file saved before `commission_pct_side` existed gets priceData's percent for its symbol **added**
to its flat commission — `CostConfig.from_json` warns; FX files should set `commission_pct_side: 0` and
`commission_per_side_per_lot: 2.5`. ⛔ It is still a demo: do not quote its numbers; use the
`backtest-method` skill for costed results.

```bash
python run.py backtest --source ftmo --symbol XAUUSD --strategy donchian --timeframe H4 --n 20 \
  --sl-atr 2 --tp-atr 2 --lots 0.5 --no-save          # priceData bars and costs (ran 2026-09-27, ~20 s)
python run.py download --start 2022-01-01
python run.py build    --start 2022-01-01
python run.py resample
python run.py backtest --strategy donchian --timeframe D1 --n 20 --sl-atr 2 --tp-atr 2 --lots 0.5
python run.py chart --source dukascopy --timeframe D1 --extra-tfs H4 W1 \
  --trades-file out/trades_donchian_D1.csv --equity-file out/equity_donchian_D1.csv \
  --stats-file out/metrics_donchian_D1.json --name donchian_D1
```

## Package layout

```
chartlab/
├── run.py              # launcher: run the pipeline from the repository root
├── LICENSE             # MIT
├── CHANGELOG.md        # release history
├── chart.py            # stdlib-only generator: spec -> HTML  (the copyable unit)
├── server.py           # the workstation's local server (`python run.py serve [--live]`)
├── feeds.py            # PriceDataFeed: bars, built timeframes, paging, replay bins, notes, costs, live splice
├── alerts.py           # alert store + engine (touch / close, arming, feed health, late bars) + Telegram / e-mail / webhook
├── stream.py           # the push stream: one hub thread woken by each live pass, Server-Sent Events per window
├── pages.py            # static pages for the Workstation's tabs: keep / render a spec, list, delete (sandboxed)
├── pictures.py         # the chart picture of a fired alert: bars cut at the fire, the spec, the headless render
├── browser.py          # the headless Edge / Chrome driver (DevTools protocol): alert pictures and the page tests
├── indicators.py       # the alert engine's indicator maths (EMA, SMA, BB, RSI, MACD, ...): equal to core.js
├── terminal.py         # the FTMO terminal: is it open, open it, the popup when it closes mid-run
├── scripts/            # ChartLab.ps1 (the desktop launcher), make_shortcut.ps1
├── assets/
│   ├── viewer.html                 # TradingView-style viewer template (static pages)
│   ├── lightweight-charts...js     # vendored charting library (v4.2.0, static pages)
│   └── workstation/                # the workstation page: index.html, app.js, core.js, desk.js, watch.js, alerts.js,
│                                   #   setups.js, ws.css, lib/ (v5.3.0 + drawing)
├── AGENTS.md / NEXT-SESSION.md     # where to start / the current state and handover
├── docs/
│   ├── CHART_SPEC.md               # full JSON schema reference
│   ├── AI_INTEGRATION.md           # how to wire it into another system
│   ├── SETUPS_GUIDE.md             # how any system publishes setups for the Workstation's Setups tab
│   ├── WORKSTATION_PLAN.md         # the workstation: plan, library benchmark, status per round
│   ├── REVIEW_NAVIGATION.md        # setup-page review navigation
│   └── history/                    # superseded handovers and notes
├── examples/
│   └── sample_spec.json            # a valid, renderable spec
├── tests/
│   ├── test_chart.py               # generator, precision, display timezone (stdlib only)
│   ├── test_pipeline.py            # export / priceData adapter + M1 check / setups (needs pandas)
│   ├── test_sources.py             # FTMO<->UTC clock, identification, real-Dukascopy cross-check
│   ├── test_viewer.py              # runs pages in headless Edge/Chrome: what is actually drawn
│   ├── test_workstation_server.py  # feed + server: built TFs, paging, replay bins, costs, security, export
│   ├── test_workstation_page.py    # the workstation in headless Edge: replay cut test, drawings, setups, export
│   ├── test_alerts.py              # alert rules, engine vs brute force on real bars, fake senders
│   ├── test_round5_alerts.py       # v0.13.0: new conditions vs brute force, cut tests, delivery, the page
│   ├── test_round5_setups.py       # v0.14.0: publish, refusals, clocks vs zoneinfo, inbox, review 409, CLI, page
│   ├── test_live_feed.py           # live mode: splice = native bars, forming bar, touch timing + arming, page
│   ├── test_round6_stream.py       # push stream: = polling = feed, planted drop, reconnect, stalled window, page
│   ├── test_round6_pages.py        # page tabs: desk files untouched, planted page refused, live catch-up, 30 MB
│   ├── test_live_resume.py         # terminal closed / back: popup, open, late bars for alerts, page banner + reload
│   ├── test_saves_favourites.py    # the page: failed save kept + retried, restore, leave warning, favourite tools, keys
│   ├── workstation_core.test.js    # node: indicators causal (planted leak caught), replay folding
│   ├── cdp.py                      # re-exports ../browser.py (the headless driver) for the page tests
│   └── test_engine.py              # legacy engine: swap at 00:00 FTMO server, Wed->Thu x3
├── sources.py          # FTMO vs Dukascopy: identification, UTC conversion, overlay clocks
├── pricedata.py        # FTMO priceData loader (strict, UTC, clean years) + manifest verdict + costs + build_spec
├── export.py           # frames -> spec blocks (priceData / lowercase / bid_ columns)
├── setups.py           # setup finders, rows-from-any-system, per-setup pages + catalog
├── setups_io.py        # the Workstation's setups inbox: publish (checks + atomic write), listing, review files
├── cli.py              # the `python run.py ...` entry point
├── config.py           # dataclass configs (legacy costs from priceData, backtest, data paths)
├── dukascopy.py        # legacy: M1 tick download + bi5 decode
├── data.py             # legacy: parquet IO + timeframe resampling
├── strategies.py       # Donchian / MA-cross signal logic (vectorizable)
├── engine.py           # legacy USD-quoted trade lifecycle + daily equity
└── metrics.py          # performance statistics
```

The modules use relative imports, so the repository root is registered as the `chartlab`
package by `run.py`; from Python, put the folder that *contains* `chartlab/` on `sys.path`.

## Design notes

- **The JSON spec is the contract.** Any system or model that can write JSON can
  produce a chart; the renderer never needs to understand the strategy.
- **Time is epoch seconds UTC** — always. `tz` (UTC/MYT) is display only, and `source`
  (`ftmo`/`dukascopy`) records where the bars came from.
- **Prices are never rounded below the instrument's own digits.** `precision` (0–8) is
  inferred from the bars (scanning every value, floor 2) and drives the axis, legends,
  trade labels and compact encoding. A fixed 4 dp is one whole pip on a 5-digit pair.
- **Pages stay small**: `render(..., compact=True)` stores prices as int32 at `10**precision`
  (scale carried in the block, ~3x smaller); a price that would overflow raises rather than
  rounding silently. Nested catalogs share a single `lib/` via `lib_dir="../../lib"`.
- **Loader pages** (`render_loader` / `chart.py loader`) fetch their spec JSON at runtime,
  so one page can always show the latest data; `?spec=<url>` overrides the URL.
- **Volume is opt-in**: pass `volume=True` to `pricedata.build_spec` (or `chart --volume`);
  when a series is present the viewer shows the histogram pane and toggle.
- **Indicators are opt-in**: `SMA`/`EMA`/`BB`/`RSI`/`MACD` chips appear only for
  indicators the spec defines (`--inds "SMA50,RSI14,MACD"`).
- **Nothing here checks look-ahead.** A page shows what it is given; the system that produced
  the setups must prove they are causal.

## Tests

```bash
python -m unittest discover -s tests -v
```

`test_pipeline.py`, `test_sources.py` and `test_engine.py` skip themselves without
pandas/pyarrow; their real-data classes read the priceData folder and the packaged Dukascopy
library (`C:\personalCode\tradingProjects\mtf-regime-engine-v22.4\data\library`) and skip when those are absent.
`test_viewer.py` loads rendered pages in a headless Edge or Chrome and reads back what the viewer
painted (`window.ChartLab.debug()`); it skips when no browser is found (`CHARTLAB_BROWSER` points
at one). About 10 s. `test_workstation_server.py` runs the feed and the server in process (about 50 s);
`test_workstation_page.py` drives the workstation in headless Edge through the real server (needs Edge and the
`websockets` package) and runs `workstation_core.test.js` and an indicator parity check with node; about 80 s.
`test_alerts.py` checks the alert rules, the engine against a brute-force walk on real bars and the senders against
local fakes (no real message is sent). `test_live_feed.py` checks live mode on real EURUSD cut 4.5 days before its end (the live frames equal priceData's native bars M1..MN bar for bar), the forming bar, touch-alert timing against an independent walk with a planted look-ahead it must catch, arming with a planted control, feed health, and the page following a growing live layer in headless Edge.

`test_live_resume.py` covers the terminal closing and coming back:
- the popup: once per close, dismissed when the terminal is back;
- opening the terminal, and its API's 200 / 415 / 403 / 400 answers;
- the change log's times in UTC;
- alerts on inserted and on revised bars. They fire LATE where an independent walk says, never twice; planted
  controls without the change log miss them;
- the page banner, and the reload with a planted stale chart.

`test_saves_favourites.py` covers the page in headless Edge on real EURUSD:
- a failed save is kept in the browser, the tab asks before closing, and the retry lands in the file;
- a change the server never got comes back, and the conflict banner's "Keep mine" saves it;
- favourite tools are kept across a reload, the bar arms its tools, and the Alt keys work.

`test_round5_fixes.py` (v0.8.1) covers the round-5 bugs in headless Edge on real EURUSD; each failed on v0.8.0 first:
- a layout change copies the active chart, and old hidden charts' settings never come back; the Sync switch;
- with a tool armed, real mouse events: the crosshair and the placed points take the bar's exact high / low and
  time; 30 px away the weak magnet does not snap;
- the crosshair's pixels show inside a filled rectangle (a screenshot pixel probe, Pillow);
- no TradingView logo, the credit in Help; the layer order both ways.

`test_round5_speed.py` (v0.9.0) covers the speed work without losing a bar:
- the disk cache is bit-identical to a fresh load, and is refused for a changed source, other code, a damaged file
  or one that fails the load checks (planted controls);
- binary bars decode to the JSON answer in Python and in core.js;
- keep-alive, with unread request bodies never leaking into the next request;
- the page's tail updates equal a full rebuild in three chart styles (planted controls), and cost a fraction of it.

`test_timeframes.py` (v0.10.0) checks any timeframe on real priceData bars:
- the fold equals an independent datetime reference (EURUSD, BTCUSD); a wrong anchor is caught (planted);
- MT5's M2..H12 unchanged; D / W / MN / Y from their source equal the fold of M1;
- cut tests: a later start or an earlier end never moves a boundary, the forming bin is not shown, a truncated
  first bin is left out (control: it is a wrong bar);
- the feed on the UTC axis, every replay minute in the bar that holds it, the bin heads, live splice and forming;
- typed text and bar closes: the same in Python and core.js.

`test_round5_desk.py` (v0.10.0) drives the desk in headless Edge with real keys: typed timeframes, MN3 / MN6 / Y1 /
Y2 / Y3 / D2 / W2 bar for bar against the feed, favourites across a reload, symbol search, the date range, the
countdown, the data window against the chart's arrays, a replayed quarter and year as whole bars (control: without
the head), Focus.

`test_round5_watch.py` (v0.11.0) checks the watchlist and the live set: the store (409, refusals), the catalogue, the
keeper, an end-to-end run through priceData's real `LiveSync` (a chart on a new symbol brings it in with no missing
minute; control: without the ask it is never read), the API and the page in headless Edge (add, remove, drag, keys,
lists, a failed save retried and re-sent after a reload).

`test_round5_add.py` (v0.12.0) checks adding a symbol through priceData on a scratch priceData root (its real package,
a fake runner, never a terminal): requests, refusals with priceData's reason, cancel, the busy text from priceData's
lock; the popup during a job (a note, never the question; the question after it; control: without a job it asks at
once); the API (`/api/terminal/open` refused with 409 during a job); a cost-pending symbol listed without a restart,
its geometry from the registry and no cost quoted; `pricedata.SYMBOLS` = the registry; the package never handed out
half-loaded (control: the old look-up failed 8 of 8 rounds) and never under a scratch copy's name; the page in headless Edge (the card's button, ⬇ progress,
the banner with no button, the row getting its chart, an FTMO-named row renamed to priceData's name).

`test_round5_alerts.py` (v0.13.0) checks the new alerts on priceData's real bars (pinned to 2026-12-01): `indicators.py` equals `core.js` on the same bars (node, 63 lines); every new condition equals an independent brute-force walk (indicator crosses on H1 / H4 / D1, moves in pips and %, the D1 / W1 / MN levels from New York time, multi-condition, a rectangle's time span, the watchlist rule per symbol); **no look-ahead**: the data cut at T gives the same fires up to T (at every fire's bar end, a minute before it and at server midnights), and three planted leaks are each caught (power shown); arming mid-bar and the D1 close by the clock, each with a planted control; edits, clones, the log's rotation and paging; delivery against a local fake (backoff over a restart, give-up, digest, quiet hours, re-send, the stop / gap messages); the API; and the page in headless Edge (every kind made in the dialog, edit, search / sort / distance, bulk, drag to move, right-click, **+**, Alt+A, the card's Show on chart, the Log and Re-send, the link opening the chart at the bar, a burst as one card and one sound).

`test_round5_setups.py` (v0.14.0) checks the setups inbox: the published file, its path (the Malaysian day) and meta; every refusal named by row and id with nothing written; numpy / pandas values; FTMO times reaching the page as an independent New-York-time + 7 h reference gives them across both 2026 DST switches; the atomic write (a failed write keeps the old file and leaves no temp file; a reader polling through 40 re-publishes only ever reads a whole file); the listing (grouping, old flat files, review / temp / dot files skipped, a damaged file reported, the stamp moving only on a change, a poll reading no file); names that would leave the inbox (400); the review's revision and 409, kept over a re-run; the CLI; and the page in headless Edge (grouping, a file appearing without a reload, chips and every filter equal to Python's count, ↑ / ↓ and `]` moving the chart, marks and a note kept over a reload and a re-publish, two windows' marks merged after a 409, 200 rows at a time, an idle page reading no file again, a failed save retried after 5 s instead of in a loop, a damaged rewrite read once and a passing failure tried again; two writers of one study at once).

`test_h4_clocks.py` (v0.21.0) checks the H4 broker-day switch. Every bar equals priceData's `load(..., clock=...)`
and opens on its own clock's grid, including BTCUSD's bar in the hour FTMO's server clock repeats. Replay bins, the bar
end (core.js equal to Python on every bar), the cut / live / forming paths and the page's selector are covered. Each
check has a planted control.

Speed: `python tests/bench_round5.py [server] [node] [page] [timeframes] [watch] [add] [alerts] [setups]` prints the timings in `CHANGELOG.md` 0.9.0 to 0.14.0.

The whole suite (513 tests, v0.21.0) takes about 15 minutes.

## Documentation

- `docs/CHART_SPEC.md` — every field of the JSON spec.
- `docs/AI_INTEGRATION.md` — the minimal contract for other systems/AIs.
- `docs/SETUPS_GUIDE.md` — how any system publishes setups for the Workstation's Setups tab.
- `docs/WORKSTATION_PLAN.md` — the workstation: why, the library benchmark, phases and status.
- `NEXT-SESSION.md` — the current state, next steps, owner questions; `AGENTS.md` — where an agent starts.
- `docs/history/` — superseded handovers and to-do lists.
- priceData's `docs/LIVE.md` — the live layer behind `serve --live`.
- `CHANGELOG.md` — release history.

## License

MIT — see `LICENSE`.
