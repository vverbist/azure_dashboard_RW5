from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query

from app_core.chart_data import timeseries_chart_data
from app_core.chart_aggregates import visible_period_aggregates

from ._common import (
    ApiDashboardQuery,
    LoadedDashboardFrames,
    dashboard_query,
    load_dashboard_frames,
)

router = APIRouter()


def build_timeseries_payload(
    query: ApiDashboardQuery,
    loaded: LoadedDashboardFrames,
    chart_group: str | None = None,
) -> dict:
    group = chart_group or query.chart_group
    return {
        **loaded.metadata,
        **timeseries_chart_data(
            loaded.selected,
            query.settings.timestamp_col,
            group,
            query.settings.resampling_rule,
        ),
    }


@router.get("/timeseries")
def get_timeseries(query: ApiDashboardQuery = Depends(dashboard_query)):
    return build_timeseries_payload(query, load_dashboard_frames(query))


@router.get("/timeseries/aggregates")
def get_visible_aggregates(
    query: ApiDashboardQuery = Depends(dashboard_query),
    visible_start: str | None = Query(default=None, max_length=64),
    visible_end: str | None = Query(default=None, max_length=64),
):
    try:
        bounds = [
            pd.Timestamp(value) if value is not None else None
            for value in (visible_start, visible_end)
        ]
        if any(
            value is not None and (pd.isna(value) or value.tzinfo is not None)
            for value in bounds
        ):
            raise ValueError("Use timestamps in the selected timestamp column's time zone.")
        start, end = bounds
        if start is not None and end is not None and start > end:
            raise ValueError("visible_start must be on or before visible_end.")
    except (ValueError, TypeError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail="Invalid visible time range.") from exc
    loaded = load_dashboard_frames(query)
    return {
        **loaded.metadata,
        **visible_period_aggregates(
            loaded.selected, query.settings.timestamp_col, start, end,
        ),
    }
