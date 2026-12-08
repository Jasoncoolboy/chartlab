# Setups for the Workstation: the guideline for any system

ChartLab 0.14.0 (round 5 Phase 7, owner request 12). Any system, such as engulfingCore, MSNR, a backtester or a
notebook, hands its setups to the Workstation's **Setups** tab by writing one JSON file per study run into ChartLab's
inbox. One call writes it: `setups_io.publish(...)`. The page lists the file within seconds, without a reload. Your
review marks and notes are saved beside the file and survive the next run.

A page is a picture, not evidence. ChartLab checks the shape of every row (side, stop and target on the right side,
known keys, unique ids, a clock), **not** causality. Your system must prove its own setups have no look-ahead, and
FTMO bars and costs come from priceData only.

## 1. Publish from Python

```python
import sys
sys.path.insert(0, r"C:\personalCode\tradingProjects")         # the folder that CONTAINS chartlab
from chartlab import setups_io

path = setups_io.publish(
    "engulfingCore", "s8e", rows,      # system, study, a list of dicts (one per setup, keys in §3)
    clock="ftmo",                      # REQUIRED: the clock of every bare time in the rows: ftmo | utc | myt
    symbol="EURUSD",                   # for rows without their own "symbol"
    timeframe="M15",                   # the timeframe every setup of this file opens on
    meta={"commit": "abc1234", "data_end": "2026-12-08 23:59", "notes": "book D, net after FTMO costs"},
)
# -> C:\personalCode\tradingProjects\chartlab\workspace\setups\engulfingCore\2026-12-09_s8e.json
```

