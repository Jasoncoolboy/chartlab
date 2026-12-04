# ChartLab — next session / handover

Start here, then `README.md`. Older handovers: `docs/history/NEXT-SESSION_history.md` (workstation rounds 1-2, v0.4.x,
September); the finished September to-do list: `docs/history/todo_2026-09.md`.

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

- [ ] Live use: `python run.py serve --live --open` with the FTMO terminal open. Watch the badge. The Alerts tab says
      "checks every 1 s".
- [ ] After the next real refresh, check the hand-over in priceData: `python scripts/live_sync.py --status`, events
      `"kind": "handover"`, `ok: true`.
- Ideas, not asked for:
  - a push channel instead of the page's 1 s poll;
  - reading a drawn zone file from Python (a `pricedata` helper);
  - opening a static spec (`?spec=`) in the workstation.

## Questions for the owner

1. While the terminal stays open, the 06:30 refresh aborts (priceData unchanged) and the live layer grows (about
   2 MB a month a symbol). Close the terminal before 06:30 now and then, or move the refresh time?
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
python -m unittest discover -s tests                       # 260, about 4 min (Edge for the page tests)
python -m unittest chartlab.tests.test_live_feed           # from C:\personalCode\tradingProjects: 13, about 40 s
python run.py serve --live --port 8799 --workspace <scratch folder>   # a real check without the owner's channels
```
