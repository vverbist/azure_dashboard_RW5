# Stoppage investigation: 27 November 2026

Historical, event-specific investigation and reporting scripts live in
`scripts/`. They retain their dates, assumptions, and original data paths.

| Script | Purpose |
| --- | --- |
| `investigate_stoppage_20261127.py` | Query SCADA evidence and write local investigation files |
| `report_stoppage_20261127.py` | Build the event report from local evidence |
| `settle_stoppage_20261127.py` | Retrieve settlement evidence and calculate the event's settlement impact |
| `report_settlement_20261127.py` | Build the settlement report from local results |
| `report_intraday_snapshot.py` | Report the original provisional snapshot; contains fixed event and coverage assumptions |

Run scripts using their full repository-relative paths from the project root,
for example `uv run python studies/stoppage_2026_11_27/scripts/report_stoppage_20261127.py`.
Report dependencies vary: the image report uses Pillow, which is not declared
in the production environment. Use the existing research environment for it.

Evidence and reports stay in `data/analysis/stoppage_2026-11-27/`, with settlement
outputs in its `settlement_2026-11-30/` subfolder. The provisional report accepts
an existing snapshot directory as its first argument; snapshots remain under
`data/intraday/`. The reusable current-day fetcher stays at
`scripts/run_intraday_snapshot.py`.

Retrieval scripts contact external data sources and write local files. These
scripts do not publish canonical data or control the turbine. The separate EPEX
production repair is documented in
[`../../scripts/maintenance/`](../../scripts/maintenance/README.md).
