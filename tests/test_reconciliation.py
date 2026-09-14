from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pytest


PIPELINE_DIR = Path(__file__).resolve().parents[1] / "pipeline"
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

import reconciliation as recon  # noqa: E402
import run_reconciliation as runner  # noqa: E402
from pipeline_lib import recalculate_derived_columns  # noqa: E402


def market_day(day: date, *, delivered: float = 1.0) -> pd.DataFrame:
    timestamps = recon.expected_utc_timestamps(day)
    sequence = pd.Series(range(len(timestamps)), dtype="float64")
    frame = pd.DataFrame(
        {
            "timestamp_Ams": timestamps.tz_convert("Europe/Amsterdam").tz_localize(None),
            "timestamp": timestamps.tz_localize(None),
            "period_utc": timestamps.strftime("%Y-%m-%d %H:%M"),
            "epex_eur_per_mwh": 40.0 + sequence / 10,
            "imbalance_long_eur_per_mwh": 50.0 + sequence / 10,
            "imbalance_short_eur_per_mwh": 60.0 + sequence / 10,
            "nominated_volume_mwh": 0.8,
            "delivered_volume_mwh": delivered,
            "scada_actual_energy_mwh": delivered,
            "scada_marker": [f"preserve-{i}" for i in range(len(timestamps))],
        }
    )
    return recalculate_derived_columns(frame)


def refreshed_sources(
    existing: pd.DataFrame,
    *,
    delivered: float | None = None,
    price_change_at: int | None = None,
) -> dict[str, pd.DataFrame]:
    timestamps = pd.to_datetime(existing["timestamp"], utc=True)
    eview = pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "delivered_volume_mwh": (
                existing["delivered_volume_mwh"].to_numpy()
                if delivered is None
                else delivered
            ),
        }
    )
    imbalance = pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "imbalance_long_eur_per_mwh": existing[
                "imbalance_long_eur_per_mwh"
            ].to_numpy(),
            "imbalance_short_eur_per_mwh": existing[
                "imbalance_short_eur_per_mwh"
            ].to_numpy(),
        }
    )
    if price_change_at is not None:
        imbalance.loc[price_change_at, "imbalance_long_eur_per_mwh"] += 0.01
        imbalance.loc[price_change_at, "imbalance_short_eur_per_mwh"] -= 0.02
    return {
        recon.EVIEW_SOURCE: eview,
        recon.IMBALANCE_SOURCE: imbalance,
    }


def test_september_2_zero_delivered_values_are_replaced_by_later_values():
    day = date(2026, 9, 2)
    existing = market_day(day, delivered=0.0)

    result = recon.reconcile_existing_day(
        day,
        existing,
        refreshed_sources(existing, delivered=0.25),
        run_id="test",
    )

    assert result.changed
    assert result.candidate["delivered_volume_mwh"].eq(0.25).all()
    assert result.candidate["volume_imbalance_mwh"].eq(-0.55).all()
    delivered_changes = [
        row
        for row in result.audit_rows
        if row["record_type"] == "change"
        and row["column"] == "delivered_volume_mwh"
    ]
    assert len(delivered_changes) == 96
    assert delivered_changes[0]["old_value"] == 0.0
    assert delivered_changes[0]["new_value"] == 0.25


def test_default_window_is_62_days_ending_yesterday_in_amsterdam():
    start_day, end_day = runner.default_reconciliation_window(
        datetime.fromisoformat("2026-09-14T00:30:00+02:00")
    )
    assert end_day == date(2026, 9, 13)
    assert start_day == date(2026, 7, 14)
    assert (end_day - start_day).days + 1 == 62


def test_missing_september_6_partition_is_completely_reconstructed():
    day = date(2026, 9, 6)
    complete = market_day(day, delivered=0.5).drop(
        columns=["scada_actual_energy_mwh", "scada_marker"]
    )

    result = recon.build_missing_day(day, complete, run_id="test")

    assert result.changed
    assert result.new_partition
    assert set(recon.MARKET_SOURCE_COLUMNS).issubset(result.candidate.columns)
    assert len(result.candidate) == 96
    assert any(row["record_type"] == "missing_partition" for row in result.audit_rows)


