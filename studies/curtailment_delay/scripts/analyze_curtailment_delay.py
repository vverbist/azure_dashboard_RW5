# %% Imports and interactive parameters
"""Estimate the imbalance-revenue effect of receiving setpoints earlier.

This is a local, standalone analysis. It does not import or call the web app and
does not use Azure Blob Storage. Run it as a normal Python file or one cell at a
time in Spyder. After a complete run, the result DataFrames remain available in
the Variable Explorer as module-level variables.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd


ROOT_DIR = Path(__file__).resolve().parents[3]

# Edit these values for an interactive Spyder run.
START_DATE = date(2026, 1, 1)
END_DATE = date(2026, 8, 16)  # inclusive; latest complete local market day
START_DELAY_MINUTES = [0, 1, 2, 3, 4, 5, 6]
END_DELAY_MINUTES = 0
SETPOINT_TOLERANCE_KW = 1.0

SCADA_DIR = ROOT_DIR / "data" / "analysis" / "curtailment_delay" / "scada_1min"
MARKET_DIR = ROOT_DIR / "data" / "daily"
RESULTS_ROOT = ROOT_DIR / "data" / "analysis" / "curtailment_delay" / "results"
SCADA_COLUMNS = ["timestamp_utc", "P", "PSet1", "AbstMaxP"]
MARKET_COLUMNS = [
    "timestamp",
    "nominated_volume_mwh",
    "delivered_volume_mwh",
    "imbalance_long_eur_per_mwh",
    "imbalance_short_eur_per_mwh",
    "imbalance_total_revenue",
]


@dataclass
class AnalysisResults:
    summary: pd.DataFrame
    daily_results: pd.DataFrame
    interval_results: pd.DataFrame
    minute_results: pd.DataFrame
    setpoint_changes: pd.DataFrame
    data_quality: pd.DataFrame
    output_dir: Path | None


# %% Data loading and validation
def days_inclusive(start_date: date, end_date: date) -> list[date]:
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    return [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]


def _load_daily_files(
    base_dir: Path,
    dates: list[date],
    columns: list[str],
    file_for_day,
    label: str,
) -> pd.DataFrame:
    files = [file_for_day(base_dir, day) for day in dates]
    missing = [file for file in files if not file.exists()]
    if missing:
        listed = "\n".join(f"  - {file}" for file in missing)
        raise FileNotFoundError(f"Missing {label} files:\n{listed}")
    frames = [pd.read_parquet(file, columns=columns) for file in files]
    return pd.concat(frames, ignore_index=True)


def load_scada(start_date: date, end_date: date, scada_dir: Path) -> pd.DataFrame:
    dates = days_inclusive(start_date, end_date)
    frame = _load_daily_files(
        scada_dir,
        dates,
        SCADA_COLUMNS,
        lambda base, day: base / str(day.year) / f"{day.isoformat()}.parquet",
        "one-minute SCADA",
    )
    frame["timestamp_utc"] = pd.to_datetime(
        frame["timestamp_utc"], utc=True, errors="coerce"
    )
    for column in SCADA_COLUMNS[1:]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return (
        frame.dropna(subset=["timestamp_utc"])
        .sort_values("timestamp_utc")
        .drop_duplicates("timestamp_utc", keep="last")
        .reset_index(drop=True)
    )


def load_market(start_date: date, end_date: date, market_dir: Path) -> pd.DataFrame:
    dates = days_inclusive(start_date, end_date)
    frame = _load_daily_files(
        market_dir,
        dates,
        MARKET_COLUMNS,
        lambda base, day: base / str(day.year) / f"{day.isoformat()}.parquet",
        "15-minute market",
    )
    frame["timestamp_utc"] = pd.to_datetime(frame.pop("timestamp"), utc=True)
    for column in MARKET_COLUMNS[1:]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return (
        frame.sort_values("timestamp_utc")
        .drop_duplicates("timestamp_utc", keep="last")
        .reset_index(drop=True)
    )


def build_data_quality(scada: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    for name, frame, columns in [
        ("SCADA 1-minute", scada, SCADA_COLUMNS[1:]),
        ("Market 15-minute", market, MARKET_COLUMNS[1:]),
    ]:
        for column in columns:
            rows.append(
                {
                    "dataset": name,
                    "column": column,
                    "rows": len(frame),
                    "missing_rows": int(frame[column].isna().sum()),
                    "coverage_pct": float(frame[column].notna().mean() * 100),
                }
            )
    return pd.DataFrame(rows)


# %% Counterfactual power model
def add_counterfactual_power(
    scada: pd.DataFrame,
    start_delay_minutes: int,
    end_delay_minutes: int = END_DELAY_MINUTES,
    *,
    setpoint_tolerance_kw: float = SETPOINT_TOLERANCE_KW,
) -> pd.DataFrame:
    """Apply starts and ends of curtailment with independent delays.

    A future reduction is applied ``start_delay_minutes`` earlier. A future
    release is applied ``end_delay_minutes`` earlier; setting this to zero keeps
    releases at their observed time. Earlier reductions cap observed power.
    Earlier releases can raise the estimate to the lower of the new setpoint and
    AbstMaxP. Exact UTC lookups ensure gaps are never silently bridged.
    """
    if start_delay_minutes < 0 or end_delay_minutes < 0:
        raise ValueError("start and end delays cannot be negative")

    result = scada.copy()
    lookup = result.set_index("timestamp_utc")["PSet1"]
    future_start_timestamps = result["timestamp_utc"] + pd.Timedelta(
        minutes=start_delay_minutes
    )
    future_end_timestamps = result["timestamp_utc"] + pd.Timedelta(
        minutes=end_delay_minutes
    )
    result["future_start_setpoint_kw"] = lookup.reindex(
        pd.DatetimeIndex(future_start_timestamps)
    ).to_numpy()
    result["future_end_setpoint_kw"] = lookup.reindex(
        pd.DatetimeIndex(future_end_timestamps)
    ).to_numpy()
    result["start_delay_minutes"] = start_delay_minutes
    result["end_delay_minutes"] = end_delay_minutes

    core_valid = result[["P", "PSet1", "AbstMaxP"]].notna().all(axis=1)
    lookup_valid = pd.Series(True, index=result.index)
    if start_delay_minutes > 0:
        lookup_valid &= result["future_start_setpoint_kw"].notna()
    if end_delay_minutes > 0:
        lookup_valid &= result["future_end_setpoint_kw"].notna()
    reduction = (
        result["future_start_setpoint_kw"].notna()
        & result["future_start_setpoint_kw"].lt(
            result["PSet1"] - setpoint_tolerance_kw
        )
    )
    release = (
        result["future_end_setpoint_kw"].notna()
        & result["future_end_setpoint_kw"].gt(
            result["PSet1"] + setpoint_tolerance_kw
        )
    )
    ambiguous = reduction & release
    result["counterfactual_setpoint_kw"] = result["PSet1"]
    result.loc[reduction & ~ambiguous, "counterfactual_setpoint_kw"] = result.loc[
        reduction & ~ambiguous, "future_start_setpoint_kw"
    ]
    result.loc[release & ~ambiguous, "counterfactual_setpoint_kw"] = result.loc[
        release & ~ambiguous, "future_end_setpoint_kw"
    ]
    result.loc[~lookup_valid, "counterfactual_setpoint_kw"] = np.nan
    result["valid_counterfactual"] = core_valid & lookup_valid & ~ambiguous
    result["observed_effective_cap_kw"] = np.minimum(
        result["PSet1"], result["AbstMaxP"]
    )
    result["counterfactual_effective_cap_kw"] = np.minimum(
        result["counterfactual_setpoint_kw"], result["AbstMaxP"]
    )
    cap_change = (
        result["counterfactual_effective_cap_kw"]
        - result["observed_effective_cap_kw"]
    )
    effective_reduction = reduction & cap_change.lt(-setpoint_tolerance_kw)
    effective_release = release & cap_change.gt(setpoint_tolerance_kw)
    result["shifted_setpoint_active"] = result["valid_counterfactual"] & (
        effective_reduction | effective_release
    )
    result["shift_direction"] = np.select(
        [ambiguous, effective_reduction, effective_release],
        ["ambiguous", "earlier_reduction", "earlier_release"],
        default="unchanged",
    )

    result["counterfactual_power_kw"] = result["P"]
    active_reduction = result["valid_counterfactual"] & effective_reduction
    active_release = result["valid_counterfactual"] & effective_release
    result.loc[active_reduction, "counterfactual_power_kw"] = np.minimum(
        result.loc[active_reduction, "P"],
        result.loc[active_reduction, "counterfactual_effective_cap_kw"],
    )
    result.loc[active_release, "counterfactual_power_kw"] = np.maximum(
        result.loc[active_release, "P"],
        result.loc[active_release, "counterfactual_effective_cap_kw"],
    )
    result.loc[~result["valid_counterfactual"], "counterfactual_power_kw"] = np.nan
    result["power_delta_kw"] = result["counterfactual_power_kw"] - result["P"]
    result["energy_delta_mwh"] = result["power_delta_kw"] / 60.0 / 1000.0
    result["interval_start_utc"] = result["timestamp_utc"].dt.floor("15min")
    return result


def find_setpoint_changes(
    scada: pd.DataFrame,
    *,
    setpoint_tolerance_kw: float = SETPOINT_TOLERANCE_KW,
) -> pd.DataFrame:
    changes = scada[["timestamp_utc", "PSet1", "P", "AbstMaxP"]].copy()
    changes["previous_setpoint_kw"] = changes["PSet1"].shift(1)
    changes["setpoint_change_kw"] = changes["PSet1"] - changes[
        "previous_setpoint_kw"
    ]
    changes = changes.loc[
        changes["setpoint_change_kw"].abs().gt(setpoint_tolerance_kw)
    ].copy()
    changes["change_direction"] = np.where(
        changes["setpoint_change_kw"].lt(0), "reduction", "release"
    )
    return changes.reset_index(drop=True)


# %% Imbalance-settlement model
def calculate_imbalance_revenue(
    delivered_mwh: pd.Series,
    nominated_mwh: pd.Series,
    long_price: pd.Series,
    short_price: pd.Series,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    imbalance_mwh = delivered_mwh - nominated_mwh
    long_volume_mwh = imbalance_mwh.clip(lower=0)
    short_volume_mwh = (-imbalance_mwh).clip(lower=0)
    revenue = long_volume_mwh * long_price - short_volume_mwh * short_price
    return imbalance_mwh, long_volume_mwh, revenue


def build_interval_results(
    minute_results: pd.DataFrame,
    market: pd.DataFrame,
) -> pd.DataFrame:
    start_delay_minutes = int(minute_results["start_delay_minutes"].iloc[0])
    end_delay_minutes = int(minute_results["end_delay_minutes"].iloc[0])
    minute_aggregation = (
        minute_results.groupby("interval_start_utc", as_index=False)
        .agg(
            scada_energy_delta_mwh=("energy_delta_mwh", lambda x: x.sum(min_count=1)),
            valid_scada_minutes=("valid_counterfactual", "sum"),
            shifted_setpoint_minutes=("shifted_setpoint_active", "sum"),
            earlier_reduction_minutes=(
                "shift_direction",
                lambda x: int((x == "earlier_reduction").sum()),
            ),
            earlier_release_minutes=(
                "shift_direction",
                lambda x: int((x == "earlier_release").sum()),
            ),
        )
        .rename(columns={"interval_start_utc": "timestamp_utc"})
    )
    result = market.merge(minute_aggregation, on="timestamp_utc", how="left")
    result["start_delay_minutes"] = start_delay_minutes
    result["end_delay_minutes"] = end_delay_minutes
    result["counterfactual_delivered_volume_mwh"] = (
        result["delivered_volume_mwh"] + result["scada_energy_delta_mwh"]
    )

    (
        result["baseline_imbalance_volume_mwh"],
        result["baseline_long_volume_mwh"],
        result["baseline_imbalance_revenue"],
    ) = calculate_imbalance_revenue(
        result["delivered_volume_mwh"],
        result["nominated_volume_mwh"],
        result["imbalance_long_eur_per_mwh"],
        result["imbalance_short_eur_per_mwh"],
    )
    (
        result["counterfactual_imbalance_volume_mwh"],
        result["counterfactual_long_volume_mwh"],
        result["counterfactual_imbalance_revenue"],
    ) = calculate_imbalance_revenue(
        result["counterfactual_delivered_volume_mwh"],
        result["nominated_volume_mwh"],
        result["imbalance_long_eur_per_mwh"],
        result["imbalance_short_eur_per_mwh"],
    )
    result["revenue_delta_eur"] = (
        result["counterfactual_imbalance_revenue"]
        - result["baseline_imbalance_revenue"]
    )
    result["baseline_revenue_check_difference_eur"] = (
        result["baseline_imbalance_revenue"]
        - result["imbalance_total_revenue"]
    )
    return result


def summarize_delay(
    minute_results: pd.DataFrame,
    interval_results: pd.DataFrame,
) -> dict[str, object]:
    active = minute_results["shifted_setpoint_active"]
    valid_revenue = interval_results["revenue_delta_eur"].notna()
    return {
        "start_delay_minutes": int(
            minute_results["start_delay_minutes"].iloc[0]
        ),
        "end_delay_minutes": int(minute_results["end_delay_minutes"].iloc[0]),
        "scada_rows": len(minute_results),
        "valid_scada_rows": int(minute_results["valid_counterfactual"].sum()),
        "shifted_setpoint_minutes": int(active.sum()),
        "earlier_reduction_minutes": int(
            (minute_results["shift_direction"] == "earlier_reduction").sum()
        ),
        "earlier_release_minutes": int(
            (minute_results["shift_direction"] == "earlier_release").sum()
        ),
        "energy_delta_mwh": minute_results["energy_delta_mwh"].sum(min_count=1),
        "intervals_with_revenue": int(valid_revenue.sum()),
        "baseline_imbalance_revenue_eur": interval_results.loc[
            valid_revenue, "baseline_imbalance_revenue"
        ].sum(min_count=1),
        "counterfactual_imbalance_revenue_eur": interval_results.loc[
            valid_revenue, "counterfactual_imbalance_revenue"
        ].sum(min_count=1),
        "estimated_revenue_delta_eur": interval_results.loc[
            valid_revenue, "revenue_delta_eur"
        ].sum(min_count=1),
    }


def build_daily_results(interval_results: pd.DataFrame) -> pd.DataFrame:
    result = interval_results.copy()
    result["date_ams"] = result["timestamp_utc"].dt.tz_convert(
        "Europe/Amsterdam"
    ).dt.date
    return (
        result.groupby(
            ["start_delay_minutes", "end_delay_minutes", "date_ams"],
            as_index=False,
        )
        .agg(
            energy_delta_mwh=(
                "scada_energy_delta_mwh",
                lambda x: x.sum(min_count=1),
            ),
            estimated_revenue_delta_eur=(
                "revenue_delta_eur",
                lambda x: x.sum(min_count=1),
            ),
            affected_intervals=(
                "shifted_setpoint_minutes",
                lambda x: int(x.gt(0).sum()),
            ),
            favorable_intervals=(
                "revenue_delta_eur",
                lambda x: int(x.gt(0).sum()),
            ),
            adverse_intervals=(
                "revenue_delta_eur",
                lambda x: int(x.lt(0).sum()),
            ),
        )
    )


# %% Orchestration and outputs
def run_analysis(
    start_date: date = START_DATE,
    end_date: date = END_DATE,
    start_delays: list[int] | tuple[int, ...] = tuple(START_DELAY_MINUTES),
    end_delay_minutes: int = END_DELAY_MINUTES,
    *,
    scada_dir: Path = SCADA_DIR,
    market_dir: Path = MARKET_DIR,
    results_root: Path = RESULTS_ROOT,
    write_outputs: bool = True,
    setpoint_tolerance_kw: float = SETPOINT_TOLERANCE_KW,
) -> AnalysisResults:
    if not start_delays:
        raise ValueError("At least one start delay is required")
    normalized_start_delays = sorted({int(delay) for delay in start_delays})
    if normalized_start_delays[0] < 0 or end_delay_minutes < 0:
        raise ValueError("Start and end delays cannot be negative")

    scada = load_scada(start_date, end_date, scada_dir)
    market = load_market(start_date, end_date, market_dir)
    data_quality = build_data_quality(scada, market)
    setpoint_changes = find_setpoint_changes(
        scada, setpoint_tolerance_kw=setpoint_tolerance_kw
    )

    minute_frames: list[pd.DataFrame] = []
    interval_frames: list[pd.DataFrame] = []
    summary_rows: list[dict[str, object]] = []
    for start_delay in normalized_start_delays:
        minute_frame = add_counterfactual_power(
            scada,
            start_delay,
            end_delay_minutes,
            setpoint_tolerance_kw=setpoint_tolerance_kw,
        )
        interval_frame = build_interval_results(minute_frame, market)
        minute_frames.append(minute_frame)
        interval_frames.append(interval_frame)
        summary_rows.append(summarize_delay(minute_frame, interval_frame))

    summary = pd.DataFrame(summary_rows)
    minute_results = pd.concat(minute_frames, ignore_index=True)
    interval_results = pd.concat(interval_frames, ignore_index=True)
    daily_results = build_daily_results(interval_results)
    output_dir: Path | None = None

    if write_outputs:
        output_dir = results_root / (
            f"{start_date.isoformat()}_to_{end_date.isoformat()}"
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        summary.to_csv(output_dir / "summary.csv", index=False)
        daily_results.to_csv(output_dir / "daily_results.csv", index=False)
        interval_results.to_csv(output_dir / "interval_results.csv", index=False)
        interval_results.to_parquet(
            output_dir / "interval_results.parquet", index=False
        )
        minute_results.to_parquet(output_dir / "minute_results.parquet", index=False)
        setpoint_changes.to_csv(output_dir / "setpoint_changes.csv", index=False)
        data_quality.to_csv(output_dir / "data_quality.csv", index=False)

    return AnalysisResults(
        summary=summary,
        daily_results=daily_results,
        interval_results=interval_results,
        minute_results=minute_results,
        setpoint_changes=setpoint_changes,
        data_quality=data_quality,
        output_dir=output_dir,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyse imbalance revenue with earlier curtailment setpoints."
    )
    parser.add_argument("--start", type=date.fromisoformat, default=START_DATE)
    parser.add_argument(
        "--end", type=date.fromisoformat, default=END_DATE, help="Inclusive end date."
    )
    parser.add_argument(
        "--start-delay",
        type=int,
        nargs="+",
        default=START_DELAY_MINUTES,
        help="One or more curtailment-start delay scenarios in whole minutes.",
    )
    parser.add_argument(
        "--end-delay",
        type=int,
        default=END_DELAY_MINUTES,
        help="Curtailment-end delay in minutes; zero means releases are on time.",
    )
    parser.add_argument(
        "--setpoint-tolerance-kw", type=float, default=SETPOINT_TOLERANCE_KW
    )
    parser.add_argument("--no-write", action="store_true")
    return parser.parse_args()


# %% Run and retain these DataFrames in Spyder's Variable Explorer
if __name__ == "__main__":
    arguments = parse_args()
    analysis = run_analysis(
        arguments.start,
        arguments.end,
        arguments.start_delay,
        arguments.end_delay,
        write_outputs=not arguments.no_write,
        setpoint_tolerance_kw=arguments.setpoint_tolerance_kw,
    )
    summary = analysis.summary
    daily_results = analysis.daily_results
    interval_results = analysis.interval_results
    minute_results = analysis.minute_results
    setpoint_changes = analysis.setpoint_changes
    data_quality = analysis.data_quality

    print("\nCurtailment-delay scenarios")
    print(summary.to_string(index=False))
    print(f"\nDetected setpoint changes: {len(setpoint_changes):,}")
    if analysis.output_dir:
        print(f"Results: {analysis.output_dir}")
