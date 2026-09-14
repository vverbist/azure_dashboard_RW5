# -*- coding: utf-8 -*-
"""Reconcile authoritative late-arriving market data against Azure partitions.

Scheduled use (1st and 15th at 17:00 Europe/Amsterdam):
    uv run python pipeline/run_reconciliation.py

Manual corrections and read-only preview:
    uv run python pipeline/run_reconciliation.py --start 2026-06-01 --end 2026-06-30
    uv run python pipeline/run_reconciliation.py --dry-run
"""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from azure_sync import (
    market_daily_file,
    read_optional_parquet_blob,
    read_market_daily_partitions,
    sync_market_daily_cache,
    upload_market_daily_file,
)
from config import (
    COUNTRY_CODE,
    MARKET_REQUIRED_VARS,
    RECONCILIATION_AUDIT_DIR,
    validate_required_vars,
)
from pipeline_lib import (
    atomic_write_csv,
    atomic_write_parquet,
    configure_logging,
    exception_summary,
    fetch_entsoe_imbalance_prices_utc_15min,
    fetch_eview_delivered_utc_15min,
    fetch_with_retry,
    generate_period,
    local_period_to_utc,
    rebuild_month,
    rebuild_ytd,
    upload_file_to_blob,
)
from reconciliation import (
    AMSTERDAM_TIMEZONE,
    EVIEW_SOURCE,
    IMBALANCE_SOURCE,
    PARTITION_SOURCE,
    ValidationRules,
    audit_frame,
    build_missing_day,
    canonical_utc_timestamps,
    reconcile_existing_day,
    validation_warning_result,
    validate_candidate_source,
)
from scada_pipeline import pipeline_update_lock


logger = configure_logging("run_reconciliation")
DEFAULT_LOOKBACK_DAYS = 62


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, help="inclusive YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, help="inclusive YYYY-MM-DD")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report proposed changes without writing or uploading data",
    )
    args = parser.parse_args(argv)
    if (args.start is None) != (args.end is None):
        parser.error("--start and --end must be supplied together")
    if args.start is not None and args.start > args.end:
        parser.error("--start must not be after --end")
    return args


def default_reconciliation_window(
    now: datetime | None = None,
) -> tuple[date, date]:
    if now is None:
        now = datetime.now(ZoneInfo(AMSTERDAM_TIMEZONE))
    elif now.tzinfo is None:
        now = now.replace(tzinfo=ZoneInfo(AMSTERDAM_TIMEZONE))
    else:
        now = now.astimezone(ZoneInfo(AMSTERDAM_TIMEZONE))
    end_day = now.date() - timedelta(days=1)
    return end_day - timedelta(days=DEFAULT_LOOKBACK_DAYS - 1), end_day


def _days(start_day: date, end_day: date) -> list[date]:
    return [
        start_day + timedelta(days=offset)
        for offset in range((end_day - start_day).days + 1)
    ]


def _fetch_existing_sources(day: date) -> dict[str, pd.DataFrame]:
    from_date = day.isoformat()
    to_date = (day + timedelta(days=1)).isoformat()
    refreshed: dict[str, pd.DataFrame] = {}

    try:
        refreshed[EVIEW_SOURCE] = fetch_with_retry(
            EVIEW_SOURCE,
            fetch_eview_delivered_utc_15min,
            from_date,
            to_date,
        )
    except Exception as exc:
        logger.error(f"E-View reconciliation failed for {day}: {exception_summary(exc)}")

    try:
        start_utc, end_utc = local_period_to_utc(from_date, to_date)
        refreshed[IMBALANCE_SOURCE] = fetch_with_retry(
            IMBALANCE_SOURCE,
            fetch_entsoe_imbalance_prices_utc_15min,
            COUNTRY_CODE,
            start_utc,
            end_utc,
        )
    except Exception as exc:
        logger.error(
            f"Imbalance-price reconciliation failed for {day}: "
            f"{exception_summary(exc)}"
        )
    return refreshed


def _attach_available_scada(
    complete_market_day: pd.DataFrame,
    day: date,
) -> tuple[pd.DataFrame, str | None]:
    """Add separately stored processed SCADA when reconstructing a missing day."""
    blob_name = f"scada/processed/{day.year}/{day.isoformat()}.parquet"
    try:
        processed = read_optional_parquet_blob(blob_name)
    except Exception as exc:
        return complete_market_day, (
            f"stored processed SCADA lookup failed: {exception_summary(exc)}"
        )
    if processed is None:
        return complete_market_day, None
    problems = validate_candidate_source(processed, day, ())
    if problems:
        return complete_market_day, (
            f"stored processed SCADA was not attached: {'; '.join(problems)}"
        )

    scada_columns = [column for column in processed.columns if column.startswith("scada_")]
    if not scada_columns:
        return complete_market_day, "stored processed SCADA had no SCADA columns"

    market = complete_market_day.copy()
    market["_reconciliation_utc"] = canonical_utc_timestamps(market)
    enrichment = processed[scada_columns].copy()
    enrichment["_reconciliation_utc"] = canonical_utc_timestamps(processed)
    combined = market.merge(
        enrichment,
        on="_reconciliation_utc",
        how="left",
        validate="one_to_one",
    ).drop(columns="_reconciliation_utc")
    return combined, None


