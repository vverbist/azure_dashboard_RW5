# RW5 Revenue Dashboard

Dashboard for RW5 turbine production, market revenues, imbalance settlement,
and SCADA diagnostics. A FastAPI backend serves a buildless JavaScript frontend
and reads published datasets from Azure Blob Storage.

The production pipeline retrieves source data and publishes daily, monthly,
and year-to-date datasets. Shared calculations live in `app_core/`; standalone
research and incident investigations live in `studies/`.

## Quick start

Use Python 3.12 (pinned in `.python-version`) and `uv`. Run these commands from
the repository root:

```powershell
uv sync
```

For a new checkout, copy `.env.example` to `.env` and fill in the credentials
needed for your workflow. Keep an existing `.env` when updating a checkout.
The dashboard needs Azure Blob Storage access to load datasets.

Start the dashboard:

```powershell
.\start_webapp.bat
```

Or run it directly:

```powershell
uv run uvicorn api.main:app --reload
```

- [Dashboard](http://127.0.0.1:8000/)
- [Interactive API documentation](http://127.0.0.1:8000/docs)

The frontend needs no Node installation or build step.

## Repository layout

| Directory | Purpose |
| --- | --- |
| `api/` | FastAPI startup, HTTP routes, and static-file serving |
| `app_core/` | Shared calculations, data preparation, authentication, and storage |
| `frontend/` | Buildless dashboard, styles, and local vendor assets |
| `pipeline/` | Production data ingestion, reconciliation, and publishing |
| `scripts/` | Reusable local utilities; dated production repairs live in `scripts/maintenance/` |
| `studies/` | Standalone research and incident investigations, each with a README |
| `docs/` | Setup, operations, data reference, and roadmap |
| `tests/` | Automated API, calculation, pipeline, and analysis checks |
| `data/` | Ignored local data, caches, audit records, and generated outputs |

Use the root `.bat` launchers for common Windows tasks. Dependency definitions
live in `pyproject.toml` and `uv.lock`; `requirements.txt` and
`requirements-test.txt` are generated exports used by Azure and CI.

See [`scripts/README.md`](scripts/README.md) for reusable utilities and
[`studies/README.md`](studies/README.md) for research and incident scripts.

## Environment variables

Store local settings in `.env`, using [`.env.example`](.env.example) as the
template. Set hosted settings in the Azure App Service configuration.

| Workflow | Variables |
| --- | --- |
| Dashboard / Azure storage | `AZURE_STORAGE_CONNECTION_STRING`, `AZURE_CONTAINER_NAME` |
| Market data pipeline | Storage settings plus `EDMIJ_USERNAME`, `EDMIJ_PASSWORD`, `EVIEW_USERNAME`, `EVIEW_PASSWORD`, `ENTSOE_TOKEN` |
| Manual SCADA retrieval | `IDB_URL`, `IDB_TOKEN`, `IDB_ORG`, `IDB_BUCKET`; storage settings when downloading or publishing blobs |

The dashboard defaults `AZURE_CONTAINER_NAME` to
`rw5data-turbine-edmij-entsoe`. The market pipeline requires it explicitly.
Local credentials and data caches are ignored by Git.

## Common tasks

Windows launchers run from the project directory and use the `uv` environment:

| Task | Command | Result |
| --- | --- | --- |
| Start the dashboard | `.\start_webapp.bat` | Serve the dashboard and API locally |
| Update market data | `.\update_daily_data.bat` | Fetch new data, repair recent gaps, rebuild exports, and publish to Azure |
| Reconcile late data | `.\reconcile_late_data.bat` | Re-check the trailing 62 completed days and publish corrections |
| Update SCADA | `.\update_scada_data.bat` | Retrieve missing SCADA, enrich market files, and publish updates; connect eCatcher first |

Scheduled jobs, machine setup, and recovery are documented in
[`docs/machine_independent_pipeline.md`](docs/machine_independent_pipeline.md).

## Late-data reconciliation

The daily update remains responsible for new days, missing values, and its
normal short backfill. A separate reconciliation re-checks authoritative E-View
delivered volumes and TenneT/ENTSO-E imbalance prices over the 62 completed
Amsterdam calendar days ending yesterday:

```powershell
.\reconcile_late_data.bat
```

Use `--dry-run` to report proposed corrections without writing data artifacts or
uploading blobs. Rare older corrections can use an explicit inclusive range:

```powershell
.\reconcile_late_data.bat --dry-run
.\reconcile_late_data.bat --start 2026-06-01 --end 2026-06-30
```

The operating model, validation rules, audit format, and recovery steps are in
[`docs/late_data_reconciliation.md`](docs/late_data_reconciliation.md). External
Windows Task Scheduler setup is also summarized in
[`docs/machine_independent_pipeline.md`](docs/machine_independent_pipeline.md).

## Manual SCADA Update

Connect the turbine in eCatcher, then run:

```bash
uv run python pipeline/run_scada_update.py
```

The command checks the previous 14 completed Amsterdam calendar days. It
restores raw partitions from Azure when possible, queries InfluxDB only for
missing days, uploads raw data before analysis, enriches available market daily
files, and rebuilds affected monthly/YTD exports.

Preview local coverage without network calls or file changes:

```bash
uv run python pipeline/run_scada_update.py --dry-run
```

Use `--refresh` to deliberately replace cached SCADA for the selected window,
or `--no-upload` for a local-only test run.

An existing multi-day cache with the five direct ENERCON signals can be
partitioned and published without querying InfluxDB:

```bash
uv run python pipeline/import_scada_cache.py --source data/scada/scada_h1_2026.parquet --start 2026-01-01 --end 2026-06-30
```

## Research and local utilities

| Area | Entry point |
| --- | --- |
| Curtailment timing and zero-nomination analysis | [`studies/curtailment_delay/`](studies/curtailment_delay/README.md) |
| Wind direction and wake research | [`studies/wind_direction/`](studies/wind_direction/README.md) |
| 27 November 2026 stoppage investigation and settlement reports | [`studies/stoppage_2026_11_27/`](studies/stoppage_2026_11_27/README.md) |
| Shared SCADA retrieval, CSV validation, and provisional intraday snapshots | [`scripts/`](scripts/README.md) |
| Dated production repairs | [`scripts/maintenance/`](scripts/maintenance/README.md) |

Studies run separately from the dashboard and production pipeline. Existing
local data and output paths are preserved; see each study's README for its
environment and inputs. Curtailment methods and Spyder instructions are in
[`docs/curtailment_delay_analysis.md`](docs/curtailment_delay_analysis.md).

## Azure deployment

```bash
uvicorn api.main:app --host 0.0.0.0 --port 8000
```

The frontend is a buildless static app in `frontend/`. FastAPI serves `frontend/index.html` and `frontend/static/*`, so the app needs only the one Uvicorn startup command in Azure.

The GitHub Actions workflow runs tests and deploys pushes to `master`; Azure's
Oryx build installs the production requirements export. Configure Microsoft
Entra ID / Easy Auth using [`docs/auth_setup.md`](docs/auth_setup.md).

## FastAPI Endpoints

The dashboard opens on **Overview**, with current-month-to-date production and
revenue in Amsterdam time. The sidebar links to **Monthly reporting**, **Analysis**
(charts, existing anomalies, and commercial assumptions), and **Data quality**.
Date controls sit above the pages; chart resolution and anomaly row limits sit
beside their views. Commercial assumptions still apply throughout the dashboard.

Monthly reporting retains all commercial and SCADA metrics. Tables show the period
total followed by newest months, with fixed metric labels, grouped commercial rows,
and highlighted partial months. Monthly charts and technical details can be expanded
when needed. Overview's daily charts use the existing server-side aggregation.

Select a month header in either monthly table to open that month's Overview;
Analysis follows the same dates. Calendar, July–June and rolling reporting periods
remain selected. In a custom report, the month is restricted to the custom dates
and becomes the new custom range. Period totals are not navigation links.
The small **?** buttons explain existing metrics, including capture-price
denominators and SCADA coverage, in a keyboard-accessible dialog.

Refresh feedback distinguishes loading, unapplied settings, failures and partial
success. Older results stay visible but dimmed, with interactions and downloads
disabled until a successful refresh. Failed refreshes offer a retry; partial
success keeps available sections usable and offers a full-dashboard retry.

The dashboard's **Reporting period** selector supports calendar years, July–June
years, rolling 12 completed months, and custom dates. It defaults to the current
Amsterdam calendar year. Reporting views combine the required annual
`exports/YYYY_ytd.csv` files; historical data does not need to be republished into
a combined file. Rolling periods end at the last completed month represented in
the latest annual export (not the machine's current date).

The coverage banner distinguishes requested dates from available data and counts
expected 15-minute intervals, including Amsterdam daylight-saving changes. Missing
yearly files are flagged. This interval coverage is separate from source-value
completeness and SCADA validity. Totals use available data and are labelled
**Period total**; they do not fill missing dates with zero production.

Monthly tables cover the reporting period; quick month filters narrow the other
tabs. The selected period defaults to the current Amsterdam calendar month when
it overlaps the reporting period; historical reporting periods open in full.
The January "Last full month" shortcut falls back to available January data
when December is outside the reporting period. Editing either date switches to
custom dates. Custom monthly slices are marked partial and are not extrapolated.
CSV downloads use the same reporting data and include the reporting dates in their
filenames. Existing API clients can still request individual `dataset` files;
the new `reporting_period` parameter (`calendar:2027`, `july:2026`, `rolling`, or
`custom`) takes precedence when supplied. Custom periods require both date bounds
and retain the configured API date-range limit.

- `GET /api/datasets`
- `GET /api/me`
- `GET /api/dashboard` (bundled payload used by the frontend)
- `GET /api/summary`
- `GET /api/monthly`
- `GET /api/revenue-bridge`
- `GET /api/greenchoice-bridge`
- `GET /api/strike-exposure`
- `GET /api/timeseries`
- `GET /api/timeseries/aggregates`
- `GET /api/anomalies`
- `GET /api/anomalies/event-rows`
- `GET /api/data-quality`
- `GET /api/scada`
- `GET /api/downloads/filtered-data`
- `GET /api/downloads/summary-table`
- `GET /api/downloads/variance-table`
- `GET /api/downloads/monthly-kpi-overview`
- `GET /api/downloads/monthly-numeric`
- `GET /api/downloads/scada-monthly-overview`
- `GET /api/downloads/scada-monthly-numeric`
- `GET /api/downloads/anomalies/{anomaly_type}`

Common query parameters include `dataset`, `timestamp_col`, `start_date`, `end_date`, `resampling_rule`, `greenchoice_afslag_percentage`, `greenchoice_afslag_floor`, `gvo_value`, `strike_price`, `row_count`, and `chart_group`.

## Shared Python Logic

Refactored calculation areas:

- Metadata and formatting: `app_core/metadata.py`, `app_core/formatting.py`
- Azure Blob loading: `app_core/storage.py`
- Summary and variance calculations: `app_core/calculations.py`
- Greenchoice and strike diagnostics: `app_core/benchmarks.py`
- Anomaly tables: `app_core/anomalies.py`
- Monthly KPI tables: `app_core/monthly.py`
- Data quality checks: `app_core/quality.py`
- API/chart-ready payload helpers: `app_core/chart_data.py`, `app_core/dashboard.py`

## Tests and Validation

Run the test suite:

```bash
uv sync --extra test
uv run pytest
```

GitHub Actions installs the lock-derived `requirements-test.txt`; Azure/Oryx
continues to use the production-only `requirements.txt`.

After changing dependencies in `pyproject.toml` and `uv.lock`, regenerate both
exports instead of editing them by hand:

```powershell
uv export --format requirements.txt --no-hashes -o requirements.txt
uv export --format requirements.txt --extra test --no-hashes -o requirements-test.txt
```

Run a representative CSV validation without the API:

```bash
uv run python scripts/validate_shared_calculations.py data/exports/2026_ytd.csv
```

## Known Limitations

- Dataset snapshots are process-local. Running multiple Uvicorn workers gives each worker
  its own bounded cache.
- The pipeline still uses standalone script imports. Run its entry points as
  documented; package/import refactoring is separate from the folder cleanup.

## Runtime controls

The defaults target the current B1 Linux App Service and low concurrency:

- `DATASET_CACHE_MAX_SNAPSHOTS=4`
- `DATASET_CACHE_MAX_BYTES=268435456` (256 MiB)
- `DATASET_CATALOG_TTL_SECONDS=60`
- `DASHBOARD_CHART_POINT_BUDGET=3000`
- `DASHBOARD_MAX_DATE_RANGE_DAYS=730`
- `DASHBOARD_MAX_CONCURRENT_COMPUTATIONS=2`

Snapshots are loaded lazily and replaced only after a new ETag version downloads and
parses successfully. A failed replacement remains visible as an error and does not evict
the previous valid cached snapshot. Plotly's strict 2.35.2 bundle and Montserrat are
pinned and served locally so the browser can use a same-origin Content Security Policy
without permitting dynamic JavaScript evaluation.

## Documentation

- [Roadmap and open product decisions](docs/roadmap.md)
- [Machine setup and scheduled pipeline operations](docs/machine_independent_pipeline.md)
- [Late-data reconciliation and recovery](docs/late_data_reconciliation.md)
- [Authentication setup](docs/auth_setup.md)
- [SCADA data dictionary](docs/scada_data_dictionary.md)
- [Study index](studies/README.md)
