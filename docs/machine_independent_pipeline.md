# Machine-independent pipeline

Azure Blob Storage is the canonical store for daily market data, SCADA data,
monthly exports, and YTD exports. A machine's local `data/` directory is a
rebuildable cache after the initial migration below.

## One-time migration

Run this once on the machine that currently has the complete `data/daily`
history:

```powershell
uv run python pipeline/publish_daily_cache.py
```

The command validates every daily parquet file and uploads only partitions that
do not already exist in Azure. Use `--overwrite` only when deliberately replacing
existing canonical partitions.

Daily and SCADA updates refuse to publish aggregate exports until Azure contains
canonical daily market partitions. This prevents a fresh machine's short local
backfill from replacing the complete YTD export.

## Running from another machine

The machine needs the repository, its Python environment, and a configured
`.env`. It does not need a copied `data/` directory.

Daily market update:

```powershell
.\update_daily_data.bat
```

Late-data reconciliation:

```powershell
.\reconcile_late_data.bat
```

See the dedicated
[`late-data reconciliation runbook`](late_data_reconciliation.md) for source
validation, audit interpretation, and failure recovery.

The default reconciliation range is an inclusive rolling 62-day period ending
yesterday, calculated in `Europe/Amsterdam`. It is deliberately separate from
the daily updater: it re-downloads complete E-View delivered-volume and
TenneT/ENTSO-E imbalance-price source days, detects any changed values, validates
the source response, preserves SCADA fields, and publishes only changed daily
partitions. Missing daily partitions are reconstructed from every required
market source.

Preview without changing local data artifacts or Azure blobs:

```powershell
.\reconcile_late_data.bat --dry-run
```

For a correction outside the rolling window, supply both inclusive dates:

```powershell
.\reconcile_late_data.bat --start 2026-01-15 --end 2026-02-05
```

### Windows Task Scheduler

Scheduling is managed on the external Amsterdam-time pipeline machine. Keep the
existing daily task at 14:00 with its 15:00 and 16:00 retries. Add a separate
task with these settings:

- **Name:** `RW5 Late Data Reconciliation`
- **Trigger:** monthly on days 1 and 15 at 17:00
- **Timezone:** the machine remains on Windows `W. Europe Standard Time`
  (Europe/Amsterdam, including daylight-saving changes)
- **Program/script:** the absolute path to `reconcile_late_data.bat`
- **Start in:** the absolute repository root
- **Retry on failure:** every 15 minutes, up to 3 times
- **Overlapping instances:** do not start a new instance

The exact scheduled command is:

```powershell
C:\absolute\path\to\azure_dashboard_RW5\reconcile_late_data.bat
```

Both jobs take the same local lock and renewable Azure lease. If the daily task
is still active at 17:00, reconciliation exits unsuccessfully and the scheduled
retry runs after the lock is released.

Every non-dry run writes a CSV audit beneath
`data/audit/reconciliation/`. A clean run with no source differences succeeds
and records `no corrections were found`. Structural source failures fail the
task so Task Scheduler can retry; valid corrections from other source-days can
still be published safely.

Warning defaults are configurable through `.env`:

- delivered versus complete SCADA day: absolute difference above 0.5 MWh, or
  relative difference above 5%, with a 10 MWh denominator floor;
- at least four consecutive near-zero delivered intervals while SCADA actual
  energy exceeds 0.05 MWh per interval;
- an unchanged imbalance price for 32 consecutive native 15-minute intervals
  (eight hours), with whole-day flat series always warned.

These thresholds control audit severity only. Every complete authoritative
source correction is accepted, including small changes.

SCADA update after connecting eCatcher:

```powershell
.\update_scada_data.bat
```

At the start of a publishing update, the selected Azure daily history is
downloaded into `data/daily`. Changed daily partitions are uploaded before
monthly and YTD exports are rebuilt and published. Reconciliation synchronizes
the complete affected years again immediately before rebuilding aggregates.

## ENTSO-E request limits

The client is pinned to entsoe-py 1.0.0. Each HTTP request uses a 10-second
connection timeout and a 60-second read timeout. These are connection/read
inactivity limits, not a deadline for the full query, which can span several
requests. Library retries are disabled (`retry_count=1` means one attempt).
The pipeline's `fetch_with_retry` makes up to three attempts with 5- and
10-second waits. This policy applies to both day-ahead and imbalance prices,
including late-data reconciliation.

## Azure layout

```text
daily/YYYY/YYYY-MM-DD.parquet
scada/raw/YYYY/YYYY-MM-DD.parquet
scada/processed/YYYY/YYYY-MM-DD.parquet
monthly/YYYY/YYYY-MM.csv
exports/YYYY_ytd.csv
locks/pipeline-update.lock
```

The lock blob uses a renewable Azure lease. The existing local lock remains in
place as a second guard. Together they prevent daily, reconciliation, repair,
and SCADA writers on different machines from publishing concurrently.

Keep only one scheduled daily updater enabled. Other configured machines can be
used for manual runs or as replacements without copying pipeline data.