def _failure_audit_row(
    run_id: str,
    day: date,
    warning: str,
    *,
    source: str = PARTITION_SOURCE,
) -> dict[str, object]:
    return {
        "run_id": run_id,
        "record_type": "validation",
        "severity": "error",
        "source": source,
        "column": None,
        "timestamp_utc": None,
        "day": day.isoformat(),
        "old_value": None,
        "new_value": None,
        "absolute_difference": None,
        "relative_difference": None,
        "validation_warnings": warning,
        "published": False,
    }


def _summary_audit_row(
    run_id: str,
    start_day: date,
    end_day: date,
    message: str,
) -> dict[str, object]:
    row = _failure_audit_row(run_id, start_day, message, source="reconciliation run")
    row["record_type"] = "summary"
    row["severity"] = (
        "error"
        if any(word in message for word in ("failed", "incomplete"))
        else "info"
    )
    row["day"] = f"{start_day.isoformat()}..{end_day.isoformat()}"
    return row


def _mark_day_published(rows: list[dict[str, object]], day: date) -> None:
    day_text = day.isoformat()
    for row in rows:
        if row["day"] == day_text and row["record_type"] in {
            "change",
            "missing_partition",
        }:
            row["published"] = True


def _write_or_print_audit(
    rows: list[dict[str, object]],
    *,
    run_id: str,
    start_day: date,
    end_day: date,
    dry_run: bool,
) -> Path | None:
    report = audit_frame(rows)
    if dry_run:
        logger.info("Dry-run audit report follows; no data was written or uploaded")
        print(report.to_csv(index=False), end="")
        return None

    destination = RECONCILIATION_AUDIT_DIR / (
        f"reconciliation_{run_id}_{start_day}_{end_day}.csv"
    )
    atomic_write_csv(report, destination)
    logger.info(f"Saved reconciliation audit report: {destination}")
    return destination


