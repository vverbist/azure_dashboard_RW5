"""Visible-window statistics calculated before chart resampling."""
from __future__ import annotations

import pandas as pd

from .metadata import CHART_GROUPS, agg_for_col, infer_unit, pretty_name
from .scada import SCADA_OPTIONAL_POWER_COLUMNS, SCADA_POWER_COLUMNS, valid_scada_mask
from .serialization import to_jsonable


def visible_period_aggregates(
    df: pd.DataFrame,
    time_col: str,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> dict:
    work = df
    if start is not None:
        work = work[work[time_col] >= start]
    if end is not None:
        work = work[work[time_col] <= end]

    def metric(name, label, values, unit, aggregation="sum"):
        values = pd.to_numeric(values, errors="coerce").replace(
            [float("inf"), -float("inf")], float("nan"),
        )
        value = values.sum(min_count=1) if aggregation == "sum" else values.mean()
        return {
            "name": name,
            "label": label,
            "value": to_jsonable(value),
            "unit": unit,
            "aggregation": aggregation,
            "count": int(values.count()),
        }

    groups = {}
    for group, columns in CHART_GROUPS.items():
        groups[group] = [
            metric(col, pretty_name(col), work[col], infer_unit(col), agg_for_col(col))
            for col in columns if col in work
        ]
    if {"delivered_volume_mwh", "nominated_volume_mwh"}.issubset(work.columns):
        difference = work["delivered_volume_mwh"] - work["nominated_volume_mwh"]
        for name, label, values in [
            ("volume_balance_net", "Net imbalance", difference),
            ("volume_balance_surplus", "Total surplus", difference.clip(lower=0)),
            ("volume_balance_shortage", "Total shortage", -difference.clip(upper=0)),
        ]:
            groups["Volumes"].append({
                **metric(name, label, values, "MWh"),
                "supplementary": True,
                "description": "Delivered minus nominated; shortage is shown as a positive amount.",
            })

    if {"imbalance_long_eur_per_mwh", "imbalance_short_eur_per_mwh"}.issubset(work.columns):
        long = work["imbalance_long_eur_per_mwh"]
        short = work["imbalance_short_eur_per_mwh"]
        known = long.notna() & short.notna()
        # Match the RT2 band in the prices chart, counting original settlement
        # intervals rather than resampled graph points.
        rt2 = long.ne(short).where(known).astype(float)
        groups["Prices"].append({
            **metric("rt2_periods", "RT2 periods", rt2, "periods"),
            "supplementary": True,
            "description": "Original settlement periods where long and short imbalance prices differ.",
        })
    if "imbalance_total_revenue" in work:
        values = work["imbalance_total_revenue"]
        for suffix, label, positive in [
            ("positive", "Positive imbalance settlement", True),
            ("negative", "Negative imbalance settlement", False),
        ]:
            signed = values.clip(lower=0) if positive else values.clip(upper=0)
            groups["Revenue components"].append(
                metric(f"imbalance_{suffix}", label, signed, "EUR"),
            )

    labels = {
        "wind_potential": "Wind potential (AAP)",
        "technically_available": "Technically available",
        "effective_cap": "Effective cap",
        "actual_output": "Actual output (SCADA)",
        "supplier_setpoint": "Supplier power setpoint",
    }
    valid = valid_scada_mask(work)
    energy_columns = {
        "wind_potential": "scada_wind_potential_energy_mwh",
        "technically_available": "scada_technically_available_energy_mwh",
        "effective_cap": "scada_effective_cap_energy_mwh",
        "actual_output": "scada_actual_energy_mwh",
    }
    groups["SCADA production envelope"] = [
        metric(
            col, labels[key],
            work.loc[valid, energy_columns[key]] if key in energy_columns
            # Supplier setpoints have no stored energy column. Each source row
            # represents one 15-minute settlement interval (kW → MWh).
            else work.loc[valid, col] * 0.25 / 1000,
            "MWh",
        )
        for key, col in {**SCADA_POWER_COLUMNS, **SCADA_OPTIONAL_POWER_COLUMNS}.items()
        if col in work and (key not in energy_columns or energy_columns[key] in work)
    ]
    if start is None and not work.empty:
        start = work[time_col].min()
    if end is None and not work.empty:
        end = work[time_col].max()
    return {
        "start": to_jsonable(start),
        "end": to_jsonable(end),
        "rows": len(work),
        "groups": groups,
    }
