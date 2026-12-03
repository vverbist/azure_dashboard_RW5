from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

STUDY_SCRIPTS_DIR = SCRIPTS_DIR.parent / "studies" / "curtailment_delay" / "scripts"
if str(STUDY_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(STUDY_SCRIPTS_DIR))

import analyze_curtailment_delay as analysis  # noqa: E402
import fetch_scada_1min as fetcher  # noqa: E402


def test_expected_minute_timestamps_follow_amsterdam_dst():
    assert len(fetcher.expected_minute_timestamps(pd.Timestamp("2026-03-29").date())) == 1380
    assert len(fetcher.expected_minute_timestamps(pd.Timestamp("2026-07-01").date())) == 1440
    assert len(fetcher.expected_minute_timestamps(pd.Timestamp("2026-10-25").date())) == 1500


def test_earlier_reduction_caps_only_power_above_new_setpoint():
    timestamps = pd.date_range("2026-04-21T00:00:00Z", periods=8, freq="1min")
    frame = pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "P": [3000.0, 1500.0, 3000.0, 3000.0, 2000.0, 2000.0, 2000.0, 2000.0],
            "PSet1": [4000.0, 4000.0, 4000.0, 4000.0, 2000.0, 2000.0, 2000.0, 2000.0],
            "AbstMaxP": [3500.0] * 8,
        }
    )

    result = analysis.add_counterfactual_power(frame, start_delay_minutes=2)

    assert result.loc[2, "counterfactual_setpoint_kw"] == 2000.0
    assert result.loc[2, "counterfactual_power_kw"] == 2000.0
    assert result.loc[2, "energy_delta_mwh"] == pytest.approx(-1.0 / 60.0)
    assert result.loc[1, "counterfactual_power_kw"] == 1500.0
    assert result.loc[1, "shift_direction"] == "unchanged"


def test_on_time_release_is_not_shifted_when_end_delay_is_zero():
    timestamps = pd.date_range("2026-04-21T00:00:00Z", periods=6, freq="1min")
    frame = pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "P": [1000.0] * 6,
            "PSet1": [1000.0, 1000.0, 1000.0, 4000.0, 4000.0, 4000.0],
            "AbstMaxP": [2500.0] * 6,
        }
    )

    result = analysis.add_counterfactual_power(
        frame, start_delay_minutes=2, end_delay_minutes=0
    )

    assert result.loc[1, "shift_direction"] == "unchanged"
    assert result.loc[1, "counterfactual_power_kw"] == 1000.0
    assert result.loc[1, "power_delta_kw"] == 0.0


def test_nonzero_end_delay_can_model_an_earlier_release():
    timestamps = pd.date_range("2026-04-21T00:00:00Z", periods=6, freq="1min")
    frame = pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "P": [1000.0] * 6,
            "PSet1": [1000.0, 1000.0, 1000.0, 4000.0, 4000.0, 4000.0],
            "AbstMaxP": [2500.0] * 6,
        }
    )

    result = analysis.add_counterfactual_power(
        frame, start_delay_minutes=0, end_delay_minutes=2
    )

    assert result.loc[1, "shift_direction"] == "earlier_release"
    assert result.loc[1, "counterfactual_power_kw"] == 2500.0
    assert result.loc[1, "power_delta_kw"] == 1500.0


def test_future_setpoint_lookup_does_not_bridge_timestamp_gap():
    timestamps = pd.to_datetime(
        ["2026-04-21T00:00:00Z", "2026-04-21T00:01:00Z", "2026-04-21T00:03:00Z"]
    )
    frame = pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "P": [1000.0] * 3,
            "PSet1": [4000.0, 4000.0, 2000.0],
            "AbstMaxP": [3000.0] * 3,
        }
    )

    result = analysis.add_counterfactual_power(frame, start_delay_minutes=1)

    assert pd.isna(result.loc[1, "counterfactual_setpoint_kw"])
    assert not bool(result.loc[1, "valid_counterfactual"])


def test_revenue_recalculation_handles_imbalance_sign_crossing():
    delivered = pd.Series([0.9, 1.1])
    nominated = pd.Series([1.0, 1.0])
    long_price = pd.Series([20.0, 20.0])
    short_price = pd.Series([100.0, 100.0])

    imbalance, long_volume, revenue = analysis.calculate_imbalance_revenue(
        delivered, nominated, long_price, short_price
    )

    assert imbalance.tolist() == pytest.approx([-0.1, 0.1])
    assert long_volume.tolist() == pytest.approx([0.0, 0.1])
    assert revenue.tolist() == pytest.approx([-10.0, 2.0])
