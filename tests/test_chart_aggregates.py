from __future__ import annotations

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import main
from app_core.chart_aggregates import visible_period_aggregates
from test_api_phase2 import _install_snapshot
from test_scada_dashboard import scada_dashboard_frame


def metrics(payload, group):
    return {item["name"]: item for item in payload["groups"][group]}


def test_visible_totals_use_original_intervals_and_keep_selected_date_scope(monkeypatch):
    _install_snapshot(monkeypatch)
    monkeypatch.setattr(main, "REQUIRE_AUTH", False)
    client = TestClient(main.app)
    query = {"dataset": "exports/2026_ytd.csv", "resampling_rule": "D",
             "start_date": "2026-01-01", "end_date": "2026-01-31"}
    zoomed = client.get("/api/timeseries/aggregates", params={
        **query, "visible_start": "2026-01-01 00:10", "visible_end": "2026-01-01 00:20",
    })
    assert zoomed.status_code == 200
    body = zoomed.json()
    assert body["rows"] == 1
    assert metrics(body, "Revenue components")["total_revenue"]["value"] == 720
    assert metrics(body, "Volumes")["delivered_volume_mwh"]["value"] == 12
    reset = client.get("/api/timeseries/aggregates", params=query).json()
    assert reset["rows"] == 2  # February remains outside the sidebar selection.
    assert metrics(reset, "Revenue components")["total_revenue"]["value"] == 1210
    prices = metrics(reset, "Prices")["epex_eur_per_mwh"]
    assert prices["aggregation"] == "mean"
    assert prices["value"] == 55


def test_signs_missing_data_and_empty_windows():
    frame = pd.DataFrame({
        "time": pd.to_datetime(["2026-01-01 00:00", "2026-01-01 00:15", "2026-01-01 00:30"]),
        "imbalance_total_revenue": [40, -25, None],
        "delivered_volume_mwh": [None, None, None],
    })
    result = visible_period_aggregates(frame, "time")
    revenue = metrics(result, "Revenue components")
    assert revenue["imbalance_positive"]["value"] == 40
    assert revenue["imbalance_negative"]["value"] == -25
    assert revenue["imbalance_total_revenue"]["value"] == 15
    assert metrics(result, "Volumes")["delivered_volume_mwh"]["value"] is None
    empty = visible_period_aggregates(frame, "time", pd.Timestamp("2026-01-02"))
    assert empty["rows"] == 0
    assert all(item["value"] is None for item in empty["groups"]["Revenue components"])
    assert visible_period_aggregates(frame.iloc[:0], "time")["start"] is None


def test_scada_energy_totals_exclude_frozen_intervals():
    result = visible_period_aggregates(scada_dashboard_frame(), "timestamp_Ams")
    actual = metrics(result, "SCADA production envelope")["scada_actual_power_kw"]
    assert actual["value"] == pytest.approx(1.8)
    assert actual["count"] == 3
    assert actual["unit"] == "MWh"
    assert actual["aggregation"] == "sum"
    supplier = metrics(result, "SCADA production envelope")["scada_ems_setpoint_kw"]
    assert supplier["value"] == pytest.approx((2800 + 5000) * 0.25 / 1000)
    zoomed = visible_period_aggregates(
        scada_dashboard_frame(), "timestamp_Ams",
        pd.Timestamp("2026-01-01 00:10"), pd.Timestamp("2026-01-01 00:30"),
    )
    assert metrics(zoomed, "SCADA production envelope")["scada_actual_power_kw"]["value"] == 0.85


def test_volume_balances_and_rt2_counts_use_original_intervals():
    frame = pd.DataFrame({
        "time": pd.date_range("2026-01-01", periods=4, freq="15min"),
        "delivered_volume_mwh": [5.0, 1.0, 4.0, None],
        "nominated_volume_mwh": [3.0, 4.0, 4.0, 100.0],
        "imbalance_long_eur_per_mwh": [40.0, 50.0, 60.0, None],
        "imbalance_short_eur_per_mwh": [30.0, 50.0, 45.0, 10.0],
    })
    result = visible_period_aggregates(frame, "time")
    volumes = metrics(result, "Volumes")
    assert volumes["volume_balance_net"]["value"] == -1
    assert volumes["volume_balance_surplus"]["value"] == 2
    assert volumes["volume_balance_shortage"]["value"] == 3
    assert metrics(result, "Prices")["rt2_periods"]["value"] == 2
    zoomed = visible_period_aggregates(frame, "time", frame.time.iloc[1], frame.time.iloc[2])
    assert metrics(zoomed, "Prices")["rt2_periods"]["value"] == 1
    empty = visible_period_aggregates(frame, "time", pd.Timestamp("2026-01-02"))
    assert metrics(empty, "Prices")["rt2_periods"]["value"] is None


@pytest.mark.parametrize("start,end", [
    ("invalid", None), ("NaT", None),
    ("2026-01-02", "2026-01-01"), ("2026-01-01T00:00:00Z", None),
])
def test_invalid_visible_ranges_are_rejected(monkeypatch, start, end):
    monkeypatch.setattr(main, "REQUIRE_AUTH", False)
    response = TestClient(main.app).get("/api/timeseries/aggregates", params={
        "visible_start": start, **({"visible_end": end} if end else {}),
    })
    assert response.status_code == 422
