"""Repair the 21 November EPEX gap from archived, cross-checked public prices.

Default: validate and preview locally. --apply: synchronize, back up, repair,
publish daily/monthly/YTD data, and verify uploaded bytes under the writer lock.
Raw source responses live in data/custom/epex_2026-11-21_*.txt.
"""
import argparse
import hashlib
import json
import shutil
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
import pipeline_lib as lib
from azure_sync import (
    azure_container_client, market_daily_file, market_daily_blob,
    sync_market_daily_cache, upload_market_daily_file,
)
from scada_pipeline import pipeline_update_lock

DAY = date(2026, 11, 21)
CUSTOM = ROOT / "data/custom"
START, END = lib.local_period_to_utc("2026-11-21", "2026-11-22")
EXPECTED = pd.date_range(START, END, freq="15min", inclusive="left")
SOURCE_URLS = {
    "nordpool": "https://dataportal-api.nordpoolgroup.com/api/DayAheadPrices?date=2026-11-21&market=DayAhead&deliveryArea=NL&currency=EUR",
    "energyzero_public": "https://public.api.energyzero.nl/public/v1/prices?date=21-11-2026&interval=INTERVAL_QUARTER&energyType=ENERGY_TYPE_ELECTRICITY",
}


def source_file(name):
    return CUSTOM / f"epex_2026-11-21_{name}.txt"


def validated_prices():
    raw = json.loads(source_file("nordpool").read_text(encoding="utf-8"))
    assert raw["deliveryDateCET"] == DAY.isoformat()
    assert raw["currency"] == "EUR" and raw["deliveryAreas"] == ["NL"]
    assert raw["market"] == "DayAhead"
    assert any(x["state"] == "Final" and "NL" in x["areas"] for x in raw["areaStates"])
    entries = raw["multiAreaEntries"]
    prices = pd.Series(
        [x["entryPerArea"]["NL"] for x in entries],
        index=pd.to_datetime([x["deliveryStart"] for x in entries], utc=True),
        name="epex_eur_per_mwh",
    ).sort_index()
    assert prices.index.equals(EXPECTED) and prices.notna().all()
    assert all(pd.Timestamp(x["deliveryEnd"]) - pd.Timestamp(x["deliveryStart"]) == pd.Timedelta(minutes=15) for x in entries)
    secondary = json.loads(source_file("energyzero_public").read_text(encoding="utf-8"))
    assert secondary["interval"] == "RESPONSE_INTERVAL_QUARTER"
    check = pd.Series(
        [float(x["price"]["value"]) * 1000 for x in secondary["base"]],
        index=pd.to_datetime([x["start"] for x in secondary["base"]], utc=True),
    )
    assert check.index.is_unique
    check = check.reindex(EXPECTED)
    assert check.notna().all() and (prices - check).abs().max() < 1e-8
    return prices


def patched_frame(original, prices):
    assert len(original) == 96
    timestamps = pd.to_datetime(original["timestamp"], utc=True)
    assert pd.DatetimeIndex(timestamps).equals(EXPECTED)
    aligned = prices.reindex(timestamps).to_numpy()
    existing = original["epex_eur_per_mwh"]
    assert ((existing - aligned).abs().lt(1e-8) | existing.isna()).all()
    repaired = original.copy()
    repaired["epex_eur_per_mwh"] = existing.fillna(pd.Series(aligned, index=original.index))
    repaired = lib.recalculate_derived_columns(repaired)
    allowed = {"epex_eur_per_mwh", "epex_revenue", "total_revenue"}
    pd.testing.assert_frame_equal(original.drop(columns=list(allowed)), repaired.drop(columns=list(allowed)))
    assert repaired[list(allowed)].notna().all().all()
    return repaired, int(existing.isna().sum())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    prices = validated_prices()
    original = pd.read_parquet(market_daily_file(DAY))
    repaired, count = patched_frame(original, prices)
    print(json.dumps({"intervals": len(prices), "missing_prices": count,
        "average_eur_per_mwh": prices.mean(), "min_eur_per_mwh": prices.min(),
        "max_eur_per_mwh": prices.max(), "epex_revenue_eur": repaired.epex_revenue.sum(),
        "total_revenue_eur": repaired.total_revenue.sum()}), flush=True)
    if not args.apply:
        return
    logger = lib.configure_logging("repair_epex_20261121")
    with pipeline_update_lock(logger=logger):
        sync_market_daily_cache(years={2026}, logger=logger)
        daily = market_daily_file(DAY)
        original = pd.read_parquet(daily)
        repaired, count = patched_frame(original, prices)
        audit = ROOT / "data/audit/epex_20261121" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        audit.mkdir(parents=True, exist_ok=False)
        paths = [daily, ROOT / "data/monthly/2026/2026-11.csv", ROOT / "data/exports/2026_ytd.csv"]
        for path in paths:
            if path.exists():
                shutil.copy2(path, audit / (path.name + ".before"))
        for name in SOURCE_URLS:
            shutil.copy2(source_file(name), audit / source_file(name).name)
        prices.rename_axis("timestamp_utc").to_csv(audit / "validated_prices.csv")
        report = {"date": DAY.isoformat(), "patched_prices": count, "sources": SOURCE_URLS,
            "validation": "96 unique quarter-hours; EnergyZero base EUR/kWh x1000 agrees with Nord Pool EUR/MWh within 1e-8",
            "published": []}
        report_file = audit / "audit.json"
        report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
        lib.atomic_write_parquet(repaired, daily)
        upload_market_daily_file(daily, DAY)
        monthly = lib.rebuild_month(2026, 11)
        ytd = lib.rebuild_ytd(2026)
        lib.upload_file_to_blob(monthly, "monthly/2026/2026-11.csv")
        lib.upload_file_to_blob(ytd, "exports/2026_ytd.csv")
        for path, blob in [(daily, market_daily_blob(DAY)), (monthly, "monthly/2026/2026-11.csv"), (ytd, "exports/2026_ytd.csv")]:
            content = azure_container_client().download_blob(blob).readall()
            assert hashlib.sha256(content).digest() == hashlib.sha256(path.read_bytes()).digest()
            frame = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path, low_memory=False)
            day_rows = frame.loc[pd.to_datetime(frame.timestamp_Ams).dt.date == DAY]
            assert len(day_rows) == 96
            for col in ["epex_eur_per_mwh", "epex_revenue", "total_revenue"]:
                assert day_rows[col].notna().all()
            report["published"].append({"blob": blob, "sha256": hashlib.sha256(content).hexdigest(), "verified_intervals": 96})
            report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Published and verified all three artifacts. Audit: {audit}", flush=True)


if __name__ == "__main__":
    main()
