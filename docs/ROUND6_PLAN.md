# Round 6 plan: alert pictures, the push stream, static pages in tabs (2026-12-09)

Status: **PLAN, waiting for the owner's go** (global rule: a plan is approved before code). Nothing below is built yet.

## 1. The owner's words (2026-12-09, evening)

> "if i open the desktop shortcut it will be running chartlab with --live right? i will do that if so. please do update
> the docs accordinly. prepare to send chart picture if browser exists in server support. or else no no need send pic
> auto detect please. whats the usefulness of push stream rather than polling? if better efficiency please do proceed to
> do that. ofcourse always would prefer the live version of the chartlab. what do you mean push channel for the pgae?
> read the zones that i draw for what purpose? you can create a pyhton to give a decision? yes opening static chart in
> workstation would be good maybe liek in a tab which can be closed and not disrupt usual anlaysis and or drawings.
> please do update the pricedata docs accoridngly and update git properly."

## 2. Answers

1. **The desktop shortcut runs live.** `scripts\ChartLab.ps1` starts `python run.py serve --live` (line 122). With
   the terminal closed it still starts, and live begins by itself once the terminal opens.
2. **"Push channel for the page"** is the same thing as the push stream (it was listed twice). §4.
3. **Reading your drawn zones from Python.** The idea: a helper that lets any Python system (engulfingCore, a
   backtest) read the rectangles and lines you draw in the Workstation. Possible uses:
   - test your hand-drawn zones on history: how often price came back, how far it reacted;
   - compare your zones with the EG / EF engine's zones (which of yours the engine also sees);
   - let a system act only inside zones you drew.

   **A "decision" tool is a question for you (§7 Q9), not part of this plan.** A tool can report facts about a zone at
   once (price is inside it now, the engine's state there). A buy / sell decision needs a rule. Every rule tested so
   far failed out of sample (the standing research verdicts), so any decision rule would first be tested like the others:
   - no look-ahead, shown by cutting the data;
   - priceData costs;
   - the random-direction control.

## 3. F1: a chart picture with each alert message (v0.15.0)

**What you get.** A Telegram or e-mail alert carries a picture of the chart at the moment it fired. If no browser is
found, the message goes as text only, as today. Nothing to set up: ChartLab detects it.

**Measured on this PC (2026-12-09, prototype in scratch, not project code).** Edge is installed. One picture through
headless Edge with a throw-away profile took 1.34 / 1.40 / 1.43 s in three runs:

| step | time |
|---|---|
| start Edge | 0.54–0.70 s |
| load and paint | 0.42–0.57 s |
| screenshot | 0.12–0.14 s |
| close | 0.16–0.18 s |

- Building the page took 0.24 s.
- The PNG was 34 kB at 1000 × 560.
- No page errors.

**Design.**
- `browser.py` (new, in the package): the headless driver moves out of `tests/cdp.py`, which then imports it. Product
  code never imports from `tests/`.
- Detection: Edge (both Program Files paths), then Chrome, then `PATH`; an override `CHARTLAB_BROWSER`; the
  `websockets` package must be importable. The result is cached and re-checked every 10 minutes, so a browser
  installed later is found.
- The Channels panel shows the result, for example "Chart pictures: on (Microsoft Edge)" or "Chart pictures: off, no
  browser found: messages go as text". It has a switch per channel (default on when a browser exists) and a "Send a
  test picture" button.
- `pictures.py` (new) builds the static page for one fired event:
  - **Symbol and timeframe:** the alert's own timeframe for bar-close, indicator and multi-condition alerts. A price
    alert (touch / cross / zone / move) has none; from now on it stores the timeframe of the chart it was made on
    (`chart_tf`). Older alerts use M15 (Q1).
  - **Bars:** 120 bars ending at the fired bar. The fired bar is drawn as it stood at the fire minute, built from M1 up
    to that minute (live M1 included). **No bar after the fire time is drawn.**
  - **Marks:** the alert's level, line, zone or period level, the fired bar marked with its time in Malaysian time,
    and the indicators an indicator alert uses. The title reads "name · symbol tf · price · time". Prices are shown
    at the instrument's own digits.
  - **Picture mode** in the static viewer (`#shot`): no toolbars, the view fitted.
- **When the picture is made.** In the alert SENDER thread, never in the engine's check pass, so detection timing does
  not change:
  - one browser session for all the pictures due in that pass;
  - a 20 s limit per picture;
  - the picture is saved as `workspace/alerts/pictures/<seq>.png`, and retries, the Log's re-send and a restart reuse
    it;
  - pictures older than 30 days are deleted.
- **Sending:**
  - Telegram `sendPhoto` (multipart, stdlib). The caption is the message when it fits Telegram's 1,024 characters.
    Otherwise the text goes first and the photo follows with a short caption. If `sendPhoto` is refused, the text is
    sent anyway: the alert must always arrive.
  - E-mail: the PNG attached.
  - Webhook: text as today (Q4).
  - A digest: its text, then up to 10 pictures (a Telegram album; e-mail attachments) (Q5).
  - The heartbeat and the "ChartLab stopped" messages have no picture.
- **The Log** shows each channel's result with the picture's: "sent + picture", or "sent, picture failed: <why>".

**Tests** (`tests/test_round6_pictures.py`). Every channel points at the local fake endpoint; no real message is sent.
- The picture's bars end at the fire bar. Planted control: a builder that takes the frame to its end must fail.
- A 5-digit pair and gold: prices at their digits.
- No browser (forced): text only, and the reason is in the Log.
- Telegram: the multipart body, the caption cut, the text-only fallback on a 400.
- E-mail: the attachment, through a local fake SMTP server.
- A retry renders once (a counter).
- A digest album.
- The sender is not blocked: a slow picture does not delay detection, timed against the engine's pass.
- Bench: pictures per second; the sender's time per message with and without a picture.

**A real check only with you.** A real Telegram picture goes to your channel only when you press "Send a test
picture".

## 4. F2: the push stream (v0.16.0)

**Why, honestly.** Today each open window ASKS the server on a timer, in live mode:

| request | how often |
|---|---|
| `/api/live` | every second, per live chart |
| `/api/alerts/events` | every second |
| `/api/alerts/distance` | every 2 s, while needed |
| `/api/quotes` | every 5 s |

A 4-chart window makes about 5.7 requests a second, about 20,000 an hour. It makes them whether or not anything changed:
at the weekend, with the terminal closed, and once more for each extra window.

What one request costs: about 0.4 ms of server time with keep-alive (round 5 Phase 2), plus the browser's side.

With a push stream the server SENDS changes over one open connection per window, the moment the live layer has them.

| | polling now | push stream |
|---|---|---|
| requests | ~5.7 a second per 4-chart window | one connection; a message only when something changed |
| a new tick on screen | 0–1 s after the live layer's sync (0.5 s on average) | within ~0.1 s of the sync |
| an alert's toast in the page | 0–1 s after it fired | at once |
| nothing changing (weekend, terminal closed) | the same 5.7 a second | a keep-alive every 15 s |
| server CPU | already small (~0.2 % of one core per window) | smaller; the saving is small in absolute terms |

So yes, it is more efficient. The CPU saving is small, because polling is already cheap. The gains you will notice:
- price and alerts on screen about half a second sooner;
- nothing running when nothing changes;
- it scales with windows.

Polling stays as the fallback.

**Design.**
- `GET /api/stream?charts=EURUSD:M15:<last bar>,...` returns Server-Sent Events (stdlib, `text/event-stream`).
  - The page opens it in live mode. It re-opens it when its charts change (a new symbol or timeframe, a layout).
  - The browser's EventSource reconnects by itself.
  - Each chart re-sends its last bar, so nothing is lost across a reconnect or a server restart.
- `stream.py` (new) `LiveHub`: one thread wakes after each live-layer pass and computes, per connection:
  - per chart: the same answer as `/api/live` (`feeds.live_bars`: completed bars after the last one sent, the
    forming bar, `rev`);
  - the watchlist quotes that changed;
  - new alert events;
  - the distance list, every 2 s while the Alerts tab or a period line wants it;
  - the live status (terminal closed / back / paused);
  - a ping every 15 s.

  Each connection has a bounded queue. A stalled window loses only its own stream and falls back to polling; it never
  slows the hub.
- **Wake-up.** priceData gets one small hook (its own PR, Q6): `LiveSync.wait_pass(after, timeout)`, a
  `threading.Condition` notified at the end of each `step()`. ChartLab also works with an older priceData by checking
  the forming bars every 200 ms in-process.
- **Page:** `assets/workstation/stream.js` (new). It feeds the existing `liveApply` / alert / quote / banner code; the
  1 s timers stop while the stream is healthy.
  - Fallback: no message for 20 s, or 3 errors in a row → back to today's polling, and the stream is tried again every
    30 s.
  - A hidden window keeps its stream but skips painting. It catches up when shown.

**Tests** (`tests/test_round6_stream.py`, on priceData's own fake terminal, as `test_live_feed` does).
- **Same bars both ways:** a page on the stream and a page on polling, over the same fake minutes, show bar-for-bar
  identical charts. Planted control: a stream that drops one bar must fail it.
- Reconnect and server restart: no bar lost, none doubled.
- A revised bar (`rev`) reloads the chart, as today.
- Fallback to polling when the stream is cut, and back.
- A stalled client does not delay the others.
- Before / after, measured: requests per minute per window, server and browser CPU, and the time from the live sync
  to the paint (a stamp in each message).

## 5. F3: static pages in closable tabs (v0.17.0)

**What you get.** A tab strip above the charts:
- **Charts** is your usual desk, always first, and cannot be closed;
- one more tab per opened static page (a ChartLab page or setup page, for example engulfingCore's), each with ×.

Opening or closing a page never touches your layout, drawings, alerts or live charts. The desk stays loaded behind the
tab: switching back is instant, and live bars that arrived meanwhile are shown.

**Design.**
- **Open a page:**
  - "Open page…" in the top bar (a file picker: `.html` or a spec `.json`);
  - drag a file onto the Workstation;
  - the Exports list (pages you exported);
  - `?page=<id>` in the URL.
- **Storage:**
  - `POST /api/pages` keeps the file in `workspace/pages/<id>.html`; a spec `.json` is rendered with `chart.render`.
  - The page is served at `/pages/<id>.html`, its `lib/` from ChartLab's own `assets`.
  - Open tabs are kept in `layout.json` (`pages`), so they come back after a reload or restart.
  - A "Pages" list deletes old files.
- **Isolation:** each page runs in an `<iframe sandbox="allow-scripts">` without same-origin.
  - It cannot call `/api/*` as the Workstation and cannot read its storage.
  - The static viewer already wraps its own `localStorage` in try / catch.
  - Its drawings stay inside the page and are lost when the tab closes (Q7).
- While a page tab is in front, the desk's charts skip painting. Live data and alerts keep running.

**Tests** (`tests/test_round6_pages.py`, headless Edge, scratch workspace).
- Open, switch, close: the desk's `layout.json` minus `pages`, the drawings and the alerts are byte-identical before
  and after.
- Planted control: a page that tries to PUT `/api/layout` from inside its frame must be refused.
- Live bars that arrive while a page is in front are on the desk when you switch back.
- Tabs come back after a reload.
- A 5-digit pair page shows 5 digits.
- A 30 MB page opens. The open time is measured.

## 6. Phases and release

One branch, one PR and one minor version per feature, as in round 5. Each merge commit gets an annotated tag
`vX.Y.Z` ("ChartLab X.Y.Z (date)"), pushed.

| phase | contents | repo | release |
|---|---|---|---|
| 1 | F1 alert pictures | ChartLab | v0.15.0 |
| 2 | F2 push stream | priceData (the `wait_pass` hook, its own PR, merged first), then ChartLab | v0.16.0 |
| 3 | F3 static pages in tabs | ChartLab | v0.17.0 |

Each phase ends with:
- the full suite (423 tests today);
- before / after timings in this file's §8;
- README, CHANGELOG, NEXT-SESSION;
- screenshots looked at.

A real run uses port 8799 and a scratch workspace, never your 8765 or workspace. If your ChartLab is running, a test
server is not started with `--live` (one live writer per priceData root).

## 7. Questions, with the default used if you just say go

| # | question | default |
|---|---|---|
| Q1 | Picture timeframe for a price alert made before this change (no chart timeframe stored) | M15 |
| Q2 | Picture contents | candles + the alert's marks (+ an indicator alert's indicators); your own drawings NOT included |
| Q3 | Bars in the picture | 120, ending at the fired bar |
| Q4 | Which channels get the picture | Telegram and e-mail; webhook stays text |
| Q5 | A digest (a burst of alerts) | its text, then up to 10 pictures |
| Q6 | The small priceData hook for the stream | yes (its own PR); ChartLab still works without it |
| Q7 | Drawings made inside a static page tab | kept only while the tab is open (no save) |
| Q8 | Order | pictures, then the push stream, then page tabs |
| Q9 | Zones you draw, read from Python: which "decision" do you want? | not built until you say what it should decide. **Answered 2026-12-09: "leave it be, later will plan for a feature or as an indicator to integrate the drawing of the zones from python projects. keep in future plan and dont ask for now"** - NEXT-SESSION "Future plan" |

## 8. Progress and timings

### Phase 1, alert pictures: v0.15.0 (2026-12-09)

Done as planned (section 3), with Q1-Q5's defaults. What changed: CHANGELOG 0.15.0. Tests
`tests/test_round6_pictures.py` (25): the cut-at-the-fire comparison (300 synthetic fires, 52 real ones) and its
planted leak (caught in 238 of 243 synthetic fires and on real data), the senders, the engine, the page.
A picture costs about 1.3 s for the first of a pass and 0.4 s for each next one; it is made in the sender, so an
alert's text is never later than before. A message with its picture reaches Telegram about 1.6 s after the fire.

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

Seen on the pictures (looked at, 2026-12-09): an oscillator's own scale sits under the candles, and the price axis'
labels run on beside it (lightweight-charts 4.2.0 draws an overlay scale that way; the static viewer has no panes).

### Phase 2, push stream: v0.16.0 (2026-12-09)

Done as planned (section 4): priceData PR #9 (`LiveSync.wait_pass`, merged first), then `stream.py`, `/api/stream`,
`assets/workstation/stream.js`. What changed: CHANGELOG 0.16.0. Tests `tests/test_round6_stream.py` (16): stream =
polling = feed at every step with a planted dropped bar caught (Python and page), reconnect / new server, stalled
window, wake-up, HTTP, fallback and back, pushed alerts, priceData's real LiveSync.

| measured on this PC, 2026-12-09 (`tests/test_round6_stream.py`, real EURUSD bars, headless Edge) | polling (v0.15.0) | push stream (v0.16.0) |
|---|---|---|
| requests per minute, one live window, nothing changing | 138-144 | 6 (the Setups inbox list, not part of the stream) |
| a live pass to the chart: the forming bar drawn (median / max of 10) | 803-878 / 1,017-1,029 ms | 16-21 / 26-27 ms |
| a fired alert on the page (median of 5, timed inside the page) | 0-1 s (a poll every second) | 8 ms |
| the hub woken after a pass: `wait_pass` / an older priceData (200 ms look) | - | 2.1 / 105-109 ms |
| priceData's REAL LiveSync (its fake terminal): a pass to the stream, the pass itself included | - | 23 ms |
| one hub pass (status, 1 chart, events, quotes) | - | 3.5-5 ms |

### Phase 3, page tabs: v0.17.0 (2026-12-09)

Done as planned (section 5): `pages.py`, `/api/pages`, `/pages/<id>.html`, `assets/workstation/pages.js`. What changed:
CHANGELOG 0.17.0. Differences from the plan: "Open page…" is the **Pages** menu (*Open file…*, *Saved pages and
exports…*: the Exports list is in that dialog); the server also sends the sandbox as a Content-Security-Policy; while a
page is in front the desk's keys are off and a top-bar control brings Charts back first (neither was in the plan: both
would act on charts the owner cannot see). Tests `tests/test_round6_pages.py` (8): the desk's files untouched by
open / switch / close (with a key control), a planted page refused on two writes, a read and the storage with a
same-origin control, live catch-up on return, reload, `?page=`, 5 digits, a 31 MB page.

| measured on this PC, 2026-12-09 (`tests/test_round6_pages.py`, headless Edge) | |
|---|---|
| a 34.4 MB spec (real EURUSD M1 + M5 + M15) kept and rendered into a 31.0 MB page | 2.8 s |
| that page opened in its tab (the frame's load event) | 1.6 s |
| back on Charts: live bars handed in meanwhile on the chart (checked every 0.25 s) | 0.26-0.27 s |

Phase 2 note. Found while measuring: a pushed alert first looked ~250 ms slow. Timed inside the page it is 4-11 ms; the rest was the
test's own polling over the DevTools connection plus the page drawing the alert's card. The sockets got TCP_NODELAY
anyway (two stream messages inside Windows' delayed-ACK window would wait up to 200 ms).

