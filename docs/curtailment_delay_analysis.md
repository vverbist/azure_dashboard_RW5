# Curtailment start-delay analysis

## Scope

The analysis scripts are grouped in
[`studies/curtailment_delay/`](../studies/curtailment_delay/README.md).
The shared SCADA fetcher remains in `scripts/` for use by multiple studies.

This standalone analysis estimates the imbalance-settlement effect of receiving
curtailment-start setpoints earlier. It does not use the dashboard and does not
read from or write to Azure Blob Storage.

The interactive default period is 1 January through 16 August 2026, the latest
complete local market day when this analysis was prepared. Curtailment starts
are tested with delays from zero through six minutes. Curtailment releases have
a separate delay parameter that defaults to zero because releases are received
on time.

## Local data

The fetcher requests only three one-minute mean SCADA signals:

- `P`: actual power in kW;
- `PSet1`: received power setpoint in kW;
- `AbstMaxP`: technically available power in kW.

Daily Parquet files are stored in:

```text
data/analysis/curtailment_delay/scada_1min/<year>/<YYYY-MM-DD>.parquet
```

The repository ignores `data/`, so these files remain a local working cache.

## Run from the project environment

Connect eCatcher before retrieving SCADA data:

```powershell
uv run python scripts/fetch_scada_1min.py --start 2026-01-01 --end 2026-08-16
```

Existing valid daily files are reused. Add `--refresh` only when a day should be
queried again deliberately.

Run the analysis:

```powershell
uv run python studies/curtailment_delay/scripts/analyze_curtailment_delay.py
```

Alternative scenarios can be passed explicitly:

```powershell
uv run python studies/curtailment_delay/scripts/analyze_curtailment_delay.py --start-delay 4 5 6 --end-delay 0
```

Results are written to:

```text
data/analysis/curtailment_delay/results/<start>_to_<end>/
```

`summary.csv` compares scenarios, `daily_results.csv` shows daily effects,
`interval_results.csv` contains the settlement calculation, and the Parquet
outputs retain the detailed one-minute calculations.

## Run interactively in Spyder

The existing `energylib` environment already contains Spyder and the required
analysis packages. Launch:

```text
C:\Users\VictorVerbist\miniforge3\envs\energylib\Scripts\spyder.exe
```

Open `studies/curtailment_delay/scripts/analyze_curtailment_delay.py`. The editable parameters are in the
first `# %%` cell. Running the complete file leaves these DataFrames in Spyder's
Variable Explorer:

- `summary`;
- `daily_results`;
- `interval_results`;
- `minute_results`;
- `setpoint_changes`;
- `data_quality`.

The file derives the project and data paths from its own location, so it does
not depend on Spyder's current working directory.

## Calculation

For every one-minute timestamp, the analysis looks ahead by the selected start
delay. If the future `PSet1` is lower than the current `PSet1`, that lower
setpoint is applied to the earlier minute. With an end delay of zero, future
setpoint increases are not shifted.

For an earlier reduction:

```text
counterfactual power = min(observed P, shifted PSet1, AbstMaxP)
```

The one-minute power difference is converted to MWh and summed into the
corresponding 15-minute settlement interval. This SCADA difference is added to
the actual settlement-metered delivered volume. Nomination and EPEX revenue are
unchanged; long/short imbalance volume and revenue are recalculated using the
existing interval prices.

This estimates imbalance-settlement impact only. It does not include separate
curtailment compensation, redispatch payments, contractual penalties, or other
settlement components that are absent from the local market files.
