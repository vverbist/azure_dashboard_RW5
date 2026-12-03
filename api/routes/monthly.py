from __future__ import annotations

from fastapi import APIRouter, Depends

from app_core.monthly import (
    make_monthly_chart_source,
    make_monthly_kpi_table,
    make_monthly_numeric_table,
    month_coverage,
    monthly_projection,
)
from app_core.scada import make_scada_monthly_payload
from app_core.reporting import period_labels, reporting_month_coverage
from app_core.serialization import dataframe_records, to_jsonable
from ._common import (
    ApiDashboardQuery,
    LoadedDashboardFrames,
    dashboard_query,
    load_dashboard_frames,
)

router = APIRouter()


def build_monthly_payload(
    query: ApiDashboardQuery,
    loaded: LoadedDashboardFrames,
) -> dict:
    full = loaded.full
    coverage = (reporting_month_coverage(full, query.settings.timestamp_col)
                if query.reporting_period else month_coverage(full, query.settings.timestamp_col))
    projection = monthly_projection(full, query.settings.timestamp_col)
    if query.reporting_period:
        # A custom slice is an intentional period, not a basis for a full-month estimate.
        projection = {} if query.reporting_period == "custom" else {
            month: value for month, value in projection.items()
            if coverage[month]["coverage_from"].endswith("-01")
            and coverage[month]["days_covered"] == int(coverage[month]["coverage_through"][-2:])
        }
    kpi_table = make_monthly_kpi_table(full, query.settings.timestamp_col)
    numeric = make_monthly_numeric_table(full, query.settings.timestamp_col)
    chart_df = make_monthly_chart_source(full, query.settings.timestamp_col)
    chart_metrics = [c for c in chart_df.columns if c != "Month"] if not chart_df.empty else []
    chart_series = [
        {
            "name": metric,
            "x": [to_jsonable(v) for v in chart_df["Month"]],
            "y": [to_jsonable(v) for v in chart_df[metric]],
        }
        for metric in chart_metrics
    ]
    payload = {
        **loaded.metadata,
        "monthly_kpi_table": dataframe_records(kpi_table),
        "numeric_monthly_export": dataframe_records(numeric),
        "chart_data": {
            "rows": dataframe_records(chart_df),
            "metrics": chart_metrics,
            "series": chart_series,
        },
        "scada": make_scada_monthly_payload(full, query.settings.timestamp_col),
        "completeness": loaded.snapshot.completeness_by_month(
            query.settings.timestamp_col
        ),
        "month_coverage": coverage,
        "projection": projection,
    }
    return period_labels(payload) if query.reporting_period else payload


@router.get("/monthly")
def get_monthly(query: ApiDashboardQuery = Depends(dashboard_query)):
    return build_monthly_payload(query, load_dashboard_frames(query))
