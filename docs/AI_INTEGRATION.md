# Integrating ChartLab into another system

ChartLab is designed to be adopted by other applications and AI agents with as little
coupling as possible. There are exactly two contracts:

1. **Input**: a JSON *chart spec* (or plain CSV files) describing bars, trades,
   zones, equity, and indicators.
2. **Output**: an offline `.html` file plus (optionally) a sibling `lib/` directory.

Nothing about your strategy, database, or language leaks into the renderer.

## The minimal contract

A producer only has to provide, per timeframe, five parallel arrays anchored on
**epoch seconds (UTC)**:

```
time[], open[], high[], low[], close[]
```

Everything else — `overlay.trades`, `overlay.zones`, `equity`, `indicators`,
`stats`, `exchange`, `periodLabel` — is optional. The smallest possible spec is one
timeframe with one bar.

Full field reference: [`CHART_SPEC.md`](CHART_SPEC.md).

## Option A — call the CLI (language-agnostic)

Any process that can write a file and run a command can produce a chart:

```bash
# 1. Write spec.json  (from any language)
# 2. Render it
python chart.py render spec.json chart.html

# For a single portable file (no lib/ folder):
python chart.py render spec.json chart.html --inline-lib
```

Use this when the producer is not Python, or when you want a hard process boundary.

## Option B — call the Python API (in-process)

Copy `chart.py` and `assets/` into your project, then:

```python
from chart import spec, render, validate

s = spec("XAUUSD", {"D1": bars_block}, trades=trades, zones=zones,
         equity=equity, indicators=inds)
problems = validate(s)
if not problems:
    render(s, "chart.html")
```

`render` returns the output `Path`. It creates the output directory and copies the
chart library into `<out_dir>/lib/` automatically.

## Option C — CSV in, HTML out

If your system already emits CSV, skip JSON entirely:

```bash
python chart.py from-csv \
  --bars bars.csv --trades trades.csv --equity equity.csv \
  --symbol XAUUSD --timeframe D1 --period-label "D1 · XAUUSD" --out chart.html
```

Column names are auto-detected (e.g. `time`/`date`/`datetime`, `bid_open`, …).

## Option D — let the page fetch its spec at runtime

When the data changes often, or another service already serves the spec JSON, write a
loader page once and keep the JSON fresh:

```bash
python chart.py loader https://your-host/specs/xau.json chart.html
```

Open `chart.html` and it fetches that URL as JSON and renders it. Any loader page also
honours `?spec=<url>` to preview a different spec without re-rendering. Loader pages
must be served over HTTP/HTTPS (they cannot fetch from `file://`).

## Copying the reusable unit

Everything needed to render is:

```
chart.py
assets/viewer.html
assets/lightweight-charts.standalone.production.js
```

`cp` those into any project. No third-party Python packages are required — the
generator is standard library only. Verify with:

```bash
python -c "import chart; print(chart.SPEC_VERSION)"
```

## Steps an AI agent should follow

1. **Get bars as epoch seconds UTC** — not server time, not local time. If your source gives ISO
   timestamps, either convert them yourself or let `chart.to_epoch` do it (`"2024-01-01T00:00:00Z"` works;
   a naive string is read as UTC). Pass `tz="MYT"` (default) or `"UTC"` for how the page opens.
2. **Sort ascending and keep arrays equal length.** `validate` rejects unsorted time
   and length mismatches.
3. **Never round prices below the instrument's own digits** (5 for EURUSD/GBPUSD/AUDUSD/NZDUSD/USDCAD,
   3 for JPY pairs, 2 for gold). 4 decimals is a whole pip on a 5-digit pair and distorts most
   M1–M15 candles. `spec()` infers `precision` from the bars, so just pass the prices as they are.
4. **Include `volume` only if you want the histogram** — the viewer shows the pane and a
   Volume toggle when the series is present, and hides them when it is not (omitting it saves ~20%).
5. **Prefer `values` for indicators** you already computed; use `type`+`period` only
   as a convenience fallback (`sma`, `ema`, `bb`, `rsi`, `macd`). `rsi`/`macd`
   render on their own price scale.
