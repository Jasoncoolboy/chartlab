# Round 7 (2026-12-10): owner's bugs and enhancements

## 1. The request (owner, 2026-12-10, in full)

> proceed with anything pending and plan and proceed to cater for these bugs/enhancements below.
> - cant resize the right pane
> - when changing time frame taking few seconds to reflect changes compared to prior was faster.
> - when add symbol then press Add to priceData no progress no ntg showing if running or what please cater for it.
> - when draw rectangle and press on it no pop up or anything to change its style or colour
> - keep candle and line on top as an icon, keep other types in a dropdown.
> - keep lin as default and no need show on top bar keep selection inside settings.
> - time also keep selection in setting keep myt as default.
> - a measure tool to quickly from point a to point b or while form point a to wherever the cursor goes it calculates
>   the price change, percentage and pips and points. do a nice clean one.

"Plan and proceed": this plan is written first, then built with the defaults in §5 (no wait for approval).

**Pending from round 6:** watch the first REAL live run on the push stream. It needs the FTMO terminal open and
ChartLab live. At planning time the terminal was closed and priceData's scheduled refresh (started 13:49) was running,
so it stays open. The new timing instruments (§3 B2) record that run too.

## 2. What was found before planning

### B1: the right pane cannot be resized
`#side` is a fixed `flex: 0 0 260px` (ws.css). It has no handle.

### B2: timeframe switches "take a few seconds"
Measured on this PC with headless Edge and a scratch server. The time is from the click to the new bars on the chart.

| setup | first visit of a timeframe | later visits |
|---|---|---|
| not live, EURUSD, 1 chart | 58-279 ms | 10-52 ms |
| live (a stub live layer on the REAL priceData root; a pass a second; push stream on), EURUSD | 56-371 ms | 12-55 ms |
| the same, live tails dropped every 3 s, 4 charts | 9-194 ms | 10-147 ms |
| the same, XAUUSD from W1 (your layout), tails dropped every 3 s | 21-417 ms | 68-151 ms |

**Not reproduced.** Two things cost time in every run:
- **The data-notes check.** It compares the whole frame with M1 and runs right after the bars arrive: 0.6-1.4 s of CPU
  per timeframe, the first time a timeframe is opened in a server session. A quick next switch competes with it.
- **The scheduled priceData refresh.** Your session started 13:46. The refresh started at 13:49 and rewrote every data
  file, so every timeframe was rebuilt from disk, and the refresh's own CPU use competed with ChartLab.

**A cause that cannot be tested without the terminal:** priceData's live layer runs inside the ChartLab process. Each
second it calls the MT5 terminal for every live symbol. The terminal had just been started (13:46). A terminal that
is still loading history answers slowly, and if the MetaTrader5 package holds Python's lock (GIL) during a call, the
whole server waits with it. The instruments below show whether this happens.

### B3: "Add to priceData" shows no progress
Nothing was recorded today: priceData's `data/additions/` holds only US100's request (2026-12-09). So the click was
refused, or never reached priceData. priceData's job can add only some FTMO symbols:
- it can add FX pairs, metals, and US index CFDs quoted in USD;
- it refuses equities, crypto other than BTC, non-US indices, agriculture and exotics outside FX (checked: AAPL,
  ETHUSD, JP225.cash, UK100.cash and AUS200.cash are refused; EURNOK, XPTUSD and US500.cash can be added).

The card offers the button for every symbol. A refusal appears only as small plain text next to the button, plus
a status-bar message that disappears after 9 s. An accepted request said only "queued".
Today a refresh held priceData's maintenance lock: a request would have waited behind it, and that was not shown.

### F4: no style editing after selecting a drawing
The drawing plugin (lightweight-charts-drawing 0.11.2) stores each drawing's `style` (`color`, `width`, `lineStyle`,
`fillBackground`, `backgroundColor`, `transparency`, text keys), emits `selection`, and `dm.update(d)` changes one.
`setDefaultStyleOverride(kind -> style)` sets the defaults for new drawings. ChartLab shows none of this.

## 3. The design

**B1 Side panel resize.** A 5 px handle on the panel's left edge (cursor `col-resize`). Drag it to set the width,
between 200 px and 60 % of the window. Double-click resets it to 260 px. The width is saved with the window's layout
(`S.sideW`). The charts follow the new width, because they size themselves.

**B2 Timeframe switch.**
1. Data notes off the switch path. The page asks for them 1 s after a chart settles, and only if that chart still
   shows the same symbol and timeframe. The server keeps the result on disk, next to the frame cache
   (`cache/frames/*.notes.json`). The cache key is the same source-file stamp as the frames, so a refresh invalidates
   it.
2. The feed's live tail is computed outside the one feed lock. A chart that rebuilds its tail no longer holds up
   another chart's request.
3. Instruments:
   - `/api/info` `timing`: per API path, count / median / max ms;
   - lock waits;
   - process stalls. A heartbeat thread wakes every 100 ms. When it wakes more than 300 ms late, the process stalled,
     and it records how late and which live-layer step was running;
   - slow requests (over 1 s) and stalls are appended to `workspace/logs/slow.jsonl`;
   - the page keeps its last 20 switches in `WS.debug().switches`: the click to bars on screen, and the server's time.
4. A clear "Loading H4…" label in the chart's centre while bars load, instead of a small "loading…" in the corner.

