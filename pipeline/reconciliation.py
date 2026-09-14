# -*- coding: utf-8 -*-
"""Pure comparison and validation logic for late market-data reconciliation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Mapping

import pandas as pd

from config import (
    RECON_DELIVERED_SCADA_ABS_MWH,
    RECON_DELIVERED_SCADA_RELATIVE_FLOOR_MWH,
    RECON_DELIVERED_SCADA_RELATIVE_FRACTION,
    RECON_IMBALANCE_FLAT_RUN_INTERVALS,
    RECON_MEANINGFUL_SCADA_INTERVAL_MWH,
    RECON_ZERO_RUN_INTERVALS,
    RECON_ZERO_VOLUME_TOLERANCE_MWH,
)
from pipeline_lib import recalculate_derived_columns


AMSTERDAM_TIMEZONE = "Europe/Amsterdam"
EVIEW_SOURCE = "E-View delivered volume"
IMBALANCE_SOURCE = "TenneT/ENTSO-E imbalance prices"
PARTITION_SOURCE = "canonical daily partition"

SOURCE_COLUMNS: dict[str, tuple[str, ...]] = {
    EVIEW_SOURCE: ("delivered_volume_mwh",),
    IMBALANCE_SOURCE: (
        "imbalance_long_eur_per_mwh",
        "imbalance_short_eur_per_mwh",
    ),
}

MARKET_SOURCE_COLUMNS = (
    "epex_eur_per_mwh",
    "imbalance_long_eur_per_mwh",
    "imbalance_short_eur_per_mwh",
    "nominated_volume_mwh",
    "delivered_volume_mwh",
)

COLUMN_SOURCES = {
    "epex_eur_per_mwh": "ENTSO-E day-ahead prices",
    "imbalance_long_eur_per_mwh": IMBALANCE_SOURCE,
    "imbalance_short_eur_per_mwh": IMBALANCE_SOURCE,
    "nominated_volume_mwh": "EDMIJ nominations",
    "delivered_volume_mwh": EVIEW_SOURCE,
}

AUDIT_COLUMNS = [
    "run_id",
    "record_type",
    "severity",
    "source",
    "column",
    "timestamp_utc",
    "day",
    "old_value",
    "new_value",
    "absolute_difference",
    "relative_difference",
    "validation_warnings",
    "published",
]


@dataclass(frozen=True)
class ValidationRules:
    delivered_scada_absolute_mwh: float = RECON_DELIVERED_SCADA_ABS_MWH
    delivered_scada_relative_fraction: float = (
        RECON_DELIVERED_SCADA_RELATIVE_FRACTION
    )
    delivered_scada_relative_floor_mwh: float = (
        RECON_DELIVERED_SCADA_RELATIVE_FLOOR_MWH
    )
    zero_volume_tolerance_mwh: float = RECON_ZERO_VOLUME_TOLERANCE_MWH
    meaningful_scada_interval_mwh: float = RECON_MEANINGFUL_SCADA_INTERVAL_MWH
    zero_run_intervals: int = RECON_ZERO_RUN_INTERVALS
    imbalance_flat_run_intervals: int = RECON_IMBALANCE_FLAT_RUN_INTERVALS


@dataclass
class DayReconciliation:
    day: date
    candidate: pd.DataFrame | None = None
    audit_rows: list[dict[str, object]] = field(default_factory=list)
    changed_columns: set[str] = field(default_factory=set)
    new_partition: bool = False
    incomplete: bool = False

    @property
    def changed(self) -> bool:
        return self.candidate is not None


def expected_utc_timestamps(day: date) -> pd.DatetimeIndex:
    """Return the exact UTC quarter-hour grid for one Amsterdam calendar day."""
    start_local = pd.Timestamp(day).tz_localize(AMSTERDAM_TIMEZONE)
    end_local = pd.Timestamp(day + timedelta(days=1)).tz_localize(
        AMSTERDAM_TIMEZONE
    )
    return pd.date_range(
        start=start_local.tz_convert("UTC"),
        end=end_local.tz_convert("UTC"),
        freq="15min",
        inclusive="left",
    )


def canonical_utc_timestamps(frame: pd.DataFrame) -> pd.Series:
    """Read a canonical or freshly fetched frame's timestamps as aware UTC."""
    if "timestamp_utc" in frame.columns:
        return pd.to_datetime(frame["timestamp_utc"], utc=True, errors="coerce")
    if "timestamp" in frame.columns:
        return pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    if "timestamp_Ams" in frame.columns:
        local = pd.to_datetime(frame["timestamp_Ams"], errors="coerce")
        return local.dt.tz_localize(
            AMSTERDAM_TIMEZONE,
            ambiguous="infer",
            nonexistent="shift_forward",
        ).dt.tz_convert("UTC")
    return pd.Series(pd.NaT, index=frame.index, dtype="datetime64[ns, UTC]")


