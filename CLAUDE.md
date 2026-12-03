# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Python environment: managed via [uv](https://docs.astral.sh/uv/) — `.venv` lives in the repo root, pinned to Python 3.12 (see `.python-version`). Run everything through `uv run` rather than activating the venv manually.

`pyproject.toml` + `uv.lock` are the source of truth for dependencies — edit those (`uv add <package>`), don't hand-edit the requirements exports. Azure App Service's Oryx build reads `requirements.txt`; GitHub Actions installs `requirements-test.txt`. After changing dependencies, regenerate both:

```bash
uv export --format requirements.txt --no-hashes -o requirements.txt
uv export --format requirements.txt --extra test --no-hashes -o requirements-test.txt
```

```bash
uv sync --extra test

# FastAPI + static JS app
uv run uvicorn api.main:app --reload
# Frontend: http://127.0.0.1:8000/  API docs: http://127.0.0.1:8000/docs

# Tests (API, shared calculations, pipeline, and standalone analysis;
# external services are mocked for normal test runs)
uv run pytest
uv run pytest tests/test_shared_calculations.py::test_summary_table_calculation  # single test

# Validate shared calculations against a real CSV export
uv run python scripts/validate_shared_calculations.py data/exports/2026_ytd.csv
```

A `.claude/launch.json` entry named `fastapi` should point at `.venv\Scripts\python.exe` in the repo root.

### Environment variables (`.env`, see `.env.example`)

- `AZURE_STORAGE_CONNECTION_STRING` — required to read blob data; `AZURE_CONTAINER_NAME` defaults to `rw5data-turbine-edmij-entsoe` for the dashboard. The market pipeline validates both explicitly.
- `EDMIJ_USERNAME`/`PASSWORD`, `EVIEW_USERNAME`/`PASSWORD`, `ENTSOE_TOKEN` — only needed by `pipeline/`, not the dashboard.
- `IDB_URL`, `IDB_TOKEN`, `IDB_ORG`, `IDB_BUCKET` — used for manual SCADA retrieval and research fetchers.
- Authentication setup and runtime cache controls are documented in `docs/auth_setup.md` and `README.md`.

## Architecture

Single app: `api/main.py` mounts `api/routes/*` under `/api` and serves `frontend/` as static files — no bundler/Node build step. `frontend/index.html` loads `frontend/static/dashboard/main.js` directly as a module. `frontend/static/app.js` is a compatibility entry that also imports it. Plotly's pinned strict bundle and Montserrat fonts are served locally from `frontend/static/vendor/` and `frontend/static/fonts/`.

HTML and application static files use `Cache-Control: no-cache`, allowing browser revalidation. `frontend/index.html` also has explicit `?v=` versions for styles and the main module. Vendor/font assets have immutable one-year caching; use a new filename or URL version when replacing them.

`app_core/` holds the shared calculation/data-prep code, called by the API routes:

- `storage.py` — Azure Blob read/list.
- `calculations.py` / `benchmarks.py` — summary/variance tables, Greenchoice and strike-price diagnostics.
- `anomalies.py`, `monthly.py`, `quality.py` — anomaly event grouping, monthly KPI tables, data-quality checks.
- `chart_data.py` / `dashboard.py` — shape prepared frames into API/chart-ready payloads (`prepare_dashboard_frames`, bridge components, timeseries).
- `metadata.py`, `formatting.py`, `serialization.py` — column metadata/labels, display formatting, JSON-safe serialization (`to_jsonable`).

Dashboard data routes use `dashboard_query()` in `api/routes/_common.py` to parse query params into a `DashboardSettings` object. Dataset resolution defaults to the latest `exports/*.csv` blob. `load_prepared_frames()` loads a dataset snapshot, then calls `prepare_dashboard_frames()` for filtering, resampling, and diagnostics. Routes return JSON via serialization helpers, or CSV downloads. Authentication and dataset-listing routes have their own flows.

`app_core/storage.py` maintains a bounded, process-local dataset snapshot cache with ETag-based refresh and a TTL for the dataset catalog. Snapshots also cache timestamp parsing and setting-independent diagnostics. A failed replacement retains the previous valid snapshot while surfacing the error. Multiple Uvicorn workers have separate caches; see the runtime controls in `README.md`.

`pipeline/` is a separate, standalone data-ingestion workflow (EDMIJ nominations + E-View delivered volumes + ENTSO-E prices → daily parquet → monthly/YTD CSV → upload back to the same Azure blob container that the dashboards read from). `run_daily_update.py` handles forward updates and short NaN repair; `run_reconciliation.py` performs the twice-monthly 62-day authoritative late-data comparison described in `docs/late_data_reconciliation.md`. It is not wired in as a proper package yet (no `__init__.py`, imports its `config.py` as a bare module) and is not part of the dashboard app's runtime.

## Repository boundaries

- Keep production ingestion and publishing in `pipeline/`.
- Keep reusable local utilities in `scripts/`; dated repairs that publish production data belong in `scripts/maintenance/` and must document their effects.
- Group standalone research and dated incident investigations under `studies/<topic>/`, with a README describing entry points and data locations. These are not imported by the dashboard or production pipeline.
- Shared one-minute SCADA retrieval stays in `scripts/fetch_scada_1min.py` because several studies reuse it. `scripts/run_intraday_snapshot.py` creates local provisional snapshots; the November 2026 event-specific report lives with its incident study.
- Local data and generated outputs remain at their existing paths under ignored `data/` or study-local ignored folders. Moving a script must preserve its repository-root resolution, imports, and data paths.
- `.tmp/`, `.uv-cache/`, Python caches, `.env`, and legacy `.streamlit/secrets.toml` are local-only. Preserve credentials and backfill files when tidying caches.
- Keep the root Windows launchers and generated requirements exports. Package/import refactoring is separate from folder organization.