6. **`validate` before `render`**, and surface the returned problem list to the user.
7. **Pick the delivery mode**: default (HTML + `lib/`) or `--inline-lib` for a single
   file you want to email, embed, or ship in a container with no static server.
8. **Add `stats`** if you have headline metrics (return, Sharpe, drawdown, trades) — the
   viewer shows them in a hideable top-right panel; format the values yourself.
9. **Shrink large pages with `compact=True` (`--compact`)** when payload size matters
   more than the JSON being human-readable.

## Producing bars from common sources

- **SQL**: `SELECT unix_timestamp(ts) AS time, open, high, low, close ... ORDER BY ts`.
- **Pandas DataFrame**: convert the index with
  `(df.index.asi8 // 1_000_000_000).tolist()` for epoch seconds, then map columns.
- **MT5 / MQL5**: bar `time` is already seconds; export directly.
- **REST API**: normalize the timestamp to UTC epoch seconds on the producer side.

Multi-timeframe pages are just multiple keys under `timeframes`. Provide every
timeframe you want the switcher to offer; the viewer opens on `defaultTimeframe`
(or the timeframe with the most bars).

## FTMO and Dukascopy data, and the clock

Two sources feed this research. **FTMO** bars — and FTMO costs — come from `C:\personalCode\tradingProjects\priceData`
only (native, BID, checked against M1 by default — `bars="m1"` builds them from M1; costs via
`pricedata.cost_model(symbol)` = its `COST_MODELS`); **Dukascopy** bars are UTC and are a cross-check,
never the FTMO data. The symbols are priceData's registry (`pricedata.SYMBOLS`, `price_data/symbols.json`, v0.12.0):
a symbol priceData's add job added has bars at once but NO cost model until a person adopts its prepared costs, so
`pricedata.cost_model` raises `pricedata.CostsPending` for it: quote no cost or R for it until then. ChartLab keeps everything **UTC internally** —
session timings are UTC based — and *displays* Malaysian time (UTC+8) by default with a
MYT / UTC switch in the page. The data is never shifted.

| source | raw labels | ChartLab |
|---|---|---|
| `ftmo` | FTMO server time: UTC+2, **UTC+3 during US DST** | converts to UTC |
| `dukascopy` | UTC | as is |

```python
import sys
sys.path.insert(0, r"C:\personalCode\tradingProjects")   # the folder that CONTAINS "chartlab"
from chartlab import pricedata, chart, sources

spec = pricedata.build_spec("EURUSD", ["M15", "H1", "H4"], max_bars=3000,
                            clock="ftmo", zones=zones, trades=trades,   # clock is REQUIRED with overlays
                            indicators="EMA50,RSI14", tz="MYT")
chart.render(spec, "eurusd.html", inline_lib=True)

df = pricedata.load_frame("EURUSD", "M15")       # UTC index: df.index.hour is a UTC hour
```

- ⚠ **Clock for what you hand in.** Trades, zones, equity and setup rows carry times, so `clock=`
  (`"ftmo"` = FTMO server time, `"utc"`, `"myt"`) is **required** whenever you pass any — a wrong guess
  is a silent 2–3 hour error. A time with its own zone (`...Z`, `+08:00`) is absolute.
  The stdlib-only `chart.py` cannot convert: give it UTC epochs.
- **Identifying a file:** `sources.detect(df)` / `python run.py chart --source auto --data FILE` read the
  tag, the column shape, then a weekend fingerprint (FTMO server-time labels of FX/metals never fall on a
  Sunday; UTC labels do). It prints the evidence and **refuses** to guess when nothing decides
  (`--assume ftmo|dukascopy` / `sources.resolve(df, "ftmo")` is the way out). `sources.to_utc(df)` converts,
  and never twice.
- **Setups from your own engine:** write a JSON list of rows and run
  `python run.py rows --rows rows.json --symbol EURUSD --timeframe M15 --clock ftmo --extra-tfs H1 H4 D1 --out <folder>`
  (row keys are in the README). A stop/target on the wrong side of the entry, a missing `--clock`, or a
  trigger outside the bars is refused with the row named — nothing is clamped or guessed.