def validate_candidate_source(
    frame: pd.DataFrame,
    day: date,
    required_columns: tuple[str, ...] | list[str],
) -> list[str]:
    """Return reasons why a source response is unsafe to apply."""
    warnings: list[str] = []
    expected = expected_utc_timestamps(day)
    timestamps = canonical_utc_timestamps(frame)

    if len(frame) != len(expected):
        warnings.append(
            f"incomplete interval count: expected {len(expected)}, received {len(frame)}"
        )
    if timestamps.isna().any():
        warnings.append("missing or invalid timestamps")
    valid_timestamps = timestamps.dropna()
    if valid_timestamps.duplicated().any():
        warnings.append("duplicate UTC timestamps")
    if set(valid_timestamps.tolist()) != set(expected.tolist()):
        warnings.append("timestamps do not exactly cover the Amsterdam calendar day")

    for column in required_columns:
        if column not in frame.columns:
            warnings.append(f"missing required source column: {column}")
            continue
        missing_count = int(frame[column].isna().sum())
        if missing_count:
            warnings.append(
                f"missing required source values: {column} ({missing_count})"
            )
    return warnings


def _audit_row(
    *,
    run_id: str,
    record_type: str,
    source: str,
    day: date,
    column: str | None = None,
    timestamp_utc=None,
    old_value=None,
    new_value=None,
    absolute_difference=None,
    relative_difference=None,
    warnings: str = "",
    published: bool = False,
    severity: str | None = None,
) -> dict[str, object]:
    if timestamp_utc is not None and not pd.isna(timestamp_utc):
        timestamp_utc = pd.Timestamp(timestamp_utc).isoformat()
    return {
        "run_id": run_id,
        "record_type": record_type,
        "severity": severity or ("warning" if warnings else "info"),
        "source": source,
        "column": column,
        "timestamp_utc": timestamp_utc,
        "day": day.isoformat(),
        "old_value": old_value,
        "new_value": new_value,
        "absolute_difference": absolute_difference,
        "relative_difference": relative_difference,
        "validation_warnings": warnings,
        "published": published,
    }


def _safe_value(value):
    return None if pd.isna(value) else value


def _values_equal(old_value, new_value) -> bool:
    if pd.isna(old_value) and pd.isna(new_value):
        return True
    if pd.isna(old_value) or pd.isna(new_value):
        return False
    return bool(old_value == new_value)


def _difference(old_value, new_value) -> tuple[float | None, float | None]:
    if pd.isna(old_value) or pd.isna(new_value):
        return None, None
    try:
        absolute = abs(float(new_value) - float(old_value))
        relative = absolute / abs(float(old_value)) if float(old_value) != 0 else None
        return absolute, relative
    except (TypeError, ValueError):
        return None, None


def _longest_equal_run(values: pd.Series) -> int:
    longest = current = 0
    sentinel = object()
    previous = sentinel
    for value in values:
        if pd.isna(value):
            previous = sentinel
            current = 0
        elif previous is not sentinel and value == previous:
            current += 1
        else:
            previous = value
            current = 1
        longest = max(longest, current)
    return longest


def price_flat_warnings(
    frame: pd.DataFrame,
    *,
    rules: ValidationRules,
) -> list[str]:
    """Warn only on long flat imbalance runs, not normal repeated intervals."""
    warnings: list[str] = []
    for column in SOURCE_COLUMNS[IMBALANCE_SOURCE]:
        if column not in frame.columns or frame[column].isna().any():
            continue
        values = pd.to_numeric(frame[column], errors="coerce")
        if values.isna().any():
            continue
        longest = _longest_equal_run(values)
        if values.nunique(dropna=True) == 1:
            warnings.append(f"unexpectedly flat price data for {column}: entire day")
        elif longest >= rules.imbalance_flat_run_intervals:
            warnings.append(
                f"unexpectedly flat price data for {column}: "
                f"{longest} consecutive 15-minute intervals"
            )
    return warnings


