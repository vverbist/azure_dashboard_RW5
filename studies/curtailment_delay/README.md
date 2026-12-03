# Curtailment timing study

Standalone analysis scripts live in `scripts/`. Methods, assumptions, scenario
options, and Spyder instructions are in
[`../../docs/curtailment_delay_analysis.md`](../../docs/curtailment_delay_analysis.md).

Run from the repository root:

```powershell
uv run python studies/curtailment_delay/scripts/analyze_curtailment_delay.py
uv run python studies/curtailment_delay/scripts/analyze_zero_nomination_curtailment.py
```

The first estimates the settlement effect of receiving curtailment setpoints
earlier; the second examines curtailment actions during zero-nomination blocks.
Both read local market and SCADA files and write local analysis outputs.
They do not publish to Azure or control the turbine.

Shared retrieval remains at `scripts/fetch_scada_1min.py`. Existing data stays at
`data/analysis/curtailment_delay/scada_1min/`, `data/daily/`, and
`data/analysis/curtailment_delay/results/`. The moved scripts resolve paths from
their own locations, including when opened in Spyder.
