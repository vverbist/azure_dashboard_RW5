from datetime import UTC, date, datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import main
from api.routes import _common
from app_core.reporting import period_coverage, reporting_bounds, reporting_month_coverage
from app_core.storage import DataSnapshot
from test_api_phase2 import _source_frame


@pytest.mark.parametrize("period,latest,expected", [
    ("calendar:2027", date(2027, 1, 2), (date(2027, 1, 1), date(2027, 12, 31))),
    ("july:2026", date(2027, 1, 2), (date(2026, 7, 1), date(2027, 6, 30))),
    ("rolling", date(2027, 1, 2), (date(2026, 1, 1), date(2026, 12, 31))),
    ("rolling", date(2028, 2, 29), (date(2027, 3, 1), date(2028, 2, 29))),
])
def test_reporting_bounds(period, latest, expected):
    assert reporting_bounds(period, latest) == expected


def test_coverage_counts_missing_days_and_dst():
    timestamps = pd.date_range("2026-03-29", "2026-03-30", freq="15min", inclusive="left", tz="Europe/Amsterdam")
    frame = pd.DataFrame({"timestamp_Ams": timestamps.tz_localize(None), "timestamp_utc": timestamps.tz_convert("UTC")})
    coverage = period_coverage(frame, "timestamp_Ams", date(2026, 3, 29), date(2026, 3, 30))
    assert coverage["expected_intervals"] == 92 + 96
    assert coverage["present_intervals"] == 92
    assert coverage["days_present"] == 1
    assert coverage["status"] == "partial"


def test_autumn_clock_change_keeps_repeated_local_intervals():
    times = pd.date_range("2026-10-25", "2026-10-26", freq="15min", inclusive="left", tz="Europe/Amsterdam")
    frame = pd.DataFrame({"timestamp_Ams": times.tz_localize(None), "timestamp_utc": times.tz_convert("UTC")})
    coverage = period_coverage(frame, "timestamp_Ams", date(2026, 10, 25), date(2026, 10, 25))
    assert coverage["expected_intervals"] == coverage["present_intervals"] == 100
    assert coverage["status"] == "complete"


def test_custom_month_start_and_interior_missing_day_are_partial():
    times = pd.date_range("2026-12-20", "2027-01-01", freq="15min", inclusive="left")
    times = times[times.day != 25]
    coverage = reporting_month_coverage(pd.DataFrame({"timestamp_Ams": times}), "timestamp_Ams")["2026-12"]
    assert coverage["is_partial"] is True
    assert coverage["days_covered"] == 11
    assert coverage["coverage_from"] == "2026-12-20"


@pytest.fixture
def reporting_client(monkeypatch):
    snapshots = {}
    for year, times in [(2026, ["2026-06-30 23:45", "2026-07-01 00:00", "2026-12-31 23:45"]),
                        (2027, ["2027-01-01 00:00", "2027-06-30 23:45", "2027-07-01 00:00"])]:
        raw = _source_frame()
        raw["timestamp_Ams"] = times
        name = f"exports/{year}_ytd.csv"
        snapshots[name] = DataSnapshot(name, f'"{year}-v1"', datetime.now(UTC), raw, 1000)
    catalog = {"exports": sorted(snapshots), "monthly": [], "all": sorted(snapshots)}
    monkeypatch.setattr(_common, "list_dataset_blobs", lambda: catalog)
    monkeypatch.setattr(_common, "read_dataset_snapshot", lambda name: (snapshots[name], True))
    monkeypatch.setattr(main, "REQUIRE_AUTH", False)
    return TestClient(main.app), snapshots