def _quality_warning_rows(
    frame: pd.DataFrame,
    day: date,
    *,
    run_id: str,
    rules: ValidationRules,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if {
        "delivered_volume_mwh",
        "scada_actual_energy_mwh",
    }.issubset(frame.columns):
        delivered = pd.to_numeric(frame["delivered_volume_mwh"], errors="coerce")
        scada = pd.to_numeric(frame["scada_actual_energy_mwh"], errors="coerce")

        if delivered.notna().all() and scada.notna().all():
            delivered_total = float(delivered.sum())
            scada_total = float(scada.sum())
            absolute = abs(delivered_total - scada_total)
            relative = absolute / max(
                abs(scada_total), rules.delivered_scada_relative_floor_mwh
            )
            if (
                absolute > rules.delivered_scada_absolute_mwh
                or relative > rules.delivered_scada_relative_fraction
            ):
                rows.append(
                    _audit_row(
                        run_id=run_id,
                        record_type="validation",
                        source=EVIEW_SOURCE,
                        day=day,
                        column="delivered_volume_mwh",
                        old_value=scada_total,
                        new_value=delivered_total,
                        absolute_difference=absolute,
                        relative_difference=relative,
                        warnings="daily delivered-volume versus SCADA deviation",
                    )
                )

        meaningful_zero = (
            delivered.abs().le(rules.zero_volume_tolerance_mwh)
            & scada.gt(rules.meaningful_scada_interval_mwh)
        )
        timestamps = canonical_utc_timestamps(frame)
        run_start = None
        run_length = 0
        for position, matches in enumerate(meaningful_zero.tolist() + [False]):
            if matches:
                if run_start is None:
                    run_start = position
                run_length += 1
            else:
                if run_start is not None and run_length >= rules.zero_run_intervals:
                    rows.append(
                        _audit_row(
                            run_id=run_id,
                            record_type="validation",
                            source=EVIEW_SOURCE,
                            day=day,
                            column="delivered_volume_mwh",
                            timestamp_utc=timestamps.iloc[run_start],
                            warnings=(
                                "consecutive delivered-volume zeroes while SCADA "
                                f"shows meaningful production ({run_length} intervals)"
                            ),
                        )
                    )
                run_start = None
                run_length = 0
    return rows


def reconcile_existing_day(
    day: date,
    existing: pd.DataFrame,
    refreshed_sources: Mapping[str, pd.DataFrame],
    *,
    run_id: str,
    rules: ValidationRules | None = None,
) -> DayReconciliation:
    """Build, but do not persist, a validated update for an existing partition."""
    rules = rules or ValidationRules()
    result = DayReconciliation(day=day)

    timeline_warnings = validate_candidate_source(existing, day, ())
    missing_columns = [c for c in MARKET_SOURCE_COLUMNS if c not in existing.columns]
    if missing_columns:
        timeline_warnings.append(
            f"canonical partition missing source columns: {', '.join(missing_columns)}"
        )
    if timeline_warnings:
        result.incomplete = True
        result.audit_rows.append(
            _audit_row(
                run_id=run_id,
                record_type="validation",
                source=PARTITION_SOURCE,
                day=day,
                warnings="; ".join(timeline_warnings),
                severity="error",
            )
        )
        return result

    candidate = existing.copy()
    candidate["_reconciliation_utc"] = canonical_utc_timestamps(candidate)

    for source, columns in SOURCE_COLUMNS.items():
        refreshed = refreshed_sources.get(source)
        if refreshed is None:
            result.incomplete = True
            result.audit_rows.append(
                _audit_row(
                    run_id=run_id,
                    record_type="validation",
                    source=source,
                    day=day,
                    warnings="source retrieval failed or returned no response",
                    severity="error",
                )
            )
            continue

        source_warnings = validate_candidate_source(refreshed, day, columns)
        if source_warnings:
            result.incomplete = True
            result.audit_rows.append(
                _audit_row(
                    run_id=run_id,
                    record_type="validation",
                    source=source,
                    day=day,
                    warnings="; ".join(source_warnings),
                    severity="error",
                )
            )
            continue

        refreshed = refreshed.copy()
        refreshed["_reconciliation_utc"] = canonical_utc_timestamps(refreshed)
        refreshed = refreshed.set_index("_reconciliation_utc")

        if source == IMBALANCE_SOURCE:
            for warning in price_flat_warnings(refreshed, rules=rules):
                result.audit_rows.append(
                    _audit_row(
                        run_id=run_id,
                        record_type="validation",
                        source=source,
                        day=day,
                        warnings=warning,
                    )
                )

        for row_index, timestamp_utc in candidate["_reconciliation_utc"].items():
            for column in columns:
                old_value = candidate.at[row_index, column]
                new_value = refreshed.at[timestamp_utc, column]
                if _values_equal(old_value, new_value):
                    continue
                absolute, relative = _difference(old_value, new_value)
                warning = ""
                if column.startswith("imbalance_"):
                    warning = (
                        "existing price missing"
                        if pd.isna(old_value)
                        else "price data subsequently changed"
                    )
                result.audit_rows.append(
                    _audit_row(
                        run_id=run_id,
                        record_type="change",
                        source=source,
                        day=day,
                        column=column,
                        timestamp_utc=timestamp_utc,
                        old_value=_safe_value(old_value),
                        new_value=_safe_value(new_value),
                        absolute_difference=absolute,
                        relative_difference=relative,
                        warnings=warning,
                    )
                )
                candidate.at[row_index, column] = new_value
                result.changed_columns.add(column)

    candidate = candidate.drop(columns="_reconciliation_utc")
    result.audit_rows.extend(
        _quality_warning_rows(candidate, day, run_id=run_id, rules=rules)
    )
    if result.changed_columns:
        candidate = recalculate_derived_columns(candidate)
        candidate = candidate.sort_values("timestamp_Ams").reset_index(drop=True)
        result.candidate = candidate
    return result


def build_missing_day(
    day: date,
    complete_market_day: pd.DataFrame,
    *,
    run_id: str,
    rules: ValidationRules | None = None,
) -> DayReconciliation:
    """Validate and stage a complete new market partition."""
    rules = rules or ValidationRules()
    result = DayReconciliation(day=day, new_partition=True)
    warnings = validate_candidate_source(
        complete_market_day, day, MARKET_SOURCE_COLUMNS
    )
    result.audit_rows.append(
        _audit_row(
            run_id=run_id,
            record_type="missing_partition",
            source=PARTITION_SOURCE,
            day=day,
            warnings=(
                "; ".join(warnings)
                if warnings
                else "missing calendar day; complete partition reconstructed"
            ),
            severity="error" if warnings else "warning",
        )
    )
    if warnings:
        result.incomplete = True
        return result

    candidate = recalculate_derived_columns(complete_market_day.copy())
    timestamps = canonical_utc_timestamps(candidate)
    for row_index, timestamp_utc in timestamps.items():
        for column in MARKET_SOURCE_COLUMNS:
            new_value = candidate.at[row_index, column]
            result.audit_rows.append(
                _audit_row(
                    run_id=run_id,
                    record_type="change",
                    source=COLUMN_SOURCES[column],
                    day=day,
                    column=column,
                    timestamp_utc=timestamp_utc,
                    new_value=_safe_value(new_value),
                )
            )
            result.changed_columns.add(column)

    result.audit_rows.extend(
        _quality_warning_rows(candidate, day, run_id=run_id, rules=rules)
    )
    result.candidate = candidate.sort_values("timestamp_Ams").reset_index(drop=True)
    return result


def audit_frame(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=AUDIT_COLUMNS)


def validation_warning_result(
    day: date,
    *,
    run_id: str,
    source: str,
    warning: str,
) -> DayReconciliation:
    result = DayReconciliation(day=day, incomplete=True)
    result.audit_rows.append(
        _audit_row(
            run_id=run_id,
            record_type="validation",
            source=source,
            day=day,
            warnings=warning,
            severity="error",
        )
    )
    return result
