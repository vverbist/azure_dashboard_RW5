"""Exercise the real ENTSO-E client through a mocked HTTP transport."""
import sys
from pathlib import Path

import pandas as pd
import pytest
import requests
import entsoe.decorators

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import pipeline_lib as lib


@pytest.mark.parametrize("fetch", [
    lib.fetch_entsoe_day_ahead_prices_utc_15min,
    lib.fetch_entsoe_imbalance_prices_utc_15min,
])
@pytest.mark.parametrize("failure", ["timeout", "connection", 527, 599])
def test_price_requests_have_timeouts_and_only_outer_retries(monkeypatch, fetch, failure):
    calls = []
    delays = []
    inner_delays = []

    def get(_session, url, **kwargs):
        calls.append(kwargs["timeout"])
        if failure == "timeout":
            raise requests.Timeout("read timed out")
        if failure == "connection":
            raise requests.ConnectionError("connection failed")
        response = requests.Response()
        response.status_code = failure
        response._content = b"upstream unavailable"
        return response

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(lib.time, "sleep", delays.append)
    monkeypatch.setattr(entsoe.decorators, "sleep", inner_delays.append)
    monkeypatch.setattr(lib, "ENTSOE_TOKEN", "test-token")
    start = pd.Timestamp("2026-12-07", tz="UTC")
    with pytest.raises(requests.RequestException):
        lib.fetch_with_retry("ENTSO-E", fetch, "NL", start, start + pd.Timedelta(days=1))
    assert calls == [(10, 60)] * 3
    assert delays == [5, 10]
    assert inner_delays == []


def test_year_limited_preserves_chunk_boundary_timestamp():
    # More than a year is needed to exercise the library's chunk-boundary fix.
    start = pd.Timestamp("2025-12-31", tz="UTC")
    end = pd.Timestamp("2027-01-02", tz="UTC")
    expected = pd.date_range(start, end, freq="15min", inclusive="left")

    @entsoe.decorators.year_limited
    def query(*, start, end):
        # Model the API's half-open result periods.
        return pd.Series(1.0, index=pd.date_range(start, end, freq="15min", inclusive="left"))

    result = query(start=start, end=end)
    pd.testing.assert_index_equal(result.index, expected)
    assert not result.index.has_duplicates
