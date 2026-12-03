from __future__ import annotations

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException

from app_core.anomalies import anomaly_source_df, build_anomaly_table
from app_core.calculations import calculate_summary_table, make_variance_table
from app_core.formatting import format_summary_table, format_variance_table
from app_core.metadata import ANOMALY_SPECS
from app_core.monthly import make_monthly_kpi_table, make_monthly_numeric_table
from app_core.scada import make_scada_monthly_download_table, make_scada_monthly_numeric

from ._common import (
    ApiDashboardQuery,
    csv_response,
    dashboard_query,
    load_dashboard_frames,
)

router = APIRouter()


def selected_download_context(loaded, query: ApiDashboardQuery) -> dict | None:
    context = loaded.snapshot.reporting_context
    if not context:
        return None
    return {
        **context,
        "requested_start": str(query.settings.start_date or context["requested_start"]),
        "requested_end": str(query.settings.end_date or context["requested_end"]),
    }


@router.get("/downloads/filtered-data")
def download_filtered_data(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    return csv_response(
        loaded.selected,
        "filtered_timeseries.csv",
        dataset_version=loaded.snapshot.etag,
        reporting_context=selected_download_context(loaded, query),
    )


@router.get("/downloads/summary-table")
def download_summary_table(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    summary = calculate_summary_table(loaded.selected)
    return csv_response(
        format_summary_table(summary),
        "summary_table.csv",
        index=True,
        dataset_version=loaded.snapshot.etag,
        reporting_context=selected_download_context(loaded, query),
    )


@router.get("/downloads/variance-table")
def download_variance_table(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    variance = make_variance_table(loaded.selected)
    return csv_response(
        format_variance_table(variance),
        "variance_table.csv",
        dataset_version=loaded.snapshot.etag,
        reporting_context=selected_download_context(loaded, query),
    )


@router.get("/downloads/monthly-kpi-overview")
def download_monthly_kpi_overview(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    table = make_monthly_kpi_table(loaded.full, query.settings.timestamp_col)
    return csv_response(
        table,
        "monthly_kpi_overview.csv",
        dataset_version=loaded.snapshot.etag,
        reporting_context=loaded.snapshot.reporting_context,
    )


@router.get("/downloads/monthly-numeric")
def download_monthly_numeric(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    table = make_monthly_numeric_table(loaded.full, query.settings.timestamp_col)
    return csv_response(
        table,
        "monthly_kpi_numeric.csv",
        dataset_version=loaded.snapshot.etag,
        reporting_context=loaded.snapshot.reporting_context,
    )


@router.get("/downloads/scada-monthly-overview")
def download_scada_monthly_overview(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    table = make_scada_monthly_download_table(
        loaded.full,
        query.settings.timestamp_col,
    )
    return csv_response(
        table,
        "scada_monthly_overview.csv",
        dataset_version=loaded.snapshot.etag,
        reporting_context=loaded.snapshot.reporting_context,
    )


@router.get("/downloads/scada-monthly-numeric")
def download_scada_monthly_numeric(query: ApiDashboardQuery = Depends(dashboard_query)):
    loaded = load_dashboard_frames(query)
    table = make_scada_monthly_numeric(
        loaded.full,
        query.settings.timestamp_col,
    )
    return csv_response(
        table,
        "scada_monthly_numeric.csv",
        dataset_version=loaded.snapshot.etag,
        reporting_context=loaded.snapshot.reporting_context,
    )


@router.get("/downloads/anomalies/{anomaly_type}")
def download_anomaly_table(anomaly_type: str, query: ApiDashboardQuery = Depends(dashboard_query)):
    if anomaly_type != "all" and anomaly_type not in ANOMALY_SPECS:
        raise HTTPException(status_code=400, detail=f"Unknown anomaly_type '{anomaly_type}'.")

    loaded = load_dashboard_frames(query)
    df = loaded.selected
    if anomaly_type == "all":
        tables = []
        for key, spec in ANOMALY_SPECS.items():
            source_df = anomaly_source_df(df, key)
            table = build_anomaly_table(source_df, query.settings.timestamp_col, spec["metric"], query.row_count, largest=spec["largest"])
            if not table.empty:
                table = table.copy()
                table.insert(0, "Anomaly type", spec["label"])
                tables.append(table)
        combined = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
        return csv_response(
            combined,
            "anomaly_tables.csv",
            dataset_version=loaded.snapshot.etag,
            reporting_context=selected_download_context(loaded, query),
        )

    spec = ANOMALY_SPECS[anomaly_type]
    source_df = anomaly_source_df(df, anomaly_type)
    table = build_anomaly_table(source_df, query.settings.timestamp_col, spec["metric"], query.row_count, largest=spec["largest"])
    return csv_response(
        table,
        spec["file_name"],
        dataset_version=loaded.snapshot.etag,
        reporting_context=selected_download_context(loaded, query),
    )
