# Data Story Studio

Upload a CSV and get an instant profile of every column, a short list of
chart recommendations with plain-English reasons, a chart builder with a
live preview, and a story builder that assembles charts and text into a
one-page story you can export as Markdown or standalone HTML.

Everything is deterministic and standard-library only for the data work:
CSV parsing uses `csv`, type inference and statistics are hand-written,
and charts are rendered server-side as SVG. No pandas, no model calls,
no external assets.

**Honest limits:** CSV only. Uploads are capped at 1 MB, 5,000 rows,
and 40 columns, and ragged rows (a row with a different field count than
the header) are rejected with the offending row number. Type inference
is a heuristic: a column counts as numeric or date when at least 80% of
its values parse as one. Recommendations follow the fixed rules below -
they are a sensible starting point, not an analyst.

## Features

- CSV upload (file or paste) or bundled samples, BOM-safe parsing
- Per-column profile: inferred type (numeric / date / category / text),
  count, null %, distinct count, min / max / mean / median for numeric
  columns, date range for date columns, top-5 values for category/text
- Chart recommendations with reasons, each with a rendered preview and
  an "Add to story" action:
  - date + numeric -> line (sum over time)
  - category + numeric -> bar (top 8 groups, sum)
  - numeric + numeric -> scatter
  - single numeric -> histogram (10 bins)
  - category alone -> count bar
- Chart builder: bar / line / scatter / histogram, sum / mean / count
  aggregations, live preview through a JSON API, all charts drawn as
  server-side SVG with escaped labels (column names cannot inject markup)
- Story builder: chart blocks and text blocks, reorder by HTML5
  drag-and-drop (saved on drop) or up/down buttons, rename, delete
- One-page story view, export as Markdown or as a standalone HTML file
- Accounts with PBKDF2-hashed passwords, per-user isolation for
  datasets, charts, and stories, CSRF protection on every POST,
  light/dark theme, responsive layout

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py          # http://127.0.0.1:5008
```

Demo account (seeded with the monthly sales sample, profiled by the
real engine, plus a prebuilt story with two charts):
`demo@datastory.local` / `demo1234`

Environment variables:

| Variable | Default | Purpose |
|---|---|---|
| `DATA_STORY_SECRET_KEY` | `dev-only-change-me` | Flask session secret; set a long random value in production |
| `DATA_STORY_DB` | `datastory.db` | SQLite database path |
| `PORT` | `5008` | Port for `python app.py` |

## Example output (real, from the bundled samples)

Profiling `data/samples/monthly_sales.csv` (36 rows, 5 columns) gives:

- `date` - date, 2026-01-05 to 2026-09-28, 36 distinct
- `region` - category, 4 distinct (North, South, East, West - 9 rows each)
- `product` - category, 2 distinct (Widget 18, Gadget 18)
- `units` - numeric, min 60, max 210, mean 125.92, median 122.5
- `revenue` - numeric, min 1900, max 5600, mean 3528.33, median 3460

Recommendations: line "units over time", bar "units by region",
scatter "revenue vs units", histogram "Distribution of units".
The bar chart totals units per region as East 1290, North 1245,
West 1115, South 883.

Profiling `data/samples/website_traffic.csv` (30 rows, 4 columns):
`sessions` is numeric with min 300, max 2150, mean 974.67, median 860;
`conversions` min 18, max 99, mean 54.93. Sessions by channel totals:
Organic 13470, Paid 8200, Social 4680, Email 2890.

## Tests

```bash
python -m pytest -q    # 37 tests: parsing limits and ragged rows, type
                       # inference, profile stats, recommendation rules,
                       # chart data, SVG escaping, auth, CSRF, per-user
                       # isolation, upload errors, story CRUD / reorder
                       # (buttons and JSON), Markdown and HTML exports
```

## Deploy

`Dockerfile` + `deploy/` (Compose on `127.0.0.1:5008`, Caddy snippet
for `data-story-studio.40.160.149.104.nip.io`, `deploy-remote.sh`,
`smoke-test.py`) mirror my other portfolio services. Set
`DATA_STORY_SECRET_KEY` in `deploy/.env`; change or remove the demo
account on a public host.
