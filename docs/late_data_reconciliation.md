# Late-data reconciliation runbook

## Purpose

Late source corrections are handled separately from the daily update. The daily
job remains responsible for new days, normal backfilling, and missing source
values in its short repair window. Reconciliation performs a complete,
authoritative comparison for older data without making the daily job slower or
more fragile.

The scheduled reconciliation refreshes:

- E-View delivered volume;
- TenneT/ENTSO-E long and short imbalance prices.

It also detects completely absent daily market partitions. An absent partition
is rebuilt from EDMIJ nominations, E-View delivery, ENTSO-E day-ahead prices,
and TenneT/ENTSO-E imbalance prices. If a separately stored processed SCADA
partition is available in Azure, those SCADA fields are attached as well.

## Schedule

The external Windows Task Scheduler machine is configured for Amsterdam local
time. Keep the existing daily runs at 14:00, 15:00, and 16:00. Run late-data
reconciliation at **17:00 on the 1st and 15th of every month**, with up to three
retries at 15-minute intervals.

Task command, executed with the repository as the working directory:

```powershell
.\reconcile_late_data.bat
```

The default date range is always 62 inclusive Amsterdam calendar days ending
yesterday. It is not calculated as two completed calendar months.

## Manual operation

Preview the normal rolling window:

```powershell
.\reconcile_late_data.bat --dry-run
```

Reconcile an older inclusive range:

```powershell
.\reconcile_late_data.bat --start 2026-01-15 --end 2026-02-05
```

Both `--start` and `--end` are required for a manual range. A dry run may also
be combined with a manual range. It reads Azure and the upstream sources and
prints the proposed audit, but does not change daily, monthly, or YTD artifacts
and does not upload blobs.

## Safety and publication order

The job takes the same local lock and renewable Azure lease used by the daily,
manual repair, and SCADA workflows. A lock collision fails the task so Windows
Task Scheduler can retry it.

For each selected day, source responses are validated independently before any
values are staged. A failed E-View response cannot prevent a complete price
correction from being accepted, but it makes the overall run unsuccessful so
the missing source check is retried. An incomplete response can never replace
existing valid values.

Publication follows this order:

1. Read or synchronize canonical Azure daily partitions.
2. Retrieve and validate authoritative source days.
3. Compare values by UTC timestamp and stage only accepted source changes.
4. Recalculate affected derived volume and revenue columns.
5. Atomically write and upload changed or newly created daily partitions.
6. Synchronize the complete affected Azure years again, retaining newer days
   outside the reconciliation range.
7. Rebuild and upload each affected monthly export once and each affected YTD
   export once.
8. Write the run audit.

Existing columns whose names begin with `scada_` are never replaced by market
source reconciliation.

## Required source validation

A candidate source day is accepted only when it has:

- the exact UTC quarter-hour grid for its Amsterdam calendar day;
- 96 intervals on a normal day, 92 on the spring DST transition, or 100 on the
  autumn DST transition;
- unique timestamps with the correct day boundaries;
- every required source column;
- no missing required source values.

Source changes are applied exactly, including zero-to-nonzero, nonzero-to-zero,
and small nonzero-to-nonzero corrections. Warning thresholds classify the
audit; they do not suppress valid corrections.

## Warning configuration

The defaults can be overridden in `.env`:

| Variable | Default | Meaning |
| --- | ---: | --- |
| `RECON_DELIVERED_SCADA_ABS_MWH` | `0.5` | Daily absolute delivered-versus-SCADA warning threshold |
| `RECON_DELIVERED_SCADA_RELATIVE_FRACTION` | `0.05` | Daily relative warning threshold |
| `RECON_DELIVERED_SCADA_RELATIVE_FLOOR_MWH` | `10.0` | Minimum denominator used by the relative check |
| `RECON_ZERO_VOLUME_TOLERANCE_MWH` | `0.000001` | Maximum delivered value treated as zero |
| `RECON_MEANINGFUL_SCADA_INTERVAL_MWH` | `0.05` | SCADA interval production considered meaningful |
| `RECON_ZERO_RUN_INTERVALS` | `4` | Minimum consecutive suspicious zero intervals |
| `RECON_IMBALANCE_FLAT_RUN_INTERVALS` | `32` | Minimum identical native 15-minute price run warned as unexpectedly flat |

The price check is source-aware: ordinary repeated 15-minute prices are not
flagged. Whole-day constant values and unusually long identical runs are
reported. Missing price values invalidate that source response, while a changed
valid price is accepted and recorded as subsequently changed.

## Audit reports

Every non-dry run creates:

```text
data/audit/reconciliation/reconciliation_<UTC-run-id>_<start>_<end>.csv
```

Dry-run audits are printed to standard output so the preview does not create a
data artifact. Each audit record includes:

- run ID, record type, and severity;
- source, source column, UTC timestamp, and Amsterdam day;
- old and new values;
- absolute and relative differences when meaningful;
- validation warnings;
- whether the daily change was published.

A fully checked run with no differences exits successfully and records
`no corrections were found`. Structural source or partition failures are
severity `error` and result in a nonzero exit status. Quality deviations are
warnings and do not block complete authoritative changes.

## Failure recovery

- **Source or authentication failure:** correct credentials/connectivity if
  needed and run the same command again. No incomplete source response is
  applied.
- **Lock collision:** allow the scheduled 15-minute retry to run after the
  other pipeline writer finishes.
- **Partial daily publication:** successfully published days are synchronized
  and included in their aggregates; failed days remain unpublished and the task
  exits unsuccessfully for retry.
- **Aggregate failure:** daily partitions remain canonical. Review the audit and
  rerun the same explicit date range after Azure connectivity is restored.
- **Unexpected correction:** use the audit to identify the exact source cells.
  Do not edit an aggregate directly; correct or restore the canonical daily
  partition and rebuild through the pipeline.
