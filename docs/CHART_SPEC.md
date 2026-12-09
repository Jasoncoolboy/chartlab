# ChartLab Chart Spec (version 1)

A chart is a single JSON object. `chart.render(spec, out.html)` reads it, inlines it
into the viewer template, and writes a self-contained interactive page.

> **Every time in a spec is a true UTC epoch** — bars, trades, zones, equity. `tz` only
> changes how the viewer displays them. If your data is in another clock, convert it first:
> FTMO priceData is **server time** (UTC+2, UTC+3 in US DST); `chartlab.sources` /
> `chartlab.pricedata` do that conversion for you.

Validate before rendering:

```bash
python chart.py validate spec.json
```

or programmatically with `chart.validate(spec)` (returns a list of problems; empty = valid).

## Top level

| Field              | Type              | Required | Notes |
|--------------------|-------------------|----------|-------|
| `version`          | int               | yes      | Schema version. Currently `1`. |
| `symbol`           | string            | yes      | Shown in the header, e.g. `"XAUUSD"`. |
| `exchange`         | string            | no       | e.g. `"retail CFD"`. Shown in the sub-header. |
| `periodLabel`      | string            | no       | e.g. `"D1 · XAUUSD"`. |
| `defaultTimeframe` | string            | no       | Key into `timeframes`. Defaults to the timeframe with the most bars. |
| `timeframes`       | object            | yes      | Map of `"D1"`, `"H4"`, `"W1"`, … to a **bar block**. |
| `overlay`          | object            | no       | `{ "trades": [...], "zones": [...] }`. |
| `equity`           | object or `null`  | no       | Equity curve; adds the bottom pane. |
| `indicators`       | object            | no       | Map of timeframe → list of **indicator** objects. |
| `stats`            | list or object    | no       | Metrics panel (top-right); see below. |
| `title`            | string            | no       | Overrides the page `<title>`. |
| `tz`               | `"MYT"` / `"UTC"` | no       | How the viewer DISPLAYS times when the page opens (default `MYT`, Malaysian time, UTC+8). The data is never shifted; the page also has MYT / UTC buttons, `?tz=UTC` in the URL, and remembers the last choice. |
| `source`           | string            | no       | Where the bars came from: `"ftmo"` or `"dukascopy"` (informational; set by the adapters). |
| `view`             | object            | no       | `{ "from": time, "to": time }` (UTC): the time range the page opens on. Without it the page opens fitted to every bar of `defaultTimeframe`. Setup pages set it to their pre/post window. `Fit` / double-click still shows every bar. |
| `notes`            | list              | no       | Data notes: what the bars are and how they were checked. Each is text or `{ "level": "info" \| "warn", "text": … }`. The footer shows a badge — `✓ Data`, or amber `⚠ Data: N warnings` when one warns — and clicking it lists them. `pricedata.build_spec` and the `rows`/`setup` commands write them (priceData's verification, the M1 check, pre-clean years). |
| `zoneOpacity`      | float 0–1         | no       | Fill opacity of the zones (default `0.22`); a zone's own `opacity` wins. The border is drawn at 0.85 and the label solid, whatever alpha the zone's colour carries. |
| `magnetPx`         | float 0–50        | no       | The crosshair is free; it snaps to the hovered candle's high, low or close when the pointer is within this many screen pixels of one (default `20`, was `6` before 0.4.2; `0` = never snaps, and the toolbar's **Magnet** box is hidden). `?magnet=<px>` in the URL overrides it. |
| `precision`        | int 0–8           | no       | Price decimals shown on the axis, legends and trade labels, and the scale compact encoding uses. Inferred from the bars when absent (`spec()`/`normalize()` write it; the viewer infers it for hand-written or loader specs): 5 for 5-digit FX, 3 for JPY, 2 for gold, never below 2. Set it explicitly only to show fewer or more digits than the data has. |

The chart opens on `defaultTimeframe` and switches between the provided timeframes
without reloading.

## Bar block

One entry in `timeframes`. All arrays must be the same length and ordered oldest → newest.