def run_locked_reconciliation(
    start_day: date,
    end_day: date,
    *,
    dry_run: bool = False,
    rules: ValidationRules | None = None,
) -> pd.DataFrame:
    """Run reconciliation while the caller holds the shared pipeline lock."""
    rules = rules or ValidationRules()
    run_id = datetime.now(ZoneInfo("UTC")).strftime("%Y%m%dT%H%M%SZ")
    years = set(range(start_day.year, end_day.year + 1))
    audit_rows: list[dict[str, object]] = []

    try:
        if dry_run:
            canonical_frames = read_market_daily_partitions(
                start_day=start_day,
                end_day=end_day,
            )
            canonical_days = set(canonical_frames)
        else:
            canonical_days = sync_market_daily_cache(years=years, logger=logger)
            canonical_frames = {}
    except Exception as exc:
        audit_rows.append(
            _summary_audit_row(
                run_id,
                start_day,
                end_day,
                f"canonical Azure synchronization failed: {exception_summary(exc)}",
            )
        )
        _write_or_print_audit(
            audit_rows,
            run_id=run_id,
            start_day=start_day,
            end_day=end_day,
            dry_run=dry_run,
        )
        raise

    results = []
    for day in _days(start_day, end_day):
        logger.info(f"Reconciling {day}")
        if day not in canonical_days:
            try:
                complete_day = generate_period(
                    day.isoformat(), (day + timedelta(days=1)).isoformat()
                )
                complete_day, scada_warning = _attach_available_scada(
                    complete_day, day
                )
                result = build_missing_day(
                    day, complete_day, run_id=run_id, rules=rules
                )
                if scada_warning:
                    result.audit_rows.append(
                        _failure_audit_row(
                            run_id, day, scada_warning, source="processed SCADA"
                        )
                    )
            except Exception as exc:
                warning = f"missing partition reconstruction failed: {exception_summary(exc)}"
                logger.error(f"{day}: {warning}")
                result = validation_warning_result(
                    day,
                    run_id=run_id,
                    source=PARTITION_SOURCE,
                    warning=warning,
                )
        else:
            try:
                existing = (
                    canonical_frames[day]
                    if dry_run
                    else pd.read_parquet(market_daily_file(day))
                )
                result = reconcile_existing_day(
                    day,
                    existing,
                    _fetch_existing_sources(day),
                    run_id=run_id,
                    rules=rules,
                )
            except Exception as exc:
                warning = f"reconciliation failed: {exception_summary(exc)}"
                logger.error(f"{day}: {warning}")
                result = validation_warning_result(
                    day,
                    run_id=run_id,
                    source=PARTITION_SOURCE,
                    warning=warning,
                )
        results.append(result)
        audit_rows.extend(result.audit_rows)

    changed_results = [result for result in results if result.changed]
    incomplete_days = sorted(result.day for result in results if result.incomplete)
    if not changed_results:
        if incomplete_days:
            audit_rows.append(
                _summary_audit_row(
                    run_id,
                    start_day,
                    end_day,
                    f"reconciliation incomplete for {len(incomplete_days)} day(s)",
                )
            )
            _write_or_print_audit(
                audit_rows,
                run_id=run_id,
                start_day=start_day,
                end_day=end_day,
                dry_run=dry_run,
            )
            raise RuntimeError(
                f"Reconciliation incomplete for days: {incomplete_days}"
            )
        audit_rows.append(
            _summary_audit_row(
                run_id, start_day, end_day, "no corrections were found"
            )
        )
        _write_or_print_audit(
            audit_rows,
            run_id=run_id,
            start_day=start_day,
            end_day=end_day,
            dry_run=dry_run,
        )
        logger.info("No corrections were found")
        return audit_frame(audit_rows)

    if dry_run:
        audit_rows.append(
            _summary_audit_row(
                run_id,
                start_day,
                end_day,
                f"{len(changed_results)} daily partition(s) would change",
            )
        )
        _write_or_print_audit(
            audit_rows,
            run_id=run_id,
            start_day=start_day,
            end_day=end_day,
            dry_run=True,
        )
        if incomplete_days:
            raise RuntimeError(
                f"Dry-run reconciliation incomplete for days: {incomplete_days}"
            )
        logger.info(f"Dry run found {len(changed_results)} partition(s) to change")
        return audit_frame(audit_rows)

    publish_failures: list[date] = []
    published_days: set[date] = set()
    for result in changed_results:
        destination = market_daily_file(result.day)
        staging = destination.with_name(f".{destination.name}.{run_id}.reconcile")
        try:
            atomic_write_parquet(result.candidate, staging)
            upload_market_daily_file(staging, result.day)
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging, destination)
            published_days.add(result.day)
            _mark_day_published(audit_rows, result.day)
            logger.info(f"Published reconciled daily partition: {result.day}")
        except Exception as exc:
            publish_failures.append(result.day)
            warning = f"daily partition publication failed: {exception_summary(exc)}"
            audit_rows.append(_failure_audit_row(run_id, result.day, warning))
            logger.error(f"{result.day}: {warning}")
        finally:
            staging.unlink(missing_ok=True)

    touched_months = {(day.year, day.month) for day in published_days}
    touched_years = {day.year for day in published_days}
    try:
        if published_days:
            # Pull complete canonical years after daily publication and before
            # rebuilding. This retains newer days outside a manual or rolling
            # reconciliation window.
            sync_market_daily_cache(years=touched_years, logger=logger)
            for year, month in sorted(touched_months):
                monthly_file = rebuild_month(year, month)
                upload_file_to_blob(
                    monthly_file, f"monthly/{year}/{monthly_file.name}"
                )
            for year in sorted(touched_years):
                ytd_file = rebuild_ytd(year)
                upload_file_to_blob(ytd_file, f"exports/{year}_ytd.csv")
    except Exception as exc:
        audit_rows.append(
            _summary_audit_row(
                run_id,
                start_day,
                end_day,
                f"aggregate export publication failed: {exception_summary(exc)}",
            )
        )
        _write_or_print_audit(
            audit_rows,
            run_id=run_id,
            start_day=start_day,
            end_day=end_day,
            dry_run=False,
        )
        raise

    summary = f"published {len(published_days)} corrected or new daily partition(s)"
    if publish_failures:
        summary += f"; publication failed for {len(publish_failures)} partition(s)"
    if incomplete_days:
        summary += f"; source validation incomplete for {len(incomplete_days)} day(s)"
    audit_rows.append(
        _summary_audit_row(run_id, start_day, end_day, summary)
    )
    _write_or_print_audit(
        audit_rows,
        run_id=run_id,
        start_day=start_day,
        end_day=end_day,
        dry_run=False,
    )
    logger.info(
        f"Reconciliation complete: published {len(published_days)} daily partition(s), "
        f"rebuilt {len(touched_months)} monthly and {len(touched_years)} YTD export(s)"
    )
    if publish_failures:
        raise RuntimeError(
            f"Failed to publish reconciled partitions: {sorted(publish_failures)}"
        )
    if incomplete_days:
        raise RuntimeError(
            f"Published valid corrections, but reconciliation was incomplete for: "
            f"{incomplete_days}"
        )
    return audit_frame(audit_rows)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    start_day, end_day = (
        (args.start, args.end)
        if args.start is not None
        else default_reconciliation_window()
    )
    logger.info(
        f"Starting {'dry-run ' if args.dry_run else ''}late-data reconciliation "
        f"for {start_day} through {end_day}"
    )
    validate_required_vars(MARKET_REQUIRED_VARS)
    with pipeline_update_lock(logger=logger):
        run_locked_reconciliation(start_day, end_day, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
