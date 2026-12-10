# Round 8 plan (2026-12-10 evening)

Owner, 2026-12-10 ~16:50, after the push stream was proven on the real run:

> when i draw something make sure to add the timeframe it was drawn on for reference purpose please. be able to
> transparent the line or turn it and keep fill or line only if needed by user preferences. adding the symbol dat form
> this page is having an issue. its asking me to do it manually. is there any way for you to be able to cater to grab
> the neccessary data form ftmo accordingly ? if really cannot then lets leave it for now. yes fix 1 and 2

"1 and 2" are the two optional items of the previous answer:
1. the 2-6 s freeze at start-up when the launcher starts the FTMO terminal;
2. the live layer's `integrity: warn` that stays for the whole run after a reopen.

## What was found before planning

* **Freeze (1).** Both stall records (15:34:41, 5.7 s; 16:27:19, 2.4 s) show the live thread at
  `live.py:436 attach` -> `live.py:300 terminal_processes`. Line 436 is the line right AFTER
  `self.mt5.initialize(path, timeout=10_000)`; line 300 is the function's entry, where a thread hands Python's lock
  (GIL) back. So MetaTrader5's `initialize` held the GIL while the freshly started terminal got ready, and every other
  thread waited.
  * Controls, both run on this PC 2026-12-10:
    * The same page start without a live layer: 0 stalls.
    * priceData's real LiveSync on its FakeMT5: 0 stalls (`tests/test_live.py` fake, a scratch copy of the 14 live
      symbols).
  * The calls before attach hold no lock: `jobs.current_job` 0.4 ms, `terminal_pids` 9 ms,
    `terminal_processes` 371 ms (PowerShell, GIL free; a thread inside it is reported at line 306, not 300).
* **Warn (2).** `htf_mismatch` GER40 M5 at 16:27:21, bins 10:05-10:20 server, one second after the re-attach.
  * `_check_htf` checks every bin up to `now`, even where the live M1 has not caught up yet: the terminal had been
    closed 10:05-10:27.
  * It then marks those bins done and never checks them again. `integrity` is set back to `ok` only at start.
  * Every minute is in the live file now.
* **Drawings.** lightweight-charts-drawing keeps extra fields (`tf`, `at`) through `get`, `update`, `exportJSON` and
  `importJSON`, and an rgba line colour is drawn as given.
  * The painter skips a stroke of width 0.
  * A rectangle with width 0 (with or without fill) is still selected by a click on its edge, as with width 2. A
    click inside the fill selects nothing either way.
* **Add to priceData.** The refusal is priceData's rule (`additions.classify`). Its job adds FX / Exotics, Metals CFD
  and the US Cash index CFDs; 24 such FTMO symbols can be added. The other 109 FTMO symbols priceData lacks are
  refused: 60 equities, 29 crypto, 9 non-US indices and oils, 7 agriculture, 2 energies, UK100 and DXY. Reason: its
  audits have no session, holiday or spread rules for those markets yet ("add one by hand").

## The work

### P1: priceData live layer (priceData repo, its own PR; developed in a worktree, never in the checkout ChartLab imports)
1. **Attach only to a terminal that has run `ATTACH_AFTER_S` (20 s).**
   * The terminal's process start time is read like `jobs` does.
   * Until then the state stays `starting`, with why "the FTMO terminal started N s ago: connecting in M s".
   * Applies to the first attach and to a re-attach after a reopen, which now takes about 20 s instead of a few seconds.
   * Tests: a young terminal is NOT initialised; one 20 s old is; an unknown start time is not blocked.
   * Control: the gate off -> `initialize` called on the young terminal.
2. **HTF check honest after a reopen.**
   * Check only bins whose minutes the live M1 already covers.
   * When a minute is revised, inserted or removed, check its bins again.
   * `integrity` is recomputed every pass: `warn` while an HTF bin is still unexplained, or after a rejected bar or a
     failed probe (those stay sticky); `htf_resolved` events when a recheck passes.
   * Tests on FakeMT5:
     * a re-attach whose first read lacks the missed minutes -> no warn (control: the old rule warned);
     * a planted wrong native M5 bar -> warn, and it stays;
     * a minute revised after its bin was checked -> rechecked, ok.
3. priceData `docs/LIVE.md` + its handover.

### P2: ChartLab v0.20.0 (drawings), branch `round8-drawings`
1. **Timeframe on every drawing.**
   * A drawing the owner places gets `tf` (the chart's timeframe) and `at` (UTC epoch seconds), in the same undo step
     as the drawing.
   * It is shown:
     * as a chip in the style bar ("M15", tooltip with the date in the page's time zone);
     * in the settings dialog title;
     * in the Objects list.
   * Older drawings say "timeframe not recorded".
   * The drawing library has no copy / paste. A drawing another window drew arrives as an import with its own
     timeframe.
2. **Line on / off and line opacity.**
   * The line colour pop-over gets "Line" on / off and an opacity slider.
   * Off = width 0: the drawing is still selected by its edge. On again = the width it had before (this session),
     else the tool's remembered width, else its own.
   * Opacity is the colour's alpha (rgba). Fill on / off and opacity stay as they are.
   * So a shape can be line only, fill only, or both, and each tool remembers its last style.
   * Line on / off is offered only for shapes with a fill.
   * The settings dialog shows the same.
3. Tests: a placed drawing carries `tf` / `at` and is one undo step, survives a reload, is shown in three places.
   Line off / opacity / back on, kept per tool. A control that the plugin draws no stroke at width 0 (pixel probe).

### P3: Add to priceData for the other 109 (NOT built without the owner's choice)
* It can be done, in priceData. Its job needs per-market rules it does not have.
* Recommended: a generic class. Its checks would cover:
  * trading hours from FTMO's own session table;
  * holidays found in the data and listed for review;
  * every timeframe against M1;
  * the fabricated-candle detector;
  * costs prepared from the tester probe and adopted by a person (as now).
* The years it adds would be marked as generic-audited.
* About a day of priceData work, then one real run with the owner present (terminal closed; ~20 min a symbol).
* Asked the owner.

## Progress
- [x] Plan (this file), NEXT-SESSION.
- [x] P1 priceData: worktree, gate + tests, HTF + tests, docs, full priceData tests (166), PR #11, merged, pushed.
- [x] P2 ChartLab v0.20.0: tf stamp, line on / off + opacity, tests (5), looked at. Departures from the plan:
  * the drawing library has no copy / paste, so "a copy keeps its timeframe" was dropped;
  * the pixel test first read other tests' rectangles: drawings are per symbol, so each test now has its own symbol.
- [x] P2 full suite (500; the one failure was the round 7 title check, updated), PR #26, merged, tag v0.20.0, pushed.
- [x] P3 answered to the owner (possible as a priceData generic class, options A / B); the owner: "lets leave the symbols for now" (parked).
- [x] P1 seen on the owner's launch (17:49): attached 21 s after the terminal started, 0 stalls, integrity ok.
- [ ] Report; ask P3.
