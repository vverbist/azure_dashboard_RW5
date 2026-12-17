import { getElement } from "../dom.js";
import { chartLayout, getPlotly, showChartEmpty } from "./layout.js";
import { SERIES_LABELS } from "./seriesLabels.js";

// Reuse the API's daily aggregation; never calculate financial values in the UI.
export function renderOverviewCharts(results = []) {
  [
    ["overview-production-chart", "Daily production", SERIES_LABELS.volumes.delivered, "MWh", "#9abc00"],
    ["overview-revenue-chart", "Daily revenue", SERIES_LABELS.revenue.total, "EUR", "#1673e6"],
  ].forEach(([id, title, label, unit, color], index) => {
    const result = results[index];
    const target = getElement(id);
    if (result?.status !== "fulfilled") {
      showChartEmpty(target, `Could not load ${title.toLowerCase()}.`);
      return;
    }
    const series = result.value.series?.find((item) => item.label === label);
    if (!series?.x?.length) {
      showChartEmpty(target, "No data available for the selected period.");
      return;
    }
    const plotly = getPlotly(target);
    if (!plotly) return;
    plotly.react(target, [{ type: "bar", name: label, x: series.x, y: series.y,
      marker: { color }, hovertemplate: `%{x|%d %b %Y}<br>%{y:,.2f} ${unit}<extra></extra>` }],
    { ...chartLayout(title, unit), showlegend: false }, { responsive: true, displaylogo: false });
  });
}
