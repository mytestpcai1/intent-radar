# IntentRadar — Local-First Buying-Intent & Pain-Point Finder

Zero-subscription Python tool that scans Hacker News and GitHub Issues for high buying-intent discussions (`willing to pay`, `looking for a tool`, `alternative to`, `pain point`, `hire/build`), scores them `0–100`, and exports `JSON`, `CSV`, `Markdown`, and a local HTML dashboard.

## Quick Start
```bash
python intent_radar.py --keywords saas automation scraper --min-score 15 --strict
python intent_radar.py --serve --port 8787
```

Includes interactive HTML dashboard (`filterRows()` by keyword/source + one-click `Export Visible CSV`).

## Tests
```bash
python -m unittest discover -s tests -v
```