* `workspace=` writes to another ChartLab workspace (the server's `--workspace`), `date="YYYY-MM-DD"` names another
  day. `setups_io.check(rows, clock=..., symbol=..., timeframe=...)` runs the checks without writing anything.
* One timeframe per file. Setups found on M15 and on H1 are two studies (`s8e-m15`, `s8e-h1`).
* At most 200,000 rows in one file. Split a bigger study.

## 2. Publish from the command line

```bash
python run.py publish-setups --system engulfingCore --study s8e --rows rows.json \
  --clock ftmo --symbol EURUSD --timeframe M15 [--commit abc1234] [--data-end "2026-12-08 23:59"] \
  [--notes "book D"] [--date 2026-12-09] [--workspace C:\somewhere\ws]
```

`rows.json` is either a list of rows or a whole document (§4); flags win over the document's own `clock`,
`symbol`, `timeframe` and `meta`. A refusal exits with code 1, names the row, and writes nothing.

## 3. The rows

The same keys as `python run.py rows` (`setups.setups_from_rows`; every alias is in the README, "Setups from
another system's rows"):

| key | | |
|---|---|---|
| `id` | strongly advised | **keep it stable across runs**: your marks and notes are kept by id. Build it from the setup itself (`EURUSD-202611201015-L`), never from a row number. Letters, digits, `.`, `_`, `-`; unique in the file |
| `dir` | required | `long` / `short` (`1` / `-1`, `buy` / `sell`) |
| `entry_time`, `entry_price` | required | a bare time is read in `clock`; epoch seconds, ISO strings, datetimes, pandas Timestamps |
| `stop`, `target` | | a long stop must be below the entry and its target above (the reverse for a short), otherwise the row is refused |
| `trigger_time` (`arm`) | | centres the chart; default the entry time |
| `zone` | | one zone or a list: `start`, `end`, `low`, `high`, optional `label`, `color` |
| `exit_time`, `exit_price`, `net`, `net_unit` | | the outcome; `net_unit` `R`, `pips` or `$`. Say in `meta.notes` what `net` includes (FTMO costs from priceData?) |
| `symbol`, `label`, `reason`, `lots` | | `symbol` wins over the file's |

numpy and pandas values are converted: a Timestamp or `datetime64` becomes an ISO string (a tz-aware one keeps its
offset), a numpy number a plain one, and NaN, `NaT` and `pd.NA` become `null` (an open trade's missing exit is fine).

## 4. The file

`<workspace>/setups/<system>/<YYYY-MM-DD>_<study>.json`. The day is the **Malaysian** day of `meta.generated_at`
(UTC). Publishing the same study again on the same day replaces the file; a new day makes a new file, so older runs
stay listed under their dates.

```json
{"meta": {"system": "engulfingCore", "study": "s8e", "generated_at": "2026-12-08T17:50:00Z",
          "commit": "abc1234", "data_end": "2026-12-08 23:59", "notes": "book D"},
 "clock": "ftmo", "symbol": "EURUSD", "timeframe": "M15",
 "rows": [{"id": "EURUSD-202611201015-L", "dir": "long", "entry_time": "2026-11-20 10:15", "entry_price": 1.085,
           "stop": 1.083, "target": 1.089}]}
```

* System and study names: letters, digits, `.`, `_`, `-`, starting with a letter or digit, up to 61 characters, not
  ending in a dot or `.review`, and not a Windows device name (`CON`, `NUL`, `COM1`, ...). Anything else is refused,
  so a name can never leave the inbox.
* The write is **atomic**: a temp file in the same folder, then one rename. The page never reads half a file, and a
  failed write keeps the old file (tested: 40 re-publishes under a reader that polls without pause).
* Old flat files (`workspace/setups/<name>.json`, as before 0.14.0) are still read; they are listed under "(no
  system)". Files you write by hand must have the same shape and a `clock`.

## 5. Before anything is written

The rows go through the page's own rules, on the very text that will be written. Any fault refuses the whole file,
names the row and its id, and writes nothing:

```
row 2 (id 'eg-3'): a long stop must be on the losing side of the entry (entry 1.08, stop 1.09)
row 2 (id 'eg-1'): duplicate setup id 'eg-1'
row 0: missing required 'entry_time'
```

Also refused: no clock or an unknown one, an unknown timeframe, a row with no symbol when the file has none, a bad
system, study or date, more than 200,000 rows, and `meta.system` / `meta.study` that disagree with the arguments.

## 6. Clocks

`clock` says how every **bare** time in the rows is read: `ftmo` (FTMO server time: UTC+2, UTC+3 on the US DST
calendar, from the second Sunday of March to the first Sunday of November), `utc` or `myt`. A time with its own offset
(`...Z`, `+08:00`, a tz-aware Timestamp) is absolute and needs no clock. Never hand-roll the FTMO offset: ChartLab
converts with `sources.ftmo_server_to_utc`. The page shows Malaysian time, or UTC with the button; the date filter
uses the day on screen.

Tested against an independent reference (New York time + 7 h with `zoneinfo`) across both 2026 switches; on
2026-03-09 FTMO is already UTC+3 while the EU rule would still say UTC+2.

## 7. On the page

* **Setups** tab: the system box (or "every system"), then its studies, newest date first, each with its count and
  symbols. Click a study to open it. The symbol chips filter it ("EURUSD 8", "GBPUSD 6").
* Filters: side, result (win, loss, flat, no result), your mark, and a first / last day. "N shown of M".
* Click a setup, or press ↑ / ↓ (after clicking in the list) or `[` / `]`: the chart goes to the setup's symbol and
  timeframe and shows its zone, entry, stop, target and exit.
* ✓ ✗ ? mark a setup (click again to clear). The note box keeps a note on the current setup; it saves itself after
  you stop typing.
* A new file appears without a reload: the listing is polled every 3 s while the tab is open (15 s otherwise; nothing
  while the tab is hidden). When the open file is rewritten, it is read again in place: the current setup, the filters
  and the chart's view stay, and the chart redraws the setup from the new file. A file removed from the inbox says so.
  A rewrite the page cannot use (damaged JSON, a refused row) is reported once and the last good version stays on the
  page until the file changes again; a failure that may pass (the server busy) is tried again 15 s later.
* The list draws 200 rows at a time and more as you scroll, so a 5,000-row file opens at once.
* Link to a setup: `/?setups=engulfingCore/2026-12-09_s8e&setup=EURUSD-202611201015-L`.
* **Paste** still takes rows (JSON) for a one-off look; pasted rows have no review.

## 8. Your review, and reading it back

Marks and notes are kept in `<file>.review.json` beside the file:

```json
{"marks": {"EURUSD-202611201015-L": "good", "EURUSD-202611210900-S": "bad"},
 "notes": {"EURUSD-202611201015-L": "entry one bar late"}, "rev": 7, "saved_at": "2026-12-09T03:12:40Z"}
```

* A re-run of the study replaces the setups file, never the review: marks follow the ids. A mark on an id the new run
  no longer has stays in the review file; it shows again if the id comes back.
* Every save carries the revision it was based on. If another window saved meanwhile, the server refuses (409) and
  returns its review; the page puts its own unsaved edits on top and saves again, so both windows' marks are kept. A
  save that fails (server stopped) is tried again every 5 s, and closing the tab before then asks first.
* Marks: `good`, `bad`, `maybe`; a note is at most 2,000 characters.

Read it back into your system:

```python
from chartlab import setups_io
box = setups_io.Inbox()                              # or Inbox(workspace) for another workspace
rv = box.review("engulfingCore/2026-12-09_s8e")      # {"marks": {...}, "notes": {...}, "rev": n, "saved_at": ...}
bad = [i for i, m in rv["marks"].items() if m == "bad"]
```

## 9. The API

`GET /api/setups` (the listing: `items` with `name`, `system`, `study`, `date`, `count`, `symbols`, `timeframe`,
`clock`, `meta`, `mtime`, `size`, or `error` for a damaged file; `stamp` changes only when a file changes),
`GET /api/setups/<system>/<date>_<study>` (the setups in UTC epoch seconds, plus `review`, `meta`, `mtime`),
`GET|PUT /api/setup-review?name=<system>/<date>_<study>` (PUT `{marks, notes, base}`; a stale `base` gets 409 with the
saved review), `POST /api/setups/parse` (Paste). A name that would leave the inbox gets 400.

## 10. Speed (`python tests/bench_round5.py setups`, this PC, 2026-12-09)

| | |
|---|---|
| publish 5,000 rows with UTC epochs (every check, then the atomic write) | 145 ms |
| publish 5,000 rows with FTMO server-time strings | 190 ms (10.9 s before v0.14.0's scalar path) |
| the listing of 201 files, cold (every file read once) | 115 ms |
| the listing, a poll (cached: one stat per file) | 16 ms |
| GET one 5,000-row file, UTC / FTMO clock (parse + JSON) | 127 / 152 ms |
| the page: the 5,000-row list painted (the first 200 rows) | 52 ms (718 ms when every row was drawn) |
| the page: a filter (2,500 of 5,000 rows) | 34 ms |
| the page: the next 200 rows, scrolled to | 68 ms |

Tests: `tests/test_round5_setups.py` (publishing, refusals, clocks, the atomic write, the inbox, the review and its
conflicts, the CLI, the server and the page in headless Edge).