def test_july_june_combines_years_and_scopes_monthly_and_downloads(reporting_client):
    client, snapshots = reporting_client
    params = {"reporting_period": "july:2026"}
    response = client.get("/api/dashboard", params=params)
    assert response.status_code == 200
    sections = response.json()["sections"]
    context = sections["summary"]["value"]["context"]
    assert context["rows"] == 4
    assert context["reporting_coverage"]["requested_end"] == "2027-06-30"
    assert context["reporting_coverage"]["source_datasets"] == sorted(snapshots)
    monthly = sections["monthly"]["value"]
    assert [row["Month"] for row in monthly["chart_data"]["rows"]] == ["2026-07", "2026-12", "2027-01", "2027-06"]
    assert "Period total" in monthly["monthly_kpi_table"][0]
    download = client.get("/api/downloads/filtered-data", params=params)
    assert len(download.text.splitlines()) == 5
    assert "2026-07-01_2027-06-30" in download.headers["content-disposition"]
    assert "2026-06-30" not in download.text
    assert "2027-07-01" not in download.text
    snapshots["exports/2026_ytd.csv"].etag = '"changed"'
    changed = client.get("/api/dashboard", params=params, headers={"If-None-Match": response.headers["etag"]})
    assert changed.status_code == 200
    assert changed.headers["etag"] != response.headers["etag"]


def test_custom_dates_and_missing_year_are_explicit(reporting_client):
    client, snapshots = reporting_client
    response = client.get("/api/summary", params={"reporting_period": "custom", "start_date": "2026-12-31", "end_date": "2027-01-01"})
    assert response.status_code == 200
    assert response.json()["context"]["rows"] == 2
    monthly = client.get("/api/monthly", params={"reporting_period": "custom", "start_date": "2026-12-31", "end_date": "2027-01-01"}).json()
    assert monthly["month_coverage"]["2026-12"]["is_partial"] is True
    assert monthly["projection"] == {}
    snapshots.pop("exports/2027_ytd.csv")
    # Catalog is intentionally unchanged here: a listed blob failing is an error, not silently omitted.
    assert client.get("/api/summary", params={"reporting_period": "july:2026"}).status_code == 502


def test_missing_annual_file_is_flagged_instead_of_claiming_full_coverage(reporting_client, monkeypatch):
    client, snapshots = reporting_client
    snapshots.pop("exports/2027_ytd.csv")
    monkeypatch.setattr(_common, "list_dataset_blobs", lambda: {"exports": sorted(snapshots), "all": sorted(snapshots), "monthly": []})
    response = client.get("/api/summary", params={"reporting_period": "july:2026"})
    assert response.status_code == 200
    coverage = response.json()["context"]["reporting_coverage"]
    assert coverage["missing_years"] == [2027]
    assert coverage["status"] == "partial"
    assert coverage["available_end"] == "2026-12-31"


def test_selected_download_dates_and_monthly_report_scope(reporting_client):
    client, _ = reporting_client
    params = {"reporting_period": "july:2026", "start_date": "2027-01-01", "end_date": "2027-01-31"}
    selected = client.get("/api/downloads/filtered-data", params=params)
    assert "2027-01-01_2027-01-31" in selected.headers["content-disposition"]
    assert len(selected.text.splitlines()) == 2
    monthly = client.get("/api/downloads/monthly-numeric", params=params)
    assert "2026-07-01_2027-06-30" in monthly.headers["content-disposition"]
    assert "Period total" in monthly.text
    assert "2026-07" in monthly.text


def test_reporting_catalog_failure_is_sanitized(reporting_client, monkeypatch):
    client, _ = reporting_client
    def fail():
        raise RuntimeError("secret endpoint")
    monkeypatch.setattr(_common, "list_dataset_blobs", fail)
    response = client.get("/api/summary", params={"reporting_period": "calendar:2027"})
    assert response.status_code == 502
    assert "secret" not in response.text


@pytest.mark.parametrize("params", [
    {"reporting_period": "custom"},
    {"reporting_period": "july:0000"},
    {"reporting_period": "arbitrary/private/path"},
    {"reporting_period": "custom", "start_date": "2027-01-02", "end_date": "2027-01-01"},
])
def test_invalid_reporting_periods(reporting_client, params):
    client, _ = reporting_client
    assert client.get("/api/summary", params=params).status_code == 422