| Field    | Type            | Required | Notes |
|----------|-----------------|----------|-------|
| `time`   | int[]           | yes      | **Epoch seconds, UTC**, strictly ascending. |
| `open`   | float[]         | yes      | |
| `high`   | float[]         | yes      | |
| `low`    | float[]         | yes      | |
| `close`  | float[]         | yes      | |
| `volume` | float[] or null | no       | Optional. When present the viewer shows a volume histogram pane and a Volume toggle; when absent the control is hidden, so omit it to save space. |

Compact keys are also accepted and expanded: `t`→`time`, `o`→`open`, `h`→`high`,
`l`→`low`, `c`→`close`, `v`→`volume`.

```json
"timeframes": {
  "D1": {
    "time":  [1704067200, 1704153600],
    "open":  [2050.0, 2054.0],
    "high":  [2056.0, 2060.0],
    "low":   [2048.0, 2051.0],
    "close": [2054.0, 2058.0]
  }
}
```

## Trade objects (`overlay.trades`)

| Field        | Type   | Required | Notes |
|--------------|--------|----------|-------|
| `dir`        | string | yes      | `"long"` / `"short"` (also accepts `1`/`-1`, `buy`/`sell`, `l`/`s`). |
| `entryTime`  | time   | yes      | |
| `entryPrice` | float  | yes      | |
| `lots`       | float  | no       | Displayed in the legend. |
| `exitTime`   | time   | no       | Omit for an open trade. |
| `exitPrice`  | float  | no       | |
| `net`        | float  | no       | P/L shown on the trade and in the Trades drawer. |
| `netUnit`    | string | no       | Unit of `net`: `"$"` (default, shown whole: `+$400`), `"R"` (`−1.07R`) or `"pips"` (`+12.3 pips`). Aliases `usd`, `r`, `pip`; anything else is refused. |
| `reason`     | string | no       | e.g. `"tp"`, `"sl"`, `"signal"`, `"end"`. |
| `sl`         | float  | no       | Stop loss line. |
| `tp`         | float  | no       | Take profit line. |

Aliases accepted: `direction`/`side` for `dir`; `entry_time`/`time`, `entry_price`/`price`;
`exit_time`, `exit_price`, `stop` for `sl`, `target` for `tp`, `net_unit` for `netUnit`.

Trade and zone times need not be bars of the timeframe on screen: an M1-precise fill on an
M15 page, or an M15 entry on the H1 button, is drawn at the bar that **contains** it (the
Trades drawer keeps the exact minute). A time before the first bar, or past the last bar's
own span, is off the page.

## Zone objects (`overlay.zones`)

A shaded rectangle spanning two times and two prices.

| Field   | Type   | Required | Notes |
|---------|--------|----------|-------|
| `start` | time   | yes      | |
| `end`   | time   | yes      | |
| `low`   | float  | yes      | |
| `high`  | float  | yes      | |
| `label` | string | no       | Drawn inside the rectangle, cut to its width with `…`; the full text shows in the status bar when the cursor is inside the zone. |
| `color` | string | no       | CSS hex (`"#f5c542"`) or `rgb(...)` / `rgba(...)` (its alpha is not used: the fill takes the opacity below, the border 0.85). |
| `opacity` | float 0–1 | no    | This zone's fill opacity; else the page's `zoneOpacity`, else 0.22. |
| `style` | `"box"` / `"line"` | no | `"line"` draws ONE price level (at the middle of `low`..`high`) with no fill — a measured fill, an order price. A zone whose `low` equals its `high` is drawn as a line too. Default `"box"` (not written). |
| `width` | float, 0 < px ≤ 6 | no | A line's stroke width in screen pixels; default 1 px (standard viewer) / 0.5 px (review theme). |

Aliases: `from`/`to` for `start`/`end`, `lo`/`bottom` for `low`, `hi`/`top` for `high`.

A zone that starts before the page and ends after it spans the whole page; one that ends
before the page or starts after it is not drawn.

## Equity object (`equity`)

| Field   | Type    | Required | Notes |
|---------|---------|----------|-------|
| `time`  | int[]   | yes      | Epoch seconds UTC, ascending. |
| `value` | float[] | yes      | Same length as `time`. |
| `label` | string  | no       | Legend text, default `"Equity"`. |

