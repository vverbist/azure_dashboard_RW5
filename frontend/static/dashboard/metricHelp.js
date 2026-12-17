import { escapeHtml } from "./formatters.js";

// Descriptions mirror app_core calculations; this module never calculates values.
export const METRIC_HELP = {
  "Delivered volume": "Metered electricity delivered during the period, summed in MWh. This is the denominator for total capture price.",
  "Nominated volume": "Electricity nominated for the day-ahead market, summed in MWh. This is the denominator for EPEX-only capture price.",
  "Total revenue": "Total recorded revenue for the period, including EPEX revenue and imbalance settlement cash flow. Missing data can make the displayed total incomplete; see Data quality.",
  "Total capture price": "Total revenue divided by total metered delivered volume, in €/MWh. This is a volume-weighted period result, not an average of interval capture prices. A missing or zero denominator produces an unavailable value.",
  "EPEX-only revenue": "Day-ahead revenue associated with nominated electricity, summed over the period.",
  "EPEX-only capture price": "EPEX revenue divided by nominated volume, in €/MWh. Its denominator differs from total capture price, which uses delivered volume.",
  "Greenchoice benchmark": "For each interval: the configured benchmark volume multiplied by max(EPEX price − discount + GvO value, 0). The discount is the larger of EPEX price × afslag percentage and the afslag floor. Analysis → Commercial assumptions shows the volume column and active terms. This is a benchmark, not additional actual revenue.",
  "Actual vs Greenchoice": "Actual total revenue minus the Greenchoice benchmark over the same period. Positive means actual revenue exceeds the benchmark. The result depends on the active commercial assumptions.",
  "Imbalance settlement cash flow": "The cash flow from imbalance settlement. The headline KPI uses total revenue minus EPEX revenue; the monthly metric sums the recorded imbalance settlement cash flow. This is different from the gain/loss against valuing all delivered energy at day-ahead prices.",
  "Imbalance gain/loss vs day-ahead": "For each interval: total revenue minus delivered volume × EPEX price, summed over the period. Positive means the actual result exceeded the day-ahead value of the electricity delivered.",
  "Imbalance volume short": "Recorded short imbalance volume, summed in MWh. Short means less electricity was delivered than nominated.",
  "Imbalance volume long": "Recorded long imbalance volume, summed in MWh. Long means more electricity was delivered than nominated.",
  "Below-strike revenue": "Nominated volume × EPEX price for intervals where EPEX is strictly below the configured strike price. This is revenue during those intervals, not a calculated revenue loss or compensation amount.",
  "Below-strike hours": "Number of 15-minute intervals where EPEX is strictly below the configured strike price, divided by four.",
  "SCADA data coverage": "Percentage of available period records with all required SCADA analysis values and without a frozen-signal flag. SCADA energy totals use only these valid intervals. This percentage does not measure missing whole dates; see reporting-period coverage.",
  "Average wind speed": "Mean SCADA wind speed over valid SCADA intervals, in m/s.",
  "Wind-potential energy": "SCADA wind-potential energy summed over valid intervals. Percentages in the SCADA table use this energy as their denominator.",
  "Technically available energy": "SCADA technically available energy summed over valid intervals, before the effective dispatch cap is applied.",
  "Effective-cap energy": "Energy corresponding to the effective SCADA production cap, summed over valid intervals. This reflects the technically available production and dispatch limits.",
  "Delivered energy": "Actual turbine output measured by SCADA, summed over valid SCADA intervals. It can differ from metered delivered volume used in financial reporting because the source and coverage differ.",
  "Technical loss": "Positive difference between wind-potential and technically available power, converted to energy and summed over valid SCADA intervals.",
  "Curtailment / EMS loss": "Positive difference between technically available power and the effective production cap, converted to energy and summed over valid SCADA intervals.",
  "Underperformance loss": "Positive difference between the effective production cap and actual turbine output, converted to energy and summed over valid SCADA intervals.",
  "Signal reconciliation adjustment": "Wind-potential energy minus actual SCADA output and the sum of positive technical, curtailment and underperformance losses. This reconciles the signals; it is not an additional positive loss.",
};
const ALIASES = { "Total capture": "Total capture price", "Valid SCADA coverage": "SCADA data coverage" };

export function metricHelpButton(label) {
  const key = ALIASES[label] || label;
  if (!Object.hasOwn(METRIC_HELP, key)) return "";
  return ` <button type="button" class="metric-help" data-metric-help="${escapeHtml(key)}" aria-label="Explain ${escapeHtml(label)}" aria-haspopup="dialog">?</button>`;
}

export function bindMetricHelp() {
  const dialog = document.getElementById("metric-help-dialog");
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-metric-help]");
    if (!button) return;
    const key = button.dataset.metricHelp;
    if (!Object.hasOwn(METRIC_HELP, key)) return;
    document.getElementById("metric-help-title").textContent = key;
    document.getElementById("metric-help-description").textContent = METRIC_HELP[key];
    dialog.showModal();
  });
  document.getElementById("close-metric-help").addEventListener("click", () => dialog.close());
}
