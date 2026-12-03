# Local utilities

Run commands from the repository root with `uv run python <script>`.

| Script | Purpose and effects |
| --- | --- |
| `validate_shared_calculations.py` | Validate calculations against a supplied local CSV |
| `fetch_scada_1min.py` | Retrieve one-minute SCADA into local daily caches; shared by several studies |
| `run_intraday_snapshot.py` | Query source systems for today's completed quarter-hours and write a provisional snapshot under `data/intraday/`; does not publish canonical data |
| `maintenance/repair_epex_20261121.py` | Dated production repair; see the maintenance notes before running |

Standalone analyses and incident reports live in [`../studies/`](../studies/README.md).
Regular production updates, reconciliation, imports, and publishing remain in
`pipeline/`, with the existing root Windows launchers.

The intraday fetcher is reusable. Its original event-specific report is at
`studies/stoppage_2026_11_27/scripts/report_intraday_snapshot.py`; that report
contains fixed coverage assertions and incident assumptions, so it is not a
general report for arbitrary snapshots.