**B3 Add to priceData.**
- Before the click, the card asks priceData whether the symbol can be added (`GET /api/pricedata/check?symbol=`,
  priceData's own `check_request`, read-only).
  - If it can't, the card shows the reason in a box and offers no button.
  - The add-symbol search marks the symbols priceData's job cannot add.
- After the click, the card shows a step list (queued, waiting, probing, downloading, checking, building,
  second session, costs, added). Each step shows ✓, the running one, or still to come, with:
  - the time spent so far and the expected time (US100's run: probe 14 s, download 26 min, ..., 42 min in all);
  - the job's last log line and "updated N s ago";
  - while downloading, the timeframes written so far (files in the job's staging folder);
  - WHY it waits (the terminal is open / priceData is refreshing).
- If a request is queued with no runner and no job, the card says so and offers "Start again" (priceData's
  `ensure_runner`). An error shows in a red box.
- While anything is being added, the status bar has a badge, e.g. "⬇ Adding XPTUSD · downloading · 12 min". Click it
  to open the card.
- ChartLab only READS priceData's files (`data/additions/*.json`, the run's `job.log`, the staging folder). Nothing is
  changed in priceData.

**F1 Chart type on the top bar:**
- two icon buttons, Candles and Line;
- a ▾ menu with all six types (Candles, Bars, Hollow candles, Heikin Ashi, Line, Area);
- while a chart shows one of the menu's types, the ▾ button shows that type's icon, highlighted.

**F2 Price scale → Settings:**
- Linear (default) / Logarithmic / Percent, under Appearance, for every chart of the window;
- also in the chart's right-click menu;
- removed from the top bar.

**F3 Time zone → Settings:**
- MYT (default) / UTC, under Appearance;
- removed from the top bar;
- the status bar still names the zone next to the crosshair time.

**F4 Drawing style bar.** Click a drawing to select it, and a small floating bar appears over the top of its chart:
- line colour (palette + custom);
- fill colour and opacity (shapes that have a fill);
- line width (1-4);
- line style (solid / dashed / dotted);
- text colour and size (text tools);
- lock, hide, delete;
- ⚙ for every setting in a dialog (a double-click on the drawing opens it too).

A change is an ordinary drawing change: it is saved, can be undone and reaches the other charts and windows.
New drawings of a tool start with the last style used for that tool, as in TradingView. ⚙ has "Reset to default".

**F5 Measure tool:**
- a ruler button in the tool strip, plus Shift+click on a chart (TradingView's shortcut);
- click point A, then move: a shaded box from A to the cursor, green when up and red when down, with a label:
  - the price change and the %;
  - pips and points;
  - the number of bars and the time span;
- a second click freezes it at B; a third click or Esc clears it;
- it snaps like the crosshair (magnet);
- it is not saved;
- pips use priceData's pip size for the symbol; points use 1 / 10^digits.

## 4. Phases

| phase | version | branch | contents |
|---|---|---|---|
| 1 | v0.18.0 | `round7-phase1` | F1 F2 F3 top bar and settings, B1 resize, B2 switch speed and instruments |
| 2 | v0.19.0 | `round7-phase2` (from phase 1) | F4 drawing style bar, F5 measure tool, B3 add progress |

Each phase: tests first where a bug is involved, the full suite, CHANGELOG, `__version__`, PR, merge, tag, push.

Progress:
- Phase 1 (v0.18.0): done 2026-12-10. `tests/test_round7.py` 11 tests; full suite 483 pass. Bench
  (`tests/bench_round7.py tf --live --burst 3`): 12 switches 14-197 ms, median 60 ms; data notes ~1 s later, off the
  switch's path; the notes check from disk 1-9 ms after a restart (computed 0.4-1.0 s); no stall in the run.
- Phase 2 (v0.19.0): code and `tests/test_round7_phase2.py` (10) done 2026-12-10. Two departures from §3:
  - the measure reads clicks from the chart element's pointer events, because lightweight-charts drops a click within
    its double-click time;
  - the staged-files list shows what the job has moved into its staging folder. During the download itself the
    files sit in the terminal's own folder, which ChartLab does not read. The card shows the step's time against
    the expected time instead.

## 5. Questions, with the defaults used ("plan and proceed")

| # | question | default |
|---|---|---|
| Q1 | Do the scale and time-zone settings apply to every chart of the window, or to the active chart only? | Every chart of the window |
| Q2 | Should new drawings start with the last style used for that tool? | Yes, as TradingView does |
| Q3 | Measure tool: Shift+click as well as the ruler button? | Yes |
| Q4 | Price scale in the right-click menu as well as Settings? | Yes |

## 6. How it is tested

- B1: drag the handle in the headless page. Check the width, the chart widths and that the width survives a reload.
- B2:
  - the switch benchmark (`tests/bench_round7.py tf`) before and after;
  - a notes request for a timeframe the chart no longer shows is never sent;
  - the disk notes cache is reused after a server restart and dropped when the source stamp changes;
  - a planted 2 s stall is reported by the stall monitor (positive control).
- B3: a scratch priceData root with a fake runner (as `test_round5_add.py`):
  - a refused symbol shows the reason and no button;
  - an accepted one shows each step as the fake job moves through them;
  - a queued request without a runner shows "Start again";
  - the badge appears and goes away.
- F1-F3: top bar contents; settings change every chart; saved and restored; old saved layouts still load.
- F4: select a rectangle, change its colour, fill, width and style. Check the saved JSON, undo, the other chart, and
  that the next new rectangle takes the style.
- F5:
  - the label's numbers against a hand computation on a 5-digit pair, on JPY and on gold (pips differ);
  - Shift+click;
  - Esc;
  - a screenshot looked at.
