# Vendored libraries (workstation only)

Pinned copies, so the workstation runs offline. Chosen 2026-12-02 on a benchmark on real priceData EURUSD M1 (see
`docs/WORKSTATION_PLAN.md`, "Library decision"). Upgrade only by replacing the file, updating this table and re-running
`tests/test_workstation_page.py`.

| file | package | licence | source | sha256 |
|---|---|---|---|---|
| `lightweight-charts-5.3.0.standalone.production.js` | lightweight-charts 5.3.0 (TradingView) | Apache-2.0, `LICENSE-lightweight-charts.txt` (keep the TradingView attribution logo on: `layout.attributionLogo`, the default) | npm `lightweight-charts@5.3.0`, `dist/` | `338a625ece52c5b85fb026e222dad5d0f365f745060afbfae96bda91636142e9` |
| `lightweight-charts-drawing-0.11.2.umd.js` | lightweight-charts-drawing 0.11.2 (deepentropy) | MIT, `LICENSE-lightweight-charts-drawing.txt` | npm `lightweight-charts-drawing@0.11.2`, `dist/lightweight-charts-drawing.umd.cjs` | `1384b242fee92cc60ce48b9a57c2178cc2ca6d7b50b8672c46bc44e28f42e081` |

The static viewers (`assets/viewer.html`, `assets/review_viewer.html`) keep lightweight-charts 4.2.0
(`assets/lightweight-charts.standalone.production.js`): engulfingCore's pages call v4 APIs through `ChartLab.api()`.