- **Setups for the Workstation:** `setups_io.publish(system, study, rows, clock=..., symbol=..., timeframe=...)`
  (or `python run.py publish-setups ...`) writes `workspace/setups/<system>/<date>_<study>.json`, checked like the
  page and written atomically; the Setups tab shows it within seconds and keeps the owner's marks and notes in
  `<file>.review.json`. The guideline: `docs/SETUPS_GUIDE.md`.
- ⛔ **Clean years only (from 2022-01-01).** priceData's `data/clean` holds only its verified-clean years
  and that is all a page gets; an earlier `start` raises `pricedata.DataWarning`. `pre_clean=True` /
  `--pre-clean` adds, for context only, the earlier years whose prices priceData verified (FX from 2020,
  GBPUSD from 2019; none for metals/BTC); the page labels them. Never test or quote on them.
- ⚠ **Native higher timeframes can have holes.** `build_spec` compares each native M5…MN frame with
  M1 over the page's window and raises `pricedata.DataWarning` if bars are missing or differ; `rows` /
  `setup` print the same and how many pages show it. `bars="m1"` / `--bars m1` builds every timeframe
  from M1 (the reference priceData verifies against). priceData's own verdict (its manifest's
  `htf_verified`) is read too.
- **Every page says what its bars are:** the footer's data badge (spec `notes`) lists priceData's
  verdict, what the M1 check found on that page and any pre-clean years — `✓ Data` or amber `⚠ Data`.
- **Times need not be on the page's grid.** An M1-precise fill on an M15 page, or an M15 entry on the
  H1 button, is drawn at the bar that contains it. Give `net` a `netUnit` (`"R"`, `"pips"`; `"$"` is
  the default) so the page does not print R as dollars.
- Without pandas: `sys.path.insert(0, r"C:\personalCode\tradingProjects\chartlab"); import chart` and pass your own UTC bars.

## Interpreting the output

- A chart is a pure function of the spec — no runtime data access, no network calls
  (loader pages fetch their own spec and locate the chart library beside the page).
- Pages written by `render`/`render_file` work from `file://` and from any static server.
- For diagnostics, the page exposes `window.ChartLab.debug()` in the browser console,
  returning `{ ready, tf, bars, first, last, trades, zones, inds, stats, notes, notesWarn, drawerOpen,
  visible, view, painted: {trades, zones}, ... }` — `painted` lists what was actually drawn, so a page that renders
  but draws nothing is visible. Overlays are painted in the chart's own frame, so read `painted` after
  `window.ChartLab.frame()` (a Promise) when you have just changed something; `now` gives where each
  item belongs under the current scales. `window.ChartLab.setTF(tf)` switches timeframe and keeps the
  time window (the headless tests in `tests/test_viewer.py` drive pages this way).

## Performance and size guidance

| Concern | Guidance |
|---------|----------|
| Payload size | Roughly linear in bar count. Omit `volume` (saves ~20%). Do not round prices to save space. |
| Big pages | `render(..., compact=True)` / `--compact` base64-encodes bars for ~3x smaller JSON. |
| Many pages | Generate one HTML per chart and use `chart.gallery(dir)` for an index. |
| Nested catalogs | Pass `lib_dir="../../lib"` so every page shares one copy of the chart library. |
| Sharing | `--inline-lib` makes one file; otherwise keep `chart.html` and `lib/` together. |

A page with ~7,200 H4 bars is about 450 KB; a focused 2026 window is about 160 KB.

## What the viewer deliberately does NOT do

- It does not let users add indicators — indicators are provider-supplied and only toggleable.
- It only offers three drawing tools: Hand, Rectangle, Horizontal line.
- It never fetches data. If it is not in the spec, it is not on the chart.
- It never shifts the data. Times are UTC; `tz` (and the page's MYT / UTC buttons) only change the display, and
  the symbol's digits come from the spec's `precision`.

Keeping these constraints is what makes the output deterministic and easy to embed.