def test_nonzero_to_nonzero_price_corrections_are_applied_even_when_small():
    day = date(2026, 9, 3)
    existing = market_day(day)
    old_long = existing.loc[10, "imbalance_long_eur_per_mwh"]

    result = recon.reconcile_existing_day(
        day,
        existing,
        refreshed_sources(existing, price_change_at=10),
        run_id="test",
    )

    assert result.candidate.loc[10, "imbalance_long_eur_per_mwh"] == pytest.approx(
        old_long + 0.01
    )
    changed_prices = [
        row
        for row in result.audit_rows
        if row["record_type"] == "change" and row["column"].startswith("imbalance_")
    ]
    assert len(changed_prices) == 2
    assert all("subsequently changed" in row["validation_warnings"] for row in changed_prices)


def test_incomplete_source_response_cannot_overwrite_valid_values():
    day = date(2026, 9, 4)
    existing = market_day(day)
    sources = refreshed_sources(existing, delivered=2.0)
    sources[recon.EVIEW_SOURCE] = sources[recon.EVIEW_SOURCE].iloc[:-1].copy()

    result = recon.reconcile_existing_day(
        day, existing, sources, run_id="test"
    )

    assert not result.changed
    assert result.incomplete
    assert any(
        "incomplete interval count" in row["validation_warnings"]
        for row in result.audit_rows
    )


def test_reconciliation_preserves_every_scada_column():
    day = date(2026, 9, 5)
    existing = market_day(day)
    scada_before = existing.filter(regex="^scada_").copy()

    result = recon.reconcile_existing_day(
        day,
        existing,
        refreshed_sources(existing, delivered=1.1),
        run_id="test",
    )

    pd.testing.assert_frame_equal(
        result.candidate[scada_before.columns],
        scada_before,
        check_dtype=True,
    )


@pytest.mark.parametrize(
    ("day", "expected_count"),
    [(date(2026, 3, 29), 92), (date(2026, 10, 25), 100)],
)
def test_dst_days_have_exact_expected_interval_counts(day, expected_count):
    frame = market_day(day)
    assert len(recon.expected_utc_timestamps(day)) == expected_count
    assert recon.validate_candidate_source(
        frame, day, recon.MARKET_SOURCE_COLUMNS
    ) == []


