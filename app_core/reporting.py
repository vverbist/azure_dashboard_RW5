"""Reporting windows and coverage, independent of yearly storage partitions."""
from __future__ import annotations

import calendar
from datetime import date, timedelta
import re

import pandas as pd


def reporting_bounds(period: str, latest: date, start=None, end=None) -> tuple[date, date]:
    match = re.fullmatch(r"(calendar|july):(\d{4})", period)
    if match:
        kind, year_text = match.groups()
        year = int(year_text)
        if not 1900 <= year <= 9998:
            raise ValueError("Reporting year is out of range.")
        return ((date(year, 1, 1), date(year, 12, 31)) if kind == "calendar"
                else (date(year, 7, 1), date(year + 1, 6, 30)))
    if period == "rolling":
        # Include the latest month only when its final day has been published.
        month_end = date(latest.year, latest.month, calendar.monthrange(latest.year, latest.month)[1])
        end_day = month_end if latest == month_end else date(latest.year, latest.month, 1) - timedelta(days=1)
        start_day = date(end_day.year - 1, end_day.month, 1)
        start_day = (pd.Timestamp(start_day) + pd.DateOffset(months=1)).date()
        return start_day, end_day
    if period == "custom" and start and end:
        return pd.Timestamp(start).date(), pd.Timestamp(end).date()
    raise ValueError("Choose a valid reporting period; custom dates require both start and end.")


def period_coverage(frame: pd.DataFrame, time_col: str, start: date, end: date) -> dict:
    times = pd.to_datetime(frame[time_col], errors="coerce").dropna()
    zone = "Europe/Amsterdam" if time_col == "timestamp_Ams" else "UTC"
    expected = len(pd.date_range(pd.Timestamp(start).tz_localize(zone),
                                pd.Timestamp(end + timedelta(days=1)).tz_localize(zone),
                                freq="15min", inclusive="left"))
    # UTC identifies repeated autumn clock-change intervals unambiguously.
    utc_col = next((c for c in ("timestamp_utc", "timestamp_UTC", "timestamp") if c in frame), None)
    present = int(pd.to_datetime(frame[utc_col], errors="coerce", utc=True).nunique()) if utc_col else len(times)
    days = {value.date() for value in times}
    expected_days = (end - start).days + 1
    return {
        "requested_start": start.isoformat(), "requested_end": end.isoformat(),
        "available_start": times.min().date().isoformat() if len(times) else None,
        "available_end": times.max().date().isoformat() if len(times) else None,
        "days_present": len(days), "expected_days": expected_days,
        "expected_intervals": expected, "present_intervals": present,
        "missing_intervals": max(0, expected - present),
        "coverage_pct": round(100 * min(present, expected) / expected, 2),
        "status": "unavailable" if not present else "partial" if present < expected else "complete",
    }


def period_labels(value):
    """Use neutral totals in reporting views, including nested SCADA payloads."""
    if isinstance(value, pd.DataFrame):
        return value.rename(columns={"YTD total": "Period total", "YTD": "Period total"}).map(
            lambda item: "Period total" if isinstance(item, str) and item in {"YTD", "YTD total"} else item)
    if isinstance(value, dict):
        return {("Period total" if key in {"YTD", "YTD total"} else key): period_labels(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [period_labels(item) for item in value]
    return "Period total" if isinstance(value, str) and value in {"YTD", "YTD total"} else value


def reporting_month_coverage(frame: pd.DataFrame, time_col: str) -> dict:
    """Count actual days/intervals, including truncated starts and interior gaps."""
    if frame.empty:
        return {}
    times = pd.to_datetime(frame[time_col], errors="coerce")
    result = {}
    for month, rows in frame.groupby(times.dt.to_period("M"), sort=True):
        first = month.start_time.date()
        last = month.end_time.date()
        coverage = period_coverage(rows, time_col, first, last)
        result[str(month)] = {
            "label": f"{calendar.month_abbr[month.month]} {month.year}",
            "days_in_month": last.day,
            "days_covered": coverage["days_present"],
            "coverage_from": coverage["available_start"],
            "coverage_through": coverage["available_end"],
            "coverage_pct": coverage["coverage_pct"],
            "is_partial": coverage["status"] != "complete",
        }
    return result
