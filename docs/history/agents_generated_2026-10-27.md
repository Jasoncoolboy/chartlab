# Agents - chartlab

## Tech Stack & Environment
- **Core Languages / Frameworks:** Python 3.x, lightweight‑charts JS, HTML/CSS
- **Database & Messaging:** No DB; uses FTMO parquet data via priceData
- **Tooling:** pip/uv, Git CLI, Windows 11+MSYS2 terminal
- **Test Runner:** pytest (`python -m pytest`), manual visual verification of generated HTML

## Workflow Rules
1. **Directory Awareness:** Inspect `ls -R C:/personalCode/tradingProjects/chartlab` before creating new scripts.
2. **Execution Integrity:** After generating a chart (`python chart.py …`), open the HTML, verify candles/zones/entries, then run `scripts/verify_history.py` if data changes.
3. **Branching & Version Control:** Never commit directly to `main`; create a feature branch (e.g., `chart‑update‑<date>`), commit concise messages, open PR.
4. **Log Analysis:** Review `logs/chartlab/*.log` for rendering warnings; treat them as source of truth.

## Code Conventions
- Use explicit variable names (`chart_spec`, `bars_df`).
- Keep HTML generation deterministic; avoid random IDs.
- Clean up temporary CSVs after `from‑csv` runs.
- Follow PEP‑8 and include type hints.


## Project Context & Guidelines

**Purpose**: Offline TradingView‑style HTML chart generator using Python.

### Tech Stack & Environment
- **Languages**: Python 3.11+, Bash (for scripts)
- **Frameworks / Libraries**: lightweight‑charts (bundled), pandas, numpy, Jinja2 for HTML templating
- **Tooling**: pip (editable install), git, Docker (optional container for reproducible builds)
- **Test Runner**: pytest (`pytest -q`)

### Workflow Rules
1. **Directory Awareness**: Verify `src/`, `docs/`, `examples/` before adding files.
2. **Execution Integrity**: After any change, run `pytest` and generate a sample chart (`python chart.py render examples/sample_spec.json out.html`).
3. **Branching**: Always work on a feature branch; keep commit messages succinct (e.g., `feat: add multi‑tf rendering`).
4. **Log Analysis**: Treat any console trace from the chart renderer as primary debugging source.

### Code Conventions
- Use explicit variable names (`candles`, `zones`, `spec`).
- Keep dependencies minimal; prune unused imports.
- Remove generated HTML/plots from the repo; they belong in `outputs/`.
- Follow PEP 8 style; run `flake8` before commits.

---
*Generated for chartlab on 2026‑10‑27.*