def test_normal_repeated_price_intervals_are_not_flagged_as_flat():
    day = date(2026, 9, 7)
    existing = market_day(day)
    prices = refreshed_sources(existing)[recon.IMBALANCE_SOURCE]
    prices["imbalance_long_eur_per_mwh"] = [i // 4 for i in range(len(prices))]
    prices["imbalance_short_eur_per_mwh"] = [100 + i // 4 for i in range(len(prices))]

    assert recon.price_flat_warnings(prices, rules=recon.ValidationRules()) == []


def test_consecutive_delivered_zeroes_with_scada_production_are_reported():
    day = date(2026, 9, 10)
    existing = market_day(day, delivered=0.0)
    existing.loc[:3, "scada_actual_energy_mwh"] = 0.1

    result = recon.reconcile_existing_day(
        day,
        existing,
        refreshed_sources(existing),
        run_id="test",
    )

    assert any(
        "consecutive delivered-volume zeroes" in row["validation_warnings"]
        for row in result.audit_rows
    )


def _install_runner_day(monkeypatch, tmp_path, day: date, *, changed: bool):
    existing = market_day(day)
    local_file = tmp_path / "daily" / str(day.year) / f"{day}.parquet"
    local_file.parent.mkdir(parents=True)
    existing.to_parquet(local_file, index=False)
    monkeypatch.setattr(runner, "market_daily_file", lambda _day: local_file)
    monkeypatch.setattr(
        runner,
        "_fetch_existing_sources",
        lambda _day: refreshed_sources(
            existing, delivered=1.25 if changed else None
        ),
    )
    return existing, local_file


def test_dry_run_reports_changes_without_writes_or_uploads(monkeypatch, tmp_path):
    day = date(2026, 9, 8)
    existing = market_day(day)
    monkeypatch.setattr(
        runner,
        "read_market_daily_partitions",
        lambda **_kwargs: {day: existing.copy()},
    )
    monkeypatch.setattr(
        runner,
        "_fetch_existing_sources",
        lambda _day: refreshed_sources(existing, delivered=1.25),
    )
    monkeypatch.setattr(
        runner,
        "upload_market_daily_file",
        lambda *_args, **_kwargs: pytest.fail("dry-run uploaded a partition"),
    )
    monkeypatch.setattr(
        runner,
        "rebuild_month",
        lambda *_args: pytest.fail("dry-run rebuilt an aggregate"),
    )
    monkeypatch.setattr(runner, "RECONCILIATION_AUDIT_DIR", tmp_path / "audit")

    report = runner.run_locked_reconciliation(day, day, dry_run=True)

    assert report["record_type"].eq("change").any()
    assert not report["published"].any()
    assert not (tmp_path / "audit").exists()


def test_dry_run_detects_and_reconstructs_a_completely_missing_day(
    monkeypatch, tmp_path
):
    day = date(2026, 9, 6)
    complete = market_day(day).drop(
        columns=["scada_actual_energy_mwh", "scada_marker"]
    )
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        runner, "read_market_daily_partitions", lambda **_kwargs: {}
    )
    monkeypatch.setattr(
        runner,
        "generate_period",
        lambda start, end: calls.append((start, end)) or complete.copy(),
    )
    monkeypatch.setattr(
        runner,
        "_attach_available_scada",
        lambda frame, _day: (frame, None),
    )
    monkeypatch.setattr(runner, "RECONCILIATION_AUDIT_DIR", tmp_path / "audit")

    report = runner.run_locked_reconciliation(day, day, dry_run=True)

    assert calls == [("2026-09-06", "2026-09-07")]
    assert report["record_type"].eq("missing_partition").any()
    assert report["record_type"].eq("change").sum() == 96 * 5
    assert not (tmp_path / "audit").exists()


def test_only_affected_months_and_ytd_are_rebuilt_once(monkeypatch, tmp_path):
    days = [date(2026, 8, 31), date(2026, 9, 1)]
    files = {}
    existing = {}
    for day in days:
        existing[day] = market_day(day)
        file = tmp_path / "daily" / str(day.year) / f"{day}.parquet"
        file.parent.mkdir(parents=True, exist_ok=True)
        existing[day].to_parquet(file, index=False)
        files[day] = file

    calls: list[tuple] = []
    monkeypatch.setattr(
        runner,
        "sync_market_daily_cache",
        lambda **_kwargs: calls.append(("sync",)) or set(days),
    )
    monkeypatch.setattr(runner, "market_daily_file", lambda day: files[day])
    monkeypatch.setattr(
        runner,
        "_fetch_existing_sources",
        lambda day: refreshed_sources(existing[day], delivered=1.25),
    )
    monkeypatch.setattr(
        runner,
        "upload_market_daily_file",
        lambda _file, day: calls.append(("daily", day)),
    )

    def rebuild_month(year, month):
        calls.append(("month", year, month))
        file = tmp_path / f"{year}-{month:02d}.csv"
        file.write_text("month", encoding="utf-8")
        return file

    def rebuild_ytd(year):
        calls.append(("ytd", year))
        file = tmp_path / f"{year}_ytd.csv"
        file.write_text("ytd", encoding="utf-8")
        return file

    monkeypatch.setattr(runner, "rebuild_month", rebuild_month)
    monkeypatch.setattr(runner, "rebuild_ytd", rebuild_ytd)
    monkeypatch.setattr(
        runner,
        "upload_file_to_blob",
        lambda _file, blob: calls.append(("aggregate", blob)),
    )
    monkeypatch.setattr(runner, "RECONCILIATION_AUDIT_DIR", tmp_path / "audit")

    report = runner.run_locked_reconciliation(days[0], days[1])

    assert calls.count(("month", 2026, 8)) == 1
    assert calls.count(("month", 2026, 9)) == 1
    assert calls.count(("ytd", 2026)) == 1
    assert calls.count(("sync",)) == 2
    assert report.loc[report["record_type"].eq("change"), "published"].all()


def test_empty_no_change_reconciliation_succeeds(monkeypatch, tmp_path):
    day = date(2026, 9, 9)
    _existing, _local_file = _install_runner_day(
        monkeypatch, tmp_path, day, changed=False
    )
    monkeypatch.setattr(
        runner,
        "sync_market_daily_cache",
        lambda **_kwargs: {day},
    )
    monkeypatch.setattr(
        runner,
        "upload_market_daily_file",
        lambda *_args, **_kwargs: pytest.fail("no-change run uploaded a partition"),
    )
    monkeypatch.setattr(
        runner,
        "rebuild_month",
        lambda *_args: pytest.fail("no-change run rebuilt an aggregate"),
    )
    monkeypatch.setattr(runner, "RECONCILIATION_AUDIT_DIR", tmp_path / "audit")

    report = runner.run_locked_reconciliation(day, day)

    summaries = report.loc[report["record_type"].eq("summary")]
    assert summaries["validation_warnings"].str.contains(
        "no corrections were found"
    ).any()
    assert len(list((tmp_path / "audit").glob("*.csv"))) == 1
