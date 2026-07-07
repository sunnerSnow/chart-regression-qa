# Chart Regression QA

A pixel-level **visual regression testing tool for charts and dashboards**. It
captures the same chart from two environments (e.g. a new build on `localhost`
vs. a baseline/production site), compares them pixel by pixel, and produces a
diff **heatmap** plus a graded report (PARITY / MINOR / REGRESSION).

Built for verifying that a chart still renders identically after you swap out
its data source or backend API — but it works for any two web pages that render
the same visual component.

---

## How it works

```
targets.json (indicator + stocks/symbols + URL templates)
        │
        ▼
capture  ── Playwright screenshots the chart on both environments
        │        ({symbol}__local.png  +  {symbol}__prod.png)
        ▼
detect   ── pair up local/prod screenshots per symbol
        │
        ▼
compare  ── OpenCV pixel diff  →  similarity %  +  diff heatmap
        │        (optional mask_regions blank out known-different areas)
        ▼
report   ── JSON + Markdown + HTML, plus a SQLite history
```

## Quick start (runs out of the box)

```bash
pip install -r requirements.txt
python run.py --indicator DemoIndicator
```

This compares the bundled synthetic demo pair under
`screenshots/DemoIndicator/` and writes a report to `reports/DemoIndicator/`.
The demo showcases both a real data difference **and** the masking feature
(see below).

## Using it on your own site

1. Copy `.env.example` to `.env` and set your endpoints:

   ```
   LOCAL_BASE_URL=http://localhost:3000/
   PROD_BASE_URL=https://your-baseline-site.example.com/
   ```

   No site URLs are hardcoded anywhere — everything comes from `.env` and
   `targets.json`.

2. Create `screenshots/<YourIndicator>/targets.json` (see the demo for the
   full shape):

   ```json
   {
     "stocks": ["AAPL", "MSFT"],
     "wait_selector": ".chart",
     "wait_delay_ms": 3000,
     "local_url_template": "http://localhost:3000/chart?symbol={stock}",
     "prod_url_template": "https://your-baseline-site.example.com/chart?symbol={stock}"
   }
   ```

3. Capture, then compare:

   ```bash
   python run.py --indicator YourIndicator --capture   # screenshot both envs
   python run.py --indicator YourIndicator             # compare existing shots
   python run.py --all                                 # every indicator
   python run.py --serve                               # FastAPI server
   ```

## Handling known-different regions (e.g. mismatched date ranges)

A common source of false diffs: the two environments cover **different data
ranges**, so a chart's X-axis shows different labels even when the plotted data
matches. Blank out that band on both images before diffing with `mask_regions`
in `targets.json`:

```json
"mask_regions": [
  { "x": 0.0, "y": 0.83, "w": 1.0, "h": 0.17 }
]
```

`x/y/w/h` are fractions of the image size (`0.0`–`1.0`); values `> 1` are
treated as pixels. Each rectangle is zeroed on **both** screenshots so it
contributes no difference. The masked area is logged on every run (no silent
suppression). This turns what used to require manual alignment into one line of
config.

## Classification

| Status | Default threshold |
|---|---|
| PARITY | similarity ≥ `SIM_PARITY` (99.9%) |
| MINOR | ≥ `SIM_MINOR` (95%) and below parity |
| REGRESSION | below `SIM_MINOR` |

All thresholds are configurable in `.env`.

## Configuration reference

See `.env.example`. Key groups: capture endpoints, paths, similarity
thresholds, optional OpenAI vision (Phase 2), logging.

## What is *not* in this repo

Your captured screenshots, generated diffs, reports, `.env`, browser profiles
and the SQLite DB are all git-ignored — only the bundled `DemoIndicator`
example is tracked. Nothing you capture leaks into version control.

## License

MIT — see `LICENSE`.
