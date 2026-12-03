# %% Imports and default test period
"""Fetch a small, local one-minute SCADA cache for curtailment-delay analysis.

The script queries only P, PSet1, and AbstMaxP. It writes daily Parquet files
under data/analysis and never reads from or writes to Azure Blob Storage.

The command-line ``--end`` date is inclusive. In Spyder, edit the constants in
the first cell and run the file.
"""

from __future__ import annotations

import argparse
import os
import warnings
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import load_dotenv
from influxdb_client import InfluxDBClient
from influxdb_client.client.warnings import MissingPivotFunction


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_START_DATE = date(2026, 1, 1)
DEFAULT_END_DATE = date(2026, 8, 16)
DEFAULT_OUTPUT_DIR = (
    ROOT_DIR / "data" / "analysis" / "curtailment_delay" / "scada_1min"
)

SCADA_SIGNALS = ["P", "PSet1", "AbstMaxP"]
INFLUX_FIELD = "value"
INFLUX_TIMEOUT = (10_000, 300_000)
AMSTERDAM = ZoneInfo("Europe/Amsterdam")
UTC = ZoneInfo("UTC")


# %% Retrieval helpers
def local_day_bounds_utc(day: date) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Return UTC bounds for an Amsterdam calendar day."""
    start_local = datetime.combine(day, time.min, tzinfo=AMSTERDAM)
    end_local = datetime.combine(day + timedelta(days=1), time.min, tzinfo=AMSTERDAM)
    return pd.Timestamp(start_local.astimezone(UTC)), pd.Timestamp(
        end_local.astimezone(UTC)
    )


def expected_minute_timestamps(day: date) -> pd.DatetimeIndex:
    start_utc, end_utc = local_day_bounds_utc(day)
    return pd.date_range(start_utc, end_utc, freq="1min", inclusive="left")


def output_file(output_dir: Path, day: date) -> Path:
    return output_dir / str(day.year) / f"{day.isoformat()}.parquet"


def validate_day(frame: pd.DataFrame, day: date) -> list[str]:
    problems: list[str] = []
    required = ["timestamp_utc", *SCADA_SIGNALS]
    missing = [column for column in required if column not in frame.columns]
    if missing:
        return [f"missing columns: {missing}"]

    timestamps = pd.to_datetime(frame["timestamp_utc"], utc=True, errors="coerce")
    expected = expected_minute_timestamps(day)
    if timestamps.isna().any():
        problems.append("invalid timestamps")
    if timestamps.duplicated().any():
        problems.append("duplicate timestamps")
    if len(timestamps) != len(expected):
        problems.append(f"expected {len(expected)} rows, found {len(timestamps)}")
    elif not timestamps.reset_index(drop=True).equals(
        pd.Series(expected, name="timestamp_utc")
    ):
        problems.append("timestamps do not match the expected Amsterdam day")
    if frame[SCADA_SIGNALS].isna().all(axis=None):
        problems.append("all SCADA values are missing")
    return problems


def _required_influx_settings() -> dict[str, str]:
    load_dotenv(ROOT_DIR / ".env")
    env_names = {
        "url": "IDB_URL",
        "token": "IDB_TOKEN",
        "org": "IDB_ORG",
        "bucket": "IDB_BUCKET",
    }
    settings = {name: os.getenv(env_name) for name, env_name in env_names.items()}
    missing = [env_names[name] for name, value in settings.items() if not value]
    if missing:
        raise ValueError(f"Missing InfluxDB settings: {', '.join(missing)}")
    return settings  # type: ignore[return-value]


def fetch_day(client: InfluxDBClient, bucket: str, day: date) -> pd.DataFrame:
    """Query three turbine signals as one-minute means for one local day."""
    start_utc, end_utc = local_day_bounds_utc(day)
    start_iso = start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    end_iso = end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    measurement_filter = " or ".join(
        f'r["_measurement"] == "{signal}"' for signal in SCADA_SIGNALS
    )
    query = f'''
from(bucket: "{bucket}")
  |> range(start: time(v: "{start_iso}"), stop: time(v: "{end_iso}"))
  |> filter(fn: (r) => {measurement_filter})
  |> filter(fn: (r) => r["_field"] == "{INFLUX_FIELD}")
  |> aggregateWindow(every: 1m, fn: mean, createEmpty: false, timeSrc: "_start")
  |> keep(columns: ["_time", "_measurement", "_value"])
  |> sort(columns: ["_time"])
'''

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", MissingPivotFunction)
        result = client.query_api().query_data_frame(query)

    if isinstance(result, list):
        result = pd.concat(result, ignore_index=True) if result else pd.DataFrame()

    timeline = pd.DataFrame({"timestamp_utc": expected_minute_timestamps(day)})
    if result.empty:
        for signal in SCADA_SIGNALS:
            timeline[signal] = float("nan")
        return timeline

    result["_time"] = pd.to_datetime(result["_time"], utc=True, errors="coerce")
    result["_value"] = pd.to_numeric(result["_value"], errors="coerce")
    wide = (
        result.pivot_table(
            index="_time",
            columns="_measurement",
            values="_value",
            aggfunc="last",
        )
        .reindex(columns=SCADA_SIGNALS)
        .reset_index()
        .rename(columns={"_time": "timestamp_utc"})
    )
    return timeline.merge(wide, on="timestamp_utc", how="left")


def atomic_write_parquet(frame: pd.DataFrame, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.tmp")
    try:
        frame.to_parquet(temporary, index=False)
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()


def fetch_period(
    start_date: date,
    end_date: date,
    *,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    refresh: bool = False,
) -> list[Path]:
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")

    settings = _required_influx_settings()
    saved: list[Path] = []
    days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]

    with InfluxDBClient(
        url=settings["url"],
        token=settings["token"],
        org=settings["org"],
        timeout=INFLUX_TIMEOUT,
    ) as client:
        for day in days:
            destination = output_file(output_dir, day)
            if destination.exists() and not refresh:
                existing = pd.read_parquet(destination)
                problems = validate_day(existing, day)
                if not problems:
                    print(f"Cached: {day} ({len(existing):,} rows)")
                    saved.append(destination)
                    continue
                print(f"Refreshing invalid cache for {day}: {'; '.join(problems)}")

            print(f"Fetching: {day}")
            frame = fetch_day(client, settings["bucket"], day)
            problems = validate_day(frame, day)
            if problems:
                raise ValueError(f"Invalid SCADA result for {day}: {'; '.join(problems)}")
            atomic_write_parquet(frame, destination)
            coverage = frame[SCADA_SIGNALS].notna().mean().mul(100)
            print(
                "Saved: "
                f"{destination} ({len(frame):,} rows; "
                + ", ".join(f"{name} {value:.1f}%" for name, value in coverage.items())
                + ")"
            )
            saved.append(destination)
    return saved


# %% Command-line and Spyder entry point
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch local one-minute SCADA data for curtailment-delay analysis."
    )
    parser.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START_DATE)
    parser.add_argument(
        "--end",
        type=date.fromisoformat,
        default=DEFAULT_END_DATE,
        help="Inclusive end date.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--refresh", action="store_true")
    return parser.parse_args()


if __name__ == "__main__":
    arguments = parse_args()
    fetched_files = fetch_period(
        arguments.start,
        arguments.end,
        output_dir=arguments.output_dir,
        refresh=arguments.refresh,
    )
    print(f"Ready: {len(fetched_files)} daily SCADA files")
