# ChartLab — next session / handover

Start here, then `README.md`. Older handovers: `docs/history/NEXT-SESSION_history.md` (workstation rounds 1-2, v0.4.x,
September); the finished September to-do list: `docs/history/todo_2026-09.md`.

## START HERE: the H4 broker-day switch (2026-12-13) - v0.21.0, branch `h4-broker-clocks`

Owner 2026-12-13 (priceData session): "yes build the bar clock switch ... clocks i dont mind using only myt, just the h4
needs to have switch to display the other variants". So: the display clock stays MYT; ONLY H4 gets variants; charts.
Why H4 differs between platforms and who uses which day: priceData `docs/SOURCES.md` (priceData PR #13).

Plan:
- [x] `timeframes.py`: H4 variants `H4@UTC` (Dukascopy, Binance, Exness; = the MYT 00:00 grid), `H4@EU` (XM),
  `H4@CME`; `canonical` / `split` / `labels` / `end` / `ends` learn them; the clock math is priceData's
  `price_data/clocks.py` (`pricedata.clocks_module()`), never a second copy. Everything that folds a built timeframe
  (the M1 build, the live tail, the forming bar, alert bins, bar end) then works through the existing paths.
- [x] `feeds.GROUPS`: a group "H4 on another broker's day" in the timeframe menu.
- [x] Page: core.js `tfCanonical` / `tfSplit` / `tfLabel` / `barEnd` learn the suffix; the top bar shows an H4 day
  selector (FTMO NY 17:00 · UTC / MYT 00:00 · XM EU · CME) while the chart is on H4; H4 stays highlighted.
- [x] Found on the way: FTMO's server clock repeats 08:00-08:59 on the US autumn Sunday, so BTCUSD's H4@EU / H4@CME
  bar of 06:00Z read back as 05:00Z (5 bars, 2022-26). priceData `clocks.utc_starts` / `utc_ends` (priceData PR, branch
  `clocks-utc-bins`) give the true UTC open; `pricedata.label_utc` reads such a label on its grid's pass; `bar_end`
  works on UTC.
- [x] Tests (`tests/test_h4_clocks.py`, 13 pass) + node: a variant's bars open on its grid on the UTC axis; `H4@UTC` equals
  priceData `load(..., clock="utc")` bar for bar; the live splice equals the uncut fold; the forming bar holds its whole
  bin; `bar_end` / `bin_open` on the clock; a planted wrong clock fails. Page: the selector switches and draws.
- [x] Full suite: 513 run, 512 pass; the 1 failure (`test_bin_heads_hold_the_part_before_the_window`, MN3) was
  date-dependent and failed on `main` too: fixed (a window 45 days into a quarter), file re-run 33 pass. CHANGELOG,
  version 0.21.0, PR, merge.

## START HERE: round 8 (2026-12-10 evening) - COMPLETE (v0.20.0, PR #26; priceData PR #11). Plan: `docs/ROUND8_PLAN.md`

Owner: the timeframe a drawing was drawn on; line opacity and line on / off (fill only / line only); "Add to priceData"
asks to add by hand (can it fetch from FTMO?); "yes fix 1 and 2" (the start-up freeze, the sticky live `warn`).
- [x] P1 priceData live layer: priceData PR #11 merged (`9bbff9a`), its checkout updated, worktree removed. Attach only
  to a terminal 20 s old (MetaTrader5's `initialize` held the GIL 2.4-5.7 s on a starting terminal); HTF checks only
  on covered bins, rechecked after a revision; integrity recomputed. priceData tests 166 pass (+9).
  - [x] SEEN on the owner's launch (2026-12-10 17:49, v0.20.0, the shortcut started the terminal; read at 17:51,
    read-only):
    * the terminal and ChartLab both started 17:49:24; the live layer attached at 17:49:45 (21 s later);
    * `/api/info` `timing.stalls` count 0, `slow` 0, no request over 0.5 s (the first `/api/live` 214 ms,
      `/api/bars` 131 ms); `slow.jsonl` has no line since 16:27;
    * `integrity: ok`. The reopened terminal re-served 10:39 server, the minute it closed in at 16:39, for 5 symbols
      (`revised`, `repair: true`), and no `htf_mismatch` this time;
    * push stream: 1 stream, hooked, 0 killed.
- [x] P2 ChartLab v0.20.0 on branch `round8-drawings`: `tf` / `at` on every drawing; line on / off + opacity;
  `tests/test_round8.py` (5); looked at (scratchpad `shots/r8_*.png`).
  - [x] full suite 500: 1 failure, the round 7 test that checked the old dialog title (now "Rectangle · drawn on H1 ·
    settings"), updated; both page files rerun (17 OK). PR #26 merged (`a8ea802`), tag v0.20.0 pushed.
- [ ] P3 the other 109 FTMO symbols (asked: "Add to priceData" says to add by hand; can it fetch from FTMO?). Answered
  2026-12-10: YES, possible, but in priceData, not ChartLab. **Owner, 2026-12-10 17:5x: "lets leave the symbols for
  now"** - parked; do not build or raise it again unless the owner does. The job refuses them
  because its audit has no rules for those markets:
  - which they are: equities 60 (Equities I 47, II 13), crypto 29, non-US indices / oils 9 (Cash II CFD),
    agriculture 7, energies 2, UK100, DXY;
  - option A, a generic audit class (about a day of work):
    * trading hours from FTMO's own session table;
    * holidays found from the data;
    * every HTF checked against M1, plus the fabricated-candle detector;
    * costs PREPARED, adopted by a person as today;
    * then one supervised real run per symbol (~20 min each, terminal closed, the owner present);
  - option B, a display-only tier: charts only, no costs, never a tested number.
  - The 24 the job CAN add today (fx / metal / US index classes) need nothing new.

## START HERE: round 7 (2026-12-10): owner's bugs and enhancements - COMPLETE (v0.18.0, v0.19.0)

**First live run after round 7 (owner, 2026-12-10 15:34 -> ~16:05, the launcher started the FTMO terminal):** "look
okay only". `workspace/logs/slow.jsonl` holds three lines, all in the first 11 s:
- a 5.7 s stall at 15:34:35-41, while the terminal was starting (the live layer attached at 15:34:42; its thread had
  just entered `attach`, so the snapshot does not name the holder);
- `/api/notes` XAUUSD W1 1.9 s and `/api/live` XAUUSD M1 4.1 s, both inside or right after that stall.
After that nothing over 1 s and no stall to the end. The stream's counters were not read (the server was closed).

**Push stream PROVEN on a real run (2026-12-10, v0.19.1, the owner's second session from 16:27, read at ~16:35):**
`/api/info` `stream`: 1 stream (the owner's window), 481 passes, wakeups `pass` 443 / `poll` 40 / `poke` 3, `hooked`
true, 0 killed, no error; `/api/live` asked only twice in ~8 min (the page does not poll). A read-only 6 s sample of
`/api/stream?charts=XAUUSD:M1:<last-180 s>` got `hello`, the 2 closed bars it lacked, then a `bars` message every
second with the forming bar moving (3771.80 -> 3773.07). `slow` 0; one 2.4 s stall at 16:27:19, again while the
launcher's freshly started terminal was being attached (same snapshot as 15:34: `pricedata-live` entering
`terminal_processes` from `attach`). Two start-up stalls, both in the seconds the terminal starts; none in use.
- The live layer said `integrity: warn`: its HTF check at 16:27:21 (GER40 M5, bins 10:05-10:20 server) ran a second
  after the re-attach, before repair filled the 22 minutes the terminal was closed (16:05-16:27 local). At 16:28 the
  10:05 minute was revised (USDCAD, GER40, `repair: true`); GER40 / USDCAD / XAUUSD live M1 09:55-10:35 have every
  minute. priceData keeps `warn` for the rest of the run (set back to ok only at start).
- `status` messages go every pass (its `server_now` changes each second), not only on a change: harmless (~300 bytes).
- Optional, not built: a session summary in `workspace/logs` (the stream is proven, so less needed); a start-up stall
  fix (attach only after the terminal has run a few seconds: priceData's live layer, or the launcher); priceData
  re-checking HTF after repair and clearing `warn`.
The owner's chart is on the % scale (cell `scale` 2, kept from before round 7); its base line was the "white line"
(fixed in v0.19.1).

**Owner (2026-12-10 ~14:15), "plan and proceed"**:
- the right pane cannot be resized;
- timeframe switches are slow;
- "Add to priceData" shows no progress;
- there is no style popup on a selected rectangle;
- Candles and Line become icons, with the other types in a dropdown;
- Lin / Log / % and MYT / UTC move into Settings (Lin and MYT stay the default);
- add a measure tool.

Full words, findings, design: **`docs/ROUND7_PLAN.md`**. Defaults Q1-Q4 used (no wait).
- Found:
  - switches not reproduced (10-417 ms in every setup, table in §2);
  - your session overlapped the 13:49 scheduled refresh;
  - the notes check costs 0.6-1.4 s per new timeframe;
  - the MT5 calls of the in-process live layer may stall the server (instruments added).
  - Add: priceData refuses most FTMO symbols; the card hid it.
- [x] Phase 1 v0.18.0 `round7-phase1`: F1-F3 top bar / settings, B1 resize, B2 switch (notes off path, lock, instruments).
  - tests `tests/test_round7.py` (11; planted stall caught, quiet control clean; notes asked only for the shown TF,
    the delay-0 control asks for every TF); two older page tests moved to the ▾ menu / chart-menu scale; full suite
    483 pass (754 s).
  - bench `python tests/bench_round7.py tf [--live --burst 3 --layout 4 --sym XAUUSD]`: live stub, 12 switches
    14-197 ms, median 60 ms; the notes arrive ~1 s after, off the switch's path; 0 stalls.
  - Released: PR #21 merged, tag v0.18.0 pushed (2026-12-10).
- [x] Phase 2 v0.19.0 `round7-phase2`: F4 drawing style bar, F5 measure tool, B3 add progress.
  - [x] code: `assets/workstation/drawstyle.js`, `measure.js`; `adding.py` (`check`, `cannot_add`, `progress`,
        `start`); server routes `/api/pricedata/check`, `/progress`, `/start`; `watch.js` card + `#stAdd` badge.
  - [x] tests `tests/test_round7_phase2.py` (11: add reading 5, page 6); `test_round5_add.py` updated (the refusal
        now shows before the click). Looked at: the measure, the add card (refused / downloading), the style bar
        and its dialog.
  - Found while testing: lightweight-charts drops a click within its double-click time, so the measure reads the
    chart's own pointer events; `dm.add` returns the id; the setup drawings now use `DR.factoryStyleFor` (the
    remembered style must not reach them).
  - The first full run (493, 1 failure): the style bar of a just-placed drawing took the next tool's click. Fixed (the bar is
    off while a tool is armed), with a test that fails without the fix.
  - [x] full suite 494 pass (671 s); commit, PR, merge, tag v0.19.0, push.
  - Released: PR #22 merged, tag v0.19.0 pushed (2026-12-10). In FTMO's catalogue, priceData's job can add 24 of
    the 133 symbols priceData does not hold; the other 109 show ⊘ with priceData's reason.
- [x] Round 6's first REAL live run on the push stream: proven 2026-12-10 ~16:35 (above).
- [x] v0.19.1: no base line on the % scale (the owner's "white line").
- Bench: `tests/bench_round7.py tf` (was the scratch `bench_tf*.py`).
- A priceData refresh was running at planning (lock pid 22648, step 4/4). Do not edit priceData modules while it runs.

## Round 6 (2026-12-09, evening): alert pictures, push stream, page tabs - COMPLETE (v0.15.0-v0.17.0)

Open: watch the first REAL live run on the push stream (the owner runs the FTMO terminal later). The priceData
hand-over was seen after the PR #6 fix (below). v0.17.1: the saved-pages list shows names. Q9 is closed: a future plan,
see "Future plan" below (owner 2026-12-09: do not ask).

**Owner (2026-12-09 ~18:30), in short** (the full words are in `docs/ROUND6_PLAN.md` §1):
- the desktop shortcut runs live, so the owner will use it;
- update the docs;
- send a chart picture with alerts when a browser is found (auto-detect; else text only);
- why a push stream? Build it if it is more efficient ("always would prefer the live version");
- what is the "push channel"?
- reading drawn zones from Python: for what? Could Python give a decision?
- static charts in the workstation as closable tabs that do not disturb the usual analysis or drawings;
- update priceData's docs and git properly.

- [x] Answered:
  - the shortcut runs `serve --live` (`scripts\ChartLab.ps1` line 122);
  - "push channel" = the push stream;
  - the zones helper's purposes, and a "decision" needs a rule tested like any other (ROUND6_PLAN §2).
- [x] Measured for the plan: a chart picture through headless Edge = 1.34-1.43 s on this PC (Edge found); polling =
      ~5.7 requests a second per 4-chart live window (ROUND6_PLAN §3, §4).
- [x] **The plan: `docs/ROUND6_PLAN.md`**:
  - F1 alert pictures v0.15.0;
  - F2 push stream v0.16.0, with a small priceData hook;
  - F3 static pages in closable tabs v0.17.0;
  - nine questions with defaults (§7).
- [x] Docs: the two Phase 5 boxes ticked (done this afternoon); the test count in Resume (423); README's symbol count
      (34); priceData's NEXT-SESSION (the hand-over watch: the owner starts ChartLab from the shortcut).
- [x] **Asked (answered on the next line):** priceData's untracked `PROJECT_SUMMARY.md` and `SKILL.md` (2026-10-27, out of date) were left as
      they are: priceData's `AGENTS.md` says never edit them. Should they be updated and tracked, as ChartLab's summary
      was?
- [x] **Owner 2026-12-09: "yes go with defaults, update and track the pricedata files"**: every default Q1-Q9.
      priceData PROJECT_SUMMARY.md + SKILL.md rewritten and tracked (priceData PR #8, merged).
- [x] **Phase 1, alert pictures (v0.15.0), branch `round6-phase1`: DONE.** Steps (ROUND6_PLAN §3):
  - [x] `browser.py` (the headless driver moved out of `tests/cdp.py`, which re-exports it) + detection;
  - [x] `pictures.py`: the recipe stored in each fired event (`pic`), the bars cut at the fire, the spec, the
        renderer (one browser session per pass, 20 s limit, `workspace/alerts/pictures/<seq>.png`, 30 days);
  - [x] the static viewer: `?shot=1` picture mode; indicator `scale` (own scale for RSI-type lines);
  - [x] alerts.py: `chart_tf` on new alerts, Telegram sendPhoto / album, e-mail attachment, config `pictures`;
  - [x] server `/api/alerts/test` with a picture; the Channels panel (status, switches, test picture);
  - [x] tests `tests/test_round6_pictures.py` (25 pass, 26 s; planted leak caught 238 / 243); docs (README,
        CHANGELOG 0.15.0, CHART_SPEC), `__version__` 0.15.0; bench `tests/bench_round6.py pictures` written.
  - [x] full suite 448 pass (8 min 36 s; the one failure of the first run was a test fault, fixed: CHANGELOG);
        bench run, timings in ROUND6_PLAN §8 (first picture 1.3 s, next 0.37 s; message + picture 1.6 s);
        pictures looked at (level M15, RSI H1); the Channels panel checked by its page test.
  - [x] commit, PR, merge, tag v0.15.0, push.
  - Released: PR #17 merged, tag v0.15.0 pushed (2026-12-09).
- [x] **Phase 2, push stream (v0.16.0), branch `round6-phase2`: DONE.** Steps (ROUND6_PLAN §4):
  - [x] priceData `LiveSync.wait_pass(after, timeout)` + `passes`: priceData PR #9 MERGED (157 pass; planted early
        wake-up caught).
  - [x] `stream.py` LiveHub (one thread woken by wait_pass or every 200 ms; per-stream bounded queue; bars = the
        /api/live answer + `after`; events, quotes, distance, status, ping 15 s); AlertStore listeners (alerts at once);
  - [x] server `GET /api/stream` (SSE, Connection: close; 409 without live; hub stopped in server_close); request
        counter (`srv.requests`); TCP_NODELAY;
  - [x] page `assets/workstation/stream.js` + app.js (`lastDone`, `liveTake`, `liveDirty`: a message over a gap is
        never applied, the chart asks /api/live itself), alerts.js / watch.js take pushed events / distance /
        quotes, polls skipped while the stream is healthy; fallback after 20 s silence or 3 errors, retry 30 s;
  - [x] tests `tests/test_round6_stream.py` (16, all pass): before / after = 138 -> 6 requests a minute idle; a pass
        to the chart 803 -> 16 ms median; an alert on the page 8 ms; planted dropped bar caught (Python + page).
  - [x] full suite 464 pass (10 min 35 s); docs (README, CHANGELOG 0.16.0, ROUND6_PLAN §8, CLAUDE.md, AGENTS.md);
        `__version__` 0.16.0; PR, merge, tag v0.16.0, push.
  - Drafts written before the build: scratchpad `stream_draft.py`, `stream_draft.js`, `test_stream_draft.py`.
  - [x] **Watch the first REAL live run on the stream** - DONE 2026-12-10 (round 7 section, top). (It was proven on
        priceData's fake terminal and real LiveSync only): in the owner's window `WS.debug().live.stream` should show
        `ok: true`, `lagMedianMs` in tens of ms, no `fallbacks`; `/api/info` -> `stream.wakeups.pass` growing.
- [x] Phase 3 page tabs (v0.17.0) - DONE 2026-12-09: `pages.py`, `/api/pages`, `/pages/<id>.html`,
  `assets/workstation/pages.js`; `tests/test_round6_pages.py` (8): desk files untouched, planted page refused (+ same-origin
  control), live catch-up on return, reload, 5 digits, a 31 MB page opens in 1.6 s. CHANGELOG 0.17.0. Round 6 complete.
- [x] **The next real hand-over: SEEN 2026-12-09 23:11** (owner: "pricedata refresh handover complete it if can"). A
      manual priceData refresh (terminal closed; 34 symbols to 16:17-16:37 server, CLEAN after 1 dump), then
      `live_sync.py --seconds 20` (terminal closed; the hand-over runs at open): 33 symbols, 33,516 minutes, OHLC
      differences 0, one-side minutes 0 (the PR #6 window fix holds). 7 symbols `ok: false` from 8 one-tick volume
      differences, all on the 2026-12-07 terminal attach / re-attach minutes (now replaced by clean). Recorded in
      priceData's NEXT-SESSION (PR #10, merged).

## After round 5 (2026-12-09, afternoon): v0.14.1 + priceData PR #6, DONE

**Owner (2026-12-09 16:2x):** "isnt there any way you can get the cost by your self? yes fix the terminal freezing
please. can you test the live use and update me? i think the refresh is done, check and see. resolve the known
intermittent test failure please. do the housekeeping accordingly please."

- [x] 1. Refresh 16:00 (engulfingCore `forward/daily_refresh.py`): UPDATE COMPLETE 16:30 MYT, HTF-vs-M1 CLEAN, 34
      symbols to 2026-12-09 ~10:00-10:29 server, no unexplained findings; forward scripts done 17:20. It was slow, not
      hung (the dump step alone 16:00 -> 16:30, one terminal session per symbol).
- [x] 2. Terminal hang on exit FIXED in priceData (PR #6, merged): `scripts/mt5/terminal_exit.ps1` in all six
      launchers; ended only 60 s after its OWN journal `stopped with`, only a `/config:` process of its .ini.
- [x] 3. US100 costs ADOPTED (priceData PR #6): spread 1.65 (draft 1.45 = the probe week's US-session floor; 50
      recorded weeks say ~1.65), per-hour schedule, commission 0, swap Fri x3, margin rate 2.0, slippage 0.5 assumed.
      ChartLab no longer says "no FTMO cost model yet" for US100. Evidence priceData `docs/COSTS.md`.
- [x] 4. Live use tested (port 8799, scratch workspace; the FTMO terminal opened through `terminal.open_terminal`,
      left open for the owner): attach probe 18,720 / 18,720 minutes equal (13 symbols); the page follows the forming
      bar (3,000 -> 3,003 bars in 75 s, 15 updates, LIVE legend, countdown, every watchlist row live with spreads, no
      page errors); a touch alert armed at 3782.28 (bid 3781.98) fired intrabar 7 s later, after arming. The FIRST
      hand-over at open: every common minute OHLC-equal, 3 one-tick volume differences on the 12-07 re-attach minute,
      but ok: false everywhere from a priceData window defect (minutes after live stopped counted) -> fixed in
      `live.py` (PR #6); after the restart integrity ok. Next real hand-over still to be watched (expect ok: true).
- [x] 5. The intermittent test failure: TWO real page faults, both fixed in v0.14.1 (CHANGELOG):
  - the page sometimes never started: listen backlog 5 refused connections on Windows -> 128 (2 / 30 -> 0 / 60);
  - "Value is null": lightweight-charts 5.3.0 kept an indicator line's cached CONFLATED rows at old indices when the
    time scale shifted; the hover hit test inside setData threw and aborted the load. Fix: `Cell.dropInds()` before
    the price series' bars change. Stress 200 switches: 677-781 throws -> 0 in 600. Conflation kept (off = 7x slower
    zoomed-out paint, 39 -> 281 ms). Tests in `tests/test_round5_fixes.py` fail on v0.14.0 (planted controls).
- [x] 6. Housekeeping: merged branches round5-phase6 / -phase7 deleted (local + origin); the round-5 umbrella item
      ticked. Owner, later that day: "archive temp.txt and project summary update it accordingly and track it":
      `temp.txt` (notes of another project, "Aether Desk") -> `archive/temp_2026-12-02_aether-desk-notes.txt`, kept on
      this PC only (`archive/` is git-ignored: the repo is PUBLIC); `PROJECT_SUMMARY.md` rewritten for v0.14.1 and
      tracked. priceData's merged branch `first-addition-us100` deleted (local + origin).
- [x] 7. Release: ChartLab branch `fixes-0.14.1` -> PR, tag v0.14.1; priceData PR #6 merged.

## START HERE: round 5 = closer to TradingView (2026-12-07): APPROVED; Phases 1-7 DONE (v0.8.1 to v0.14.0)

**Owner (2026-12-07):**
- Review every code file for best practice and efficiency.
- Plan to bring the UI and ease of use closer to TradingView, suggesting missing features.
- A watchlist with add / remove from FTMO's own symbol list. A symbol priceData lacks is downloaded through priceData.
  Live data only for the watchlist.
- 3M / 6M / 1Y / 2Y / 3Y and custom timeframes (typed or searched); favourite timeframes on the top bar.
- Bugs:
  - a layout change loses the chart's settings and indicators ("it shows once clicked");
  - the magnet does not snap while drawing;
  - the crosshair disappears over a rectangle.
- Drawings / price in front or behind (default: price in front).
- Better alerts; a Focus button; a guideline for where systems put setup files; remove the TV logo.
- "plan nicely please".

**The plan:** `docs/ROUND5_PLAN.md`:
- §2 the four bug causes, from the code; each one is to be confirmed by a failing test first;
- §3 the code review;
- §4 the feature designs;
- §5 seven phases;
- §6 how it is tested;
- §7 ten questions, with defaults.

Approved 2026-12-07 with every default Q1-Q10. Phase 1 = v0.8.1, branch `round5-phase1` (PR): B1-B4 and the layer
order. Its tests are in `tests/test_round5_fixes.py`; all 6 failed on v0.8.0 first. The full suite: 283 pass in 4.3 min.
Screenshots were checked: the crosshair inside a filled rectangle, the snap ring with a tool armed, no logo.

**Next:**
- [x] Approved 2026-12-07: "proceed with plan accordingly go" = the plan as a whole, every default Q1-Q10.
- [x] Phase 1 (v0.8.1): B1-B4 and the layer order. What changed: CHANGELOG 0.8.1.
  - Hooks into the drawing plugin 0.11.2: `dm.magnetOf` is replaced per chart, and `dm.primitive.view.zOrder` is
    set (`setDrawLayer`). A plugin update that renames them makes `test_round5_fixes` fail.
- [x] (Phases 2-7 all done, v0.9.0 to v0.14.0) **Owner, 2026-12-07 (after Phase 1): "proceed to complete everything just make sure do tests and check code
  efficiency and time taken to execute the program and its speed and data integrity and everything is proper".**
  So: Phases 2-7, one stacked branch each (`round5-phase2` from `round5-phase1`, ...), each with tests, timings before /
  after (in the CHANGELOG and `docs/ROUND5_PLAN.md` §10), and the data-integrity checks, then a PR.
- [x] Phase 2, speed (v0.9.0), branch `round5-phase2`. Measured before and after: `docs/ROUND5_PLAN.md` §10.
  Tests: `tests/test_round5_speed.py` (data integrity, with planted controls). Benchmark: `python tests/bench_round5.py`.
  - Not built: the push stream. Keep-alive polling costs about 0.4 ms, and the live layer syncs once a second.
  - The disk cache is `workspace/cache/frames/`; it is safe to delete.
- [x] Phase 3, desk (v0.10.0), branch `round5-phase3` (from `round5-phase2`), PR #9 (merged 2026-12-07). Timings: `docs/ROUND5_PLAN.md` §10.
  Tests: `tests/test_timeframes.py`, `tests/test_round5_desk.py`; bench: `python tests/bench_round5.py timeframes`.
  - [x] `timeframes.py`: any timeframe (M<n> H<n> D<n> W<n> MN<n> Y<n>) on fixed anchors; checked equal to the old
    M2..H12 builder (12 TFs, 0 differences) and D/W/MN/Y from their source vs from M1 on 4 symbols (0 differences).
  - [x] `pricedata.bin_end` / `live_extension` / `_m1_build` and `feeds` (`_check`, `weekends`, `_bin_open`, stamps)
    take any timeframe; the menu adds MN3 MN6 Y1 Y2 Y3.
  - [x] core.js: tfParse / tfCanonical / tfLabel / barEnd / fmtCountdown / rangeFor / symbolSearch.
  - [x] page (`assets/workstation/desk.js`): the timeframe box, favourite timeframes, symbol search, date range,
    countdown on the price axis, data window, Focus (Shift+F, remembered per window).
  - [x] replay heads (`/api/bins` `heads`): a replayed MN3 / Y1 bar is the whole bar.
  - Limit: without `--live` MN3 / Y1 show complete bars only (no forming bar in priceData).
- [x] Phase 4 (v0.11.0), watchlist + live set, branch `round5-phase4` (from `round5-phase3`), PR #10 (merged 2026-12-07; PRs #7-#10 and priceData #3 all merged). Timings: ROUND5_PLAN §10.
  - [x] priceData P-1 catalogue (`data/live/catalog.json`, `read_catalog`) and P-5 `LiveSync.set_symbols`: priceData
    branch `live-catalog-symbols`, PR #3 (67 tests pass; planted control: no repair = the 11-minute hole stays).
    ChartLab works with an older priceData too (the live layer then syncs every symbol, as before).
  - [x] `watchlists.py` (store with revision / 409, catalogue view, `LiveSetKeeper`, `initial_set`), `/api/catalog`,
    `/api/watchlists`, `serve --live` starts with the computed set; quotes with `bid` / `ask` / `sp`.
  - [x] page `assets/workstation/watch.js`; categories in the top symbol search.
  - [x] tests `tests/test_round5_watch.py` (18, incl. end to end through priceData's real LiveSync + control);
    `tests/cdp.py` accepts page dialogs; bench `python tests/bench_round5.py watch`. Suite: 343.
  - ✅ RESOLVED in v0.14.1 (2026-12-09; two page faults, see START HERE). Was: KNOWN FLAKE, pre-existing (Phase 3 code fails it 2 of 6 runs too): `test_round5_desk.py::test_typed_timeframe_on_a_chart`
    sometimes records `Error: Value is null` thrown inside lightweight-charts 5.3.0's line pane view
    (`Ct.Line` -> `a()`, a stale bar index while painting after a timeframe switch with the mouse crosshair on the
    chart). One frame lost; the next paints. Repro: run `tests/test_round5_desk.py` ~6 times. Not fixed yet. Also seen
    once in one full run, not again: `test_round5_fixes.py::test_b1_...` waited 90 s for the page's first bars.
- [x] **Phase 5 (v0.12.0), add a symbol through priceData (2026-12-08).** Owner 2026-12-08: "start phase 5 and then
  settle all the commits and github related". ChartLab `round5-phase5` (from main) = PR #11; priceData
  `add-symbol-registry` (from master) = PR #4, merged first. Results and timings: ROUND5_PLAN §10 "Phase 5";
  CHANGELOG 0.12.0; priceData `docs/ADD_SYMBOL.md`.
  - [x] priceData P-2 registry `price_data/symbols.json` + `registry.py` (every hand-kept list derived from it, the
    dump launcher too: `-ListOnly`); `jobs.py` one maintenance lock (`update_data.py` waits up to 90 min for an
    addition; the live layer PAUSES during a job instead of flipping `terminal_open` on the job's own sessions);
    `additions.py` + `scripts/add_symbol.py` (staging root, gates, promote, second session, roll-back, costs PREPARED,
    never adopted); `CostsPendingError` until a person adopts them. Suite 138 pass in 4 min 54 s.
  - [x] ChartLab: `adding.py` (one busy text for banner / popup / `/api/terminal/open` 409 / launcher `run.py busy`),
    `/api/pricedata/additions|add|cancel`, the card's button with ⬇ progress, cancel, refusals, the chart once built,
    "no FTMO cost model yet", `pricedata.SYMBOLS` = the registry. Fixed on the way: `pricedata.package()` handed a
    server thread the half-loaded package (control: old look-up failed 8 of 8 rounds) and let a test's scratch copy
    take the real package's name (now only `DEFAULT_ROOT`); the feed-down message asked to open the terminal during
    a job; `make_root`'s default cut depended on the weekday of priceData's data end (now a Friday close).
  - [x] A scheduled priceData refresh ran 15:00-~15:30 (engulfingCore `forward/daily_refresh.py`): nothing it imports
    was edited before it ended; its record is priceData commit `64cfc39` in PR #4.
  - [x] **The first REAL addition: US100, 2026-12-09 03:03 -> 03:44 MYT (the owner chose it and closed the
    terminal): BUILT**, clean from 2022-01-01, every gate passed. Timings and the terminal hang: ROUND5_PLAN §10 "The
    first real addition"; priceData `docs/ADD_SYMBOL.md` "The first real run".
  - [x] (2026-12-09 afternoon, priceData PR #6) US100's costs ADOPTED: spread 1.65, not the draft's 1.45; priceData
    `docs/COSTS.md`. ChartLab no longer says "no FTMO cost model yet" for US100.
  - [x] (2026-12-09 afternoon, priceData PR #6, on the owner's "yes fix the terminal freezing") the terminal hang on
    exit is FIXED: `scripts/mt5/terminal_exit.ps1` in all six launchers.
- [x] **Phase 6 (v0.13.0), alerts (2026-12-08), branch `round5-phase6` (from main), PR #12, tag v0.13.0.** Owner 2026-12-08:
  "continue next phase"; also: the 06:30 question = the owner closes the terminal before it now and then (the refresh
  stays); the first real addition waits for the owner to name the symbol and close the terminal ("as suggested"); tags
  "if it helps for clean code sure": v0.4.1-v0.12.0 tagged on their merge commits and pushed (annotated, "ChartLab
  X.Y.Z (date)"); from now on each phase's merge commit gets its tag. Build list (ROUND5_PLAN §4.4, Q8 default):
  - Progress 2026-12-08 (server side written, old suites green: test_alerts + test_live_feed + test_live_resume = 43):
    `indicators.py` (core.js port, 22/22 lines bit-for-bit vs node on EURUSD H1 / XAUUSD M15 / GBPJPY M1);
    `alerts.py` rewritten (families m1 / bar / time; per-symbol state `per` for watchlist alerts; outbox, digest,
    quiet hours, heartbeat, gap / stop messages, Log, clone, bulk, resend, distance, meta); `feeds.py`
    `bin_open` / `bar_end` + `complete_frames`; `server.py` routes clone / bulk / log / resend / distance / meta, the
    live set includes watchlist-alert symbols, `engine.link_base`. W1 / MN bar-close alerts now allowed (test_alerts'
    bad-request case changed to tf X9).
  - Progress 2026-12-08 (2): `tests/test_round5_alerts.py` written, 35 tests green (with the 3 old suites: 78 pass,
    ~90 s). Engine = brute force on real bars (data pinned at 2026-12-01; the reference computes the FTMO day with
    zoneinfo, not sources.py); cut tests at fire bars + server midnights find 0 mismatches and catch each planted
    leak (indicator 1 bar ahead, today's D1 high, a move window 5 min ahead). Fixed on the way: the engine now
    times detection / LATE / the outbox by the pass's `now` (`_clock()`), and a pass writes its events in one
    append with the settings read once (`_cfg()`, `_dispatch_all`): 4,434 fires 3.0 s -> 0.15 s; the move cut test
    342 s -> 4 s.
  - Progress 2026-12-08 (3), DONE: the page module `assets/workstation/alerts.js` (app.js keeps thin hooks; the old
    DOM ids kept, so `test_workstation_page` test_13 passes unchanged) + 4 page tests in headless Edge (every kind
    from the dialog, edit re-arms, search / sort by distance, bulk, drag re-arms, right-click, +, Alt+A, card ->
    Show on chart, Log + Re-send to a local fake, the `?symbol&tf&t` link). Screenshots looked at; fixed a doubled
    label, a stretched checkbox, the quiet-hours switch reading "no". Also: `feeds._Frame.load` opens the cache
    file itself (np.load left a damaged file's handle open; the suite's ResourceWarning). Bench: CHANGELOG 0.13.0.
    Full suite: 400 pass in 7 min 20 s.
  - [x] A1 one validator for create and edit (`alerts.normalize`); an edit of the condition / geometry / timeframe /
    trigger / scope re-arms; clone; bulk pause / resume / delete / delete triggered.
  - [x] A2 the list: search, filter (status, symbol), sort (newest, name, last fired, distance), live distance in pips.
  - [x] A3 Log: every fired alert from `events.jsonl` (rotated), each channel's result, filter, re-send.
  - [x] A4 on the chart: drag an alert line (re-arms), right-click near it (edit / pause / delete), "+" on the price
    axis at the crosshair (alert / horizontal line), Alt+A at the crosshair price.
  - [x] A5 placeholders `{{symbol}} {{tf}} {{price}} {{level}} {{time}} {{name}}` (+ cond, bar, link) in the message and
    the webhook body; presets (message + channels); webhook format "message" (the body is the message, JSON if it parses).
  - [x] A6 sounds, "repeat until dismissed", a toast with "Show on chart".
  - [x] B1 indicator alerts (price x line, line x value, line x line) at the close of a chosen TF bar; `indicators.py`
    = core.js maths, parity test through node on real bars.
  - [x] B2 move: up / down / either by X pips or X % within N minutes, intrabar.
  - [x] B3 time: once, or daily at HH:MM in a zone, chosen weekdays.
  - [x] B4 period levels (previous D1 / W1 / MN high, low, close; the period's open): one symbol or a whole watchlist.
  - [x] B5 schedule per alert (hours + weekdays); quiet hours per channel (the app still logs).
  - [x] B6 rectangle: only within its own time span; inside / outside. B7 fib level, position entry / stop / target.
  - [x] B8 multi-condition: up to 3, all true on the same bar of one TF at its close.
  - [x] C1 outbox on disk (survives a restart), retries back off, a burst becomes one digest.
  - [x] C2 a link to the chart at the bar in each message; the page opens at `?symbol&tf&t`.
  - [x] C3 "ChartLab stopped" on a clean stop, "was not running from A to B" on start, optional daily heartbeat.
  - [x] §3.3: config cached by mtime, `events.jsonl` rotation, frames read outside the store lock.
  - [x] page module `assets/workstation/alerts.js` (moved out of app.js); tests `tests/test_round5_alerts.py`; bench
    `python tests/bench_round5.py alerts`; docs (README, CHANGELOG 0.13.0, ROUND5_PLAN §10, AGENTS, CLAUDE.md); PR,
    merge, tag v0.13.0.
  - Not built: a chart snapshot sent with the message (§4.4 C, "optionally"): the server would need a browser.
- [x] **Phase 7 (v0.14.0), setups guideline (2026-12-09), branch `round5-phase7` (from main), PR #13, tag v0.14.0.**
  Owner 2026-12-09: "yes start phase 7" (with the edit to the global notes). Results and timings: ROUND5_PLAN §10
  "Phase 7"; CHANGELOG 0.14.0; the guideline `docs/SETUPS_GUIDE.md`.
  - [x] `setups_io.py`: `publish` (the page's checks on the very text written, refusals by row and id, nothing
    written; numpy / pandas values; atomic), `check`, `Inbox` (listing cached by mtime + size, `stamp`, `resolve`
    refusing names that leave the inbox, the review file with a revision). The file day is the MALAYSIAN day of
    `generated_at`. CLI `python run.py publish-setups` (the flags name the run over a reused file's meta).
  - [x] server: `GET /api/setups` (inbox), `/api/setups/<system>/<name>`, `GET|PUT /api/setup-review?name=` (409).
  - [x] page module `assets/workstation/setups.js` (out of app.js): systems / studies / symbol chips, filters, ↑ ↓
    and [ ], live listing (3 s open / 15 s idle), in-place reload of a rewritten file (chart redrawn), marks + notes
    with a 409 merge, a failed save retried every 5 s, 200 rows at a time.
  - [x] tests `tests/test_round5_setups.py` (17); bench `python tests/bench_round5.py setups`; screenshots looked at
    (three layout faults at the panel's 260 px fixed).
  - [x] a review pass before the PR (ROUND5_PLAN §10 "Phase 7"): NaT, device names, a non-numeric review base, two
    writers, the damaged-file retry rule, and the FTMO conversion speed (`sources.to_utc_epoch` scalar path: 5,000
    FTMO rows 10.9 s -> 0.19 s to publish; proven equal to `ftmo_server_to_utc` in `tests/test_sources.py`).
  - [x] pointers: global notes (ChartLab section), `docs/AI_INTEGRATION.md`, engulfingCore `CLAUDE.md` (its commit
    `6b3ea656`, that file only; its other uncommitted work left alone).
- [ ] Keep this file and `docs/ROUND5_PLAN.md` current at every milestone.

**Measured 2026-12-07** (for §3):
- the first open of EURUSD M1 takes 2.1 s, cold;
- 100,000 bars are 4.76 MB of JSON and take 152 ms to encode; gzip gives 0.92 MB for 126 ms more;
- the priceData manifest is 523 KB and takes 4.3 ms per parse.

## State (2026-12-04): v0.8.0 = round 4: launcher, terminal closed, safe saves, favourites (2026-12-04), DONE

**Owner (2026-12-04):**
* "create a script ... a shortcut to desktop for warning me if ftmo not open and to open it before run the script
  which will run the chartlab and then after run successful open a tab in edge for the chart page";
* "if ftmo closes mid way while running the chartlab, ... pop up for me to open up and run accordingly without any
  interruption";
* "auto save of the drawings", "essential drawings", "favourite feature to only show which drawings i favourited",
  "haven't saved chart drawings or changes before closing the tab, can you check, plan and improve".

Answers: the plan as a whole; favourites = a favourite TOOLS bar; one real close / reopen of the FTMO terminal
allowed for the test.

**Done** (details: README, CHANGELOG 0.8.0, `docs/WORKSTATION_PLAN.md` §10, priceData `docs/LIVE.md`):
- [x] Desktop shortcut **ChartLab** (`C:\Users\james.handery\Desktop\ChartLab.lnk`) -> `scripts\ChartLab.ps1`:
  - checks the terminal; Yes / No / Cancel;
  - `serve --live` in a minimized "ChartLab live" window;
  - opens Edge once the page answers.
  Made by `scripts\make_shortcut.ps1`. Tested on port 8799 with a scratch workspace: the Cancel, No and
  already-running branches, and the real PowerShell 5.1 dialog (found on top of all windows, read, cancelled).
- [x] The terminal closing mid-run:
  - `terminal.py` popup (Yes opens the terminal through explorer.exe; it closes itself when the terminal is back);
  - the page banner with **Open FTMO terminal** (`POST /api/terminal/open`);
  - priceData re-attaches within seconds, then settle + repair + revise;
  - the page reloads on `rev`;
  - alerts check inserted AND revised bars behind their cursor (LATE).
- [x] Saves: a browser backup until confirmed, retry, flush on hide / close, the leave warning, restore, the
  ✓ Saved / Saving… / ⚠ Not saved badge.
- [x] Favourite tools bar (the 10 essentials to start, stars in the tool menus, `layout.json` favTools); Alt+T / H /
  J / V / F, Alt+Shift+R.
- [x] Tests:
  - `tests/test_live_resume.py` 14 and `tests/test_saves_favourites.py` 3, with planted controls;
  - suite 277 OK (about 7 min);
  - priceData `tests/test_live.py` 27, its suite 64.
- [x] Real close / reopen run (account 1515290012, port 8799, scratch workspace):
  - closed: `terminal_open` false at +5.4 s, popup up, banner shown;
  - reopened from the banner button: process at +0.8 s, popup gone, live again, badge "● LIVE";
  - 396 minutes over 33 symbols around the outage: 0 missing / extra / different.
  It FOUND three mishaps, all fixed with tests:
  1. `/api/live` hung > 5 s during the attach (priceData lock);
  2. revised bars were not re-checked by alerts (19 crosses' close minute came back short);
  3. a killed writer's lock with a reused pid would block the next start.

**For the owner:**
* Double-click **ChartLab** on the desktop. To stop ChartLab, close the "ChartLab live" window on the taskbar.
* If the FTMO terminal closes, answer the popup or use the page's button; nothing else is needed.

## State (2026-12-04): v0.7.0 = live mode (round 3), DONE

**Owner (2026-12-03 / 04):**
* "How do you suggest or plan adding live feed for the alert function."
* Decisions on the plan:
  1. SYNC, not "replace on refresh" ("wouldnt it cost memory and unnecessary room for error?");
  2. the reader "in pricedata only";
  3. the refresh "as it is currently";
  4. alerts "intrabar as it touches".
* Then: "make sure check code and test for integrity of data and no synthetic and mishaps, in past price data and
  such. do merge price data and chartlab accordingly to their github. create proper documentations and consolidate
  documents and make a clean project structure as well ... add the global notes as well."

**Done** (details: README "Live mode", CHANGELOG 0.7.0, `docs/WORKSTATION_PLAN.md` §9, priceData `docs/LIVE.md`):
- [x] priceData live layer (`price_data/live.py`, `scripts/live_sync.py`, `load(include_live=True)`), tests 18,
      suite 55. Real runs: probes 47,520 minutes equal, 5,906 bars written, 0 rejected.
- [x] ChartLab: `serve --live`; the feed's live splice, forming bar, `/api/live`, `/api/quotes`; alerts touch / close,
      once per bar, arming, feed health, 1 s engine; the page's live loop, LIVE badge, trigger choice, live watchlist.
- [x] `tests/test_live_feed.py` 13; suite 260 pass (about 4 min).
- [x] Real run on the FTMO terminal (account 1515290012), scratch workspace, app channel only:
  - the page followed the live layer;
  - three of four alerts set 1-3 points from the price fired intrabar on real touches, within about a second;
  - the run FOUND a mishap: an alert fired on its creation minute's earlier low. It was fixed by arming, with a
    planted control test.
- [x] Past data (priceData, 2026-12-04):
  - HTF-vs-M1 since 2022 CLEAN;
  - the clean parquet has no synthetic or aggregate bar;
  - both positive controls FAIL on their planted defect;
  - 2 raw pre-2022 coverage holes recorded in priceData `docs/KNOWN_GAPS.md`. The US30 one (2019-08-12 -> 26)
    shows as a gap on a `--pre-clean` US30 chart.
- [x] Docs consolidated: `AGENTS.md`; `NEXT-SESSION.md` = current state; old handovers, `todo.md` and the generated
      `agents.md` moved to `docs/history/`; the owner's `PROJECT_SUMMARY.md` and `temp.txt` untouched.

## Next

- [x] (2026-12-09, see START HERE) Live use: `python run.py serve --live --open` with the FTMO terminal open. Watch the badge. The Alerts tab says
      "checks every 1 s".
- [x] (2026-12-09: seen; a window defect fixed in priceData PR #6) After the next real refresh, check the hand-over in priceData: `python scripts/live_sync.py --status`, events
      `"kind": "handover"`, `ok: true`.
- Ideas (2026-12-09 evening: the owner took up two of them, now in `docs/ROUND6_PLAN.md`):
  - a push channel instead of the page's 1 s poll -> F2, the push stream;
  - opening a static spec (`?spec=`) in the workstation -> F3, static pages in closable tabs;
  - reading a drawn zone file from Python (a `pricedata` helper) -> ROUND6_PLAN Q9 -> closed 2026-12-09: the owner
    will plan zones FROM Python projects on the charts later ("Future plan" above).

## Future plan (not started; the owner plans it later, do not ask)

- **Zones from Python projects on the Workstation charts** (owner, 2026-12-09, answering round 6 Q9: "leave it be,
  later will plan for a feature or as an indicator to integrate the drawing of the zones from python projects. keep in
  future plan and dont ask for now"). A system such as engulfingCore would hand its zones (EG / EF, S/R) to the
  Workstation, drawn as a feature or as an indicator. Planned together with the owner when they bring it up; nothing
  is built and no question is pending. (Q9's "decision" is dropped.)

## Questions for the owner

1. ~~While the terminal stays open, the 06:30 refresh aborts (priceData unchanged) and the live layer grows (about
   2 MB a month a symbol). Close the terminal before 06:30 now and then, or move the refresh time?~~ Answered
   2026-12-08: the owner closes it before 06:30 now and then; the refresh time stays.
2. Alerts made before v0.7.0 that sit in `workspace/alerts/alerts.json` have no arming time. They keep the old rule
   (bars from their `since`), and that is harmless once their creation minute is past. Re-create any you want armed.

## Known limits

- Live bars are display and alerts only (never a tested or quoted number). A touch inside the arming minute can be
  missed (never a false fire).
- One live writer per priceData root: do not run priceData's `scripts/live_sync.py` next to `serve --live`.
- The Dukascopy path, the legacy engine (a demo, never quoted) and pre-clean bars (context only): unchanged, see
  `docs/history/NEXT-SESSION_history.md` "Not verified / known limits".

## Resume

```bash
cd C:\personalCode\tradingProjects\chartlab
python -m unittest discover -s tests                       # 513 tests (v0.21.0, 2026-12-13): 15 min 24 s (Edge for the page tests)
python -m unittest chartlab.tests.test_live_feed           # from C:\personalCode\tradingProjects: 13, about 40 s
python run.py serve --live --port 8799 --workspace <scratch folder>   # a real check without the owner's channels
```