The equity pane shares the main chart's time axis and can be hidden with its checkbox.

## Stats panel (`stats`)

A provider-supplied list of summary rows shown in a panel at the top-right of the
chart. Purely informational; the user can hide it with the **Metrics** checkbox.

| Field   | Type            | Required | Notes |
|---------|-----------------|----------|-------|
| `label` | string          | yes      | Row label, e.g. `"Sharpe"`. |
| `value` | number or string| yes      | Rendered as-is (format it yourself for `%`/`$`). |
| `tone`  | string          | no       | `"up"` (green) or `"down"` (red). `pos`/`good` and `neg`/`bad` also accepted. |

A `{"label": value, ...}` object is also accepted. When `tone` is omitted the
viewer infers it from a leading `+`/`-` or the sign of a number.

```json
"stats": [
  { "label": "Return", "value": "+22.59%", "tone": "up" },
  { "label": "Max DD", "value": "-22.51%", "tone": "down" },
  { "label": "Trades", "value": 117 }
]
```

## Indicator objects (`indicators["D1"]`, …)

Indicators are **provider-supplied** and only toggled by the user, never added.

| Field    | Type            | Required | Notes |
|----------|-----------------|----------|-------|
| `name`   | string          | yes      | Chip label, e.g. `"SMA50"`. |
| `color`  | string          | no       | CSS hex. A palette is used if omitted. |
| `width`  | int             | no       | Line width, default `1`. |
| `on`     | bool            | no       | Initial visibility, default `true`. |
| `values` | (float\|null)[] | no       | Explicit series aligned to the timeframe's `time`. **Preferred.** |
| `type`   | string          | no       | Fallback if `values` is absent: `"sma"` (default), `"ema"`, `"bb"`, `"rsi"`, or `"macd"`. |
| `period` | int             | no       | Period used by the fallback `type`, default `20` (`14` for `rsi`; ignored by `macd`, which uses 12/26/9). |
| `scale`  | string          | no       | With `values` (v0.15.0): draw the line on its own scale named so, in the bottom quarter, instead of over the candles; lines with the same `scale` share it (an RSI and its 70). The candles then keep the top 70 %. |
| `precision` | int 0–8      | no       | With `scale`: the decimals on that scale (default: the spec's `precision`). |

When `values` is supplied the viewer plots it as-is; when absent it computes the
indicator from the timeframe's `close` using `type`/`period`. `rsi` and `macd`
are drawn on their own price scale so they do not squash the candles. Chips
appear only for indicators present in the spec.

```json
"indicators": {
  "D1": [
    { "name": "SMA50", "type": "sma", "period": 50, "color": "#e5a93d", "values": [null, null, 2058.0] }
  ]
}
```

## Times

`time` values are always **epoch seconds in UTC**. Session timings are UTC based, so nothing
in the spec is ever shifted to a display zone. The builder helpers also accept:

- an integer/float epoch (returned as-is),
- an ISO-8601 string such as `"2024-01-01T00:00:00Z"`,
- a `datetime` (`tzinfo` assumed UTC when naive).

`chart.to_epoch(value)` performs the conversion; `chart.to_iso(seconds, tz="UTC", suffix=False)`
formats one back in `UTC` or `MYT`.

## Programmatic construction

Use `chart.spec(...)` to normalize flexible inputs into a valid spec, then
`chart.validate(...)` and `chart.render(...)`:

```python
from chart import spec, render, bars_from_rows, trades_from_rows, zones_from_rows

s = spec(
    "XAUUSD",
    {
        "D1": bars_from_rows(rows),                       # dict or sequence rows
        "H4": {"time": [...], "open": [...], ...},        # already-normalized block
    },
    exchange="retail CFD",
    period_label="D1 · XAUUSD",
    default_tf="D1",
    trades=trades_from_rows(trade_rows),
    zones=zones_from_rows(zone_rows),
    equity={"time": [...], "value": [...], "label": "Equity"},
    indicators=[{"name": "SMA50", "type": "sma", "period": 50}],
)
render(s, "out.html", title="XAUUSD D1", inline_lib=False)
```

## Builder helpers

| Function | Purpose |
|----------|---------|
| `to_epoch(v)` / `to_iso(sec)` | time conversion |
| `bars_from_rows(rows, ...)` | rows → bar block (dict by column name, or positional) |
| `trades_from_rows(rows)` | rows → normalized trades |
| `zones_from_rows(rows)` | rows → normalized zones |
| `indicators_from_rows(rows)` | rows → normalized indicators |
| `stats_from_rows(rows)` | rows / `{label: value}` → normalized stats |
| `norm_view(view)` | `{from, to}` / `(from, to)` → the `view` field (raises on a bad range) |
| `notes_from_rows(rows)` | text / `{level, text}` (or a list) → the `notes` field (raises on an unknown level or empty text) |
| `norm_net_unit(unit)` | `"$"` / `"R"` / `"pips"` (+ aliases) → the `netUnit` field |
| `encode_block(block)` / `encode_timeframes(blocks)` | bar block(s) → compact base64 |
| `bars_from_csv(path, ...)` | CSV → bar block (auto-detects columns) |
| `infer_precision(*series)` | decimals needed to show every price exactly (floor 2, cap 8) |
| `TIMEZONES`, `DEFAULT_TZ` | the display zones (`UTC`, `MYT` = +28800 s) and the default (`MYT`) |
| `trades_from_csv(path)` / `equity_from_csv(path)` | CSV → trades / equity |
| `parse_indicators("SMA50,EMA200,BB20,RSI14,MACD")` | shorthand → indicator definitions |
| `spec(...)` | assemble a validated spec |
| `validate(spec)` | list of problems (empty = valid) |
| `render(spec, out, ...)` | write the HTML page |
| `render_file(spec_path, out, ...)` | load + validate + render |
| `render_loader(out, spec_url, ...)` | write a page that fetches its spec at runtime |
| `gallery(dir)` | write an index page listing the charts |

## Rendering options

`render(spec, out_path, *, title=None, viewer=None, lib=None, inline_lib=False, lib_dir="lib", compact=False, spec_url=None)`

- `title` — page title; defaults to `spec["title"]`/`symbol`.
- `viewer` / `lib` — override the template or chart library paths.
- `inline_lib=True` — base64-embed the chart library so the HTML is a single
  portable file (no sibling `lib/` directory). Otherwise the library is copied to
  `<out_dir>/lib/` and referenced relatively.
- `lib_dir` — directory (relative to the page) that holds the chart library. Use
  this to make many nested pages share one copy, e.g. `lib_dir="../../lib"`.
- `compact=True` — base64-encode each bar block (absolute `uint32` time + prices
  stored as `int32` at `10**precision`, the scale travelling in the block as `s`) for a
  page roughly 3x smaller. Decoding is exact at the spec's precision; a price that
  would overflow `int32` at that scale raises `ValueError` instead of being rounded.
  Pages written before 0.3.0 have no `s` and decode at `1e4`. The JSON is no longer
  human readable but renders identically; the payload stays `<`-escaped.

## Picture mode (`?shot=1`, v0.15.0)

`page.html?shot=1` shows only the chart and one caption line (the spec's `title`): no toolbars, footer, notes or
stats. When the opening view has settled the page sets `window.__chartlabSettled = true`. The alert pictures
(`pictures.py`) load a page this way in a headless browser and take a screenshot.

## Loading the spec at runtime

`render_loader(out, spec_url, ...)` writes a page whose inline payload is `null`
and which fetches `spec_url` as JSON when opened. This suits data that changes
often (regenerate the page once, keep serving fresh JSON) or specs produced by
another system. The spec is the same object documented here.

The loader also honours a `?spec=<url>` query parameter, which overrides the
baked-in URL — useful for previewing any spec from one page.

```bash
# Write loader.html; it fetches specs/xau.json next to itself when opened.
python chart.py loader specs/xau.json loader.html --title "XAUUSD"
# or the same page with an override:
#   loader.html?spec=https://example.com/other.json
```

Pages written by `render`/`render_file` keep the spec inlined and need no server
(they work from `file://`); loader pages need to be served over HTTP/HTTPS.
