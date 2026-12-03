# %% Imports and parameters
"""Cross-check curtailment starts in zero-nomination settlement intervals."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd


ROOT_DIR = Path(__file__).resolve().parents[3]
START_DATE = date(2026, 1, 1)
END_DATE = date(2026, 8, 16)
FULL_SETPOINT_KW = 4000.0
SETPOINT_TOLERANCE_KW = 1.0
BINDING_MARGIN_KW = 50.0
ZERO_NOMINATION_TOLERANCE_MWH = 1e-9

SCADA_DIR = ROOT_DIR / "data" / "analysis" / "curtailment_delay" / "scada_1min"
MARKET_DIR = ROOT_DIR / "data" / "daily"
RESULTS_ROOT = ROOT_DIR / "data" / "analysis" / "curtailment_delay" / "results"


# %% Loading
def days_inclusive(start_date: date, end_date: date) -> list[date]:
    return [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]


def load_market(start_date: date, end_date: date) -> pd.DataFrame:
    frames = []
    columns = [
        "timestamp",
        "timestamp_Ams",
        "nominated_volume_mwh",
        "delivered_volume_mwh",
        "imbalance_long_eur_per_mwh",
        "imbalance_short_eur_per_mwh",
        "imbalance_total_revenue",
    ]
    for day in days_inclusive(start_date, end_date):
        path = MARKET_DIR / str(day.year) / f"{day.isoformat()}.parquet"
        if not path.exists():
            raise FileNotFoundError(path)
        frames.append(pd.read_parquet(path, columns=columns))
    result = pd.concat(frames, ignore_index=True)
    result["interval_start_utc"] = pd.to_datetime(result.pop("timestamp"), utc=True)
    result["interval_start_ams"] = pd.to_datetime(result.pop("timestamp_Ams"))
    for column in columns[2:]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    return result.sort_values("interval_start_utc").reset_index(drop=True)


def load_scada(start_date: date, end_date: date) -> pd.DataFrame:
    frames = []
    for day in days_inclusive(start_date, end_date):
        path = SCADA_DIR / str(day.year) / f"{day.isoformat()}.parquet"
        if not path.exists():
            raise FileNotFoundError(path)
        frames.append(
            pd.read_parquet(path, columns=["timestamp_utc", "P", "PSet1", "AbstMaxP"])
        )
    result = pd.concat(frames, ignore_index=True)
    result["timestamp_utc"] = pd.to_datetime(result["timestamp_utc"], utc=True)
    for column in ["P", "PSet1", "AbstMaxP"]:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    return result.sort_values("timestamp_utc").reset_index(drop=True)


# %% Analysis
def identify_zero_nomination_intervals(market: pd.DataFrame) -> pd.DataFrame:
    result = market.copy()
    result["zero_nomination"] = result["nominated_volume_mwh"].notna() & result[
        "nominated_volume_mwh"
    ].abs().le(ZERO_NOMINATION_TOLERANCE_MWH)
    consecutive = result["interval_start_utc"].diff().eq(pd.Timedelta(minutes=15))
    block_start = result["zero_nomination"] & (
        ~result["zero_nomination"].shift(fill_value=False) | ~consecutive
    )
    result["zero_nomination_block_id"] = block_start.cumsum().where(
        result["zero_nomination"]
    )
    result["long_price_sign"] = np.select(
        [
            result["imbalance_long_eur_per_mwh"].lt(0),
            result["imbalance_long_eur_per_mwh"].gt(0),
        ],
        ["negative", "positive"],
        default="zero",
    )
    return result.loc[result["zero_nomination"]].copy()


def identify_curtailment_starts(scada: pd.DataFrame) -> pd.DataFrame:
    result = scada.copy()
    result["previous_PSet1"] = result["PSet1"].shift(1)
    result["previous_P"] = result["P"].shift(1)
    result["previous_AbstMaxP"] = result["AbstMaxP"].shift(1)
    contiguous = result["timestamp_utc"].diff().eq(pd.Timedelta(minutes=1))
    starts = contiguous & result["previous_PSet1"].ge(
        FULL_SETPOINT_KW - SETPOINT_TOLERANCE_KW
    ) & result["PSet1"].lt(FULL_SETPOINT_KW - SETPOINT_TOLERANCE_KW)
    result = result.loc[starts].copy()
    result["interval_start_utc"] = result["timestamp_utc"].dt.floor("15min")
    result["action_start_ams"] = result["timestamp_utc"].dt.tz_convert(
        "Europe/Amsterdam"
    )
    result["minute_offset_in_interval"] = (
        (result["timestamp_utc"] - result["interval_start_utc"])
        .dt.total_seconds()
        .div(60)
        .astype(int)
    )
    result["starts_at_interval_boundary"] = result[
        "minute_offset_in_interval"
    ].eq(0)
    result["previous_effective_cap_kw"] = np.minimum(
        result["previous_PSet1"], result["previous_AbstMaxP"]
    )
    result["new_effective_cap_kw"] = np.minimum(
        result["PSet1"], result["AbstMaxP"]
    )
    result["effective_cap_reduction"] = result["new_effective_cap_kw"].lt(
        result["previous_effective_cap_kw"] - SETPOINT_TOLERANCE_KW
    )
    result["binding_at_start"] = result["effective_cap_reduction"] & result[
        "previous_P"
    ].gt(result["new_effective_cap_kw"] + BINDING_MARGIN_KW)
    return result


def build_reports(
    market: pd.DataFrame, scada: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    zero_intervals = identify_zero_nomination_intervals(market)
    starts = identify_curtailment_starts(scada)
    market_columns = [
        "interval_start_utc",
        "interval_start_ams",
        "zero_nomination_block_id",
        "nominated_volume_mwh",
        "delivered_volume_mwh",
        "imbalance_long_eur_per_mwh",
        "imbalance_short_eur_per_mwh",
        "imbalance_total_revenue",
        "long_price_sign",
    ]
    actions = starts.merge(zero_intervals[market_columns], on="interval_start_utc")
    actions["long_revenue_from_delivered_volume_eur"] = (
        actions["delivered_volume_mwh"].clip(lower=0)
        * actions["imbalance_long_eur_per_mwh"]
    )

    action_counts = (
        actions.groupby("interval_start_utc", as_index=False)
        .agg(
            curtailment_action_count=("timestamp_utc", "size"),
            first_action_start_utc=("timestamp_utc", "min"),
            first_action_minute_offset=("minute_offset_in_interval", "min"),
            binding_action_count=("binding_at_start", "sum"),
        )
    )
    zero_intervals = zero_intervals.merge(
        action_counts, on="interval_start_utc", how="left"
    )
    for column in ["curtailment_action_count", "binding_action_count"]:
        zero_intervals[column] = zero_intervals[column].fillna(0).astype(int)

    blocks = (
        zero_intervals.groupby("zero_nomination_block_id", as_index=False)
        .agg(
            block_start_utc=("interval_start_utc", "min"),
            block_start_ams=("interval_start_ams", "min"),
            last_interval_start_utc=("interval_start_utc", "max"),
            interval_count=("interval_start_utc", "size"),
            delivered_volume_mwh=("delivered_volume_mwh", "sum"),
            negative_price_intervals=(
                "long_price_sign",
                lambda x: int(x.eq("negative").sum()),
            ),
            zero_price_intervals=(
                "long_price_sign",
                lambda x: int(x.eq("zero").sum()),
            ),
            positive_price_intervals=(
                "long_price_sign",
                lambda x: int(x.eq("positive").sum()),
            ),
            mean_long_price_eur_per_mwh=("imbalance_long_eur_per_mwh", "mean"),
            min_long_price_eur_per_mwh=("imbalance_long_eur_per_mwh", "min"),
            max_long_price_eur_per_mwh=("imbalance_long_eur_per_mwh", "max"),
            curtailment_action_count=("curtailment_action_count", "sum"),
            binding_action_count=("binding_action_count", "sum"),
        )
    )
    blocks["block_end_utc"] = blocks["last_interval_start_utc"] + pd.Timedelta(
        minutes=15
    )
    block_start_scada = scada[
        ["timestamp_utc", "P", "PSet1", "AbstMaxP"]
    ].rename(
        columns={
            "timestamp_utc": "block_start_utc",
            "P": "power_at_block_start_kw",
            "PSet1": "setpoint_at_block_start_kw",
            "AbstMaxP": "available_power_at_block_start_kw",
        }
    )
    blocks = blocks.merge(block_start_scada, on="block_start_utc", how="left")
    blocks["curtailment_active_at_block_start"] = blocks[
        "setpoint_at_block_start_kw"
    ].lt(FULL_SETPOINT_KW - SETPOINT_TOLERANCE_KW)
    first_actions = (
        actions.groupby("zero_nomination_block_id", as_index=False)
        .agg(first_action_start_utc=("timestamp_utc", "min"))
    )
    blocks = blocks.merge(first_actions, on="zero_nomination_block_id", how="left")
    blocks["first_action_offset_from_block_start_minutes"] = (
        blocks["first_action_start_utc"] - blocks["block_start_utc"]
    ).dt.total_seconds().div(60)
    blocks["first_action_at_block_start"] = blocks[
        "first_action_offset_from_block_start_minutes"
    ].eq(0)

    price_counts = zero_intervals["long_price_sign"].value_counts()
    action_price_counts = actions["long_price_sign"].value_counts()
    binding_price_counts = actions.loc[
        actions["binding_at_start"], "long_price_sign"
    ].value_counts()
    summary = pd.DataFrame(
        [
            {"metric": "zero_nomination_intervals", "value": len(zero_intervals)},
            {"metric": "zero_nomination_blocks", "value": len(blocks)},
            {"metric": "curtailment_actions_in_zero_intervals", "value": len(actions)},
            {
                "metric": "actions_at_interval_boundary",
                "value": int(actions["starts_at_interval_boundary"].sum()),
            },
            {
                "metric": "binding_actions_in_zero_intervals",
                "value": int(actions["binding_at_start"].sum()),
            },
            {
                "metric": "blocks_with_curtailment_action",
                "value": int(blocks["curtailment_action_count"].gt(0).sum()),
            },
            {
                "metric": "blocks_with_curtailment_active_at_start",
                "value": int(blocks["curtailment_active_at_block_start"].sum()),
            },
            {
                "metric": "blocks_with_first_action_at_block_start",
                "value": int(blocks["first_action_at_block_start"].sum()),
            },
            {
                "metric": "zero_intervals_negative_long_price",
                "value": int(price_counts.get("negative", 0)),
            },
            {
                "metric": "zero_intervals_zero_long_price",
                "value": int(price_counts.get("zero", 0)),
            },
            {
                "metric": "zero_intervals_positive_long_price",
                "value": int(price_counts.get("positive", 0)),
            },
            {
                "metric": "action_intervals_negative_long_price",
                "value": int(action_price_counts.get("negative", 0)),
            },
            {
                "metric": "action_intervals_positive_long_price",
                "value": int(action_price_counts.get("positive", 0)),
            },
            {
                "metric": "binding_action_intervals_negative_long_price",
                "value": int(binding_price_counts.get("negative", 0)),
            },
            {
                "metric": "binding_action_intervals_positive_long_price",
                "value": int(binding_price_counts.get("positive", 0)),
            },
        ]
    )
    return summary, actions, zero_intervals, blocks


# %% Run and retain reports for Spyder
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=date.fromisoformat, default=START_DATE)
    parser.add_argument("--end", type=date.fromisoformat, default=END_DATE)
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    market = load_market(arguments.start, arguments.end)
    scada = load_scada(arguments.start, arguments.end)
    summary, actions, zero_intervals, zero_blocks = build_reports(market, scada)

    output_dir = RESULTS_ROOT / (
        f"{arguments.start.isoformat()}_to_{arguments.end.isoformat()}"
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    summary.to_csv(output_dir / "zero_nomination_summary.csv", index=False)
    actions.to_csv(
        output_dir / "zero_nomination_curtailment_actions.csv", index=False
    )
    zero_intervals.to_csv(output_dir / "zero_nomination_intervals.csv", index=False)
    zero_blocks.to_csv(output_dir / "zero_nomination_blocks.csv", index=False)

    print(summary.to_string(index=False))
    print(f"\nResults: {output_dir}")
