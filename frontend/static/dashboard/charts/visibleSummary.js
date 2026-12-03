import { urlFor } from "../api.js";
import { escapeHtml, timestampLabel } from "../formatters.js";
import { CHART_COLORS } from "./chartTheme.js";

const UPDATE_DELAY_MS = 140;

function displayTime(value) {
  return value ? String(value).replace("T", " ").slice(0, 16) : "—";
}

function displayValue(item, totalPeriods) {
  if (item.value === null || item.value === undefined) return "—";
  const currency = ["EUR", "€"].includes(item.unit);
  const number = Number(item.value).toLocaleString(undefined, {
    minimumFractionDigits: item.unit === "MWh" ? 1 : 0,
    maximumFractionDigits: currency || item.unit === "periods" ? 0 : item.unit === "MWh" ? 1 : 2,
  });
  if (item.name === "rt2_periods" && totalPeriods > 0) {
    const percentage = (100 * item.value / totalPeriods).toLocaleString(undefined, {
      maximumFractionDigits: 1,
    });
    return `${number} ${item.unit} (${percentage}%)`;
  }
  return currency ? `€${number}` : `${number} ${item.unit}`;
}

// One lifecycle per rendered explorer. Identical windows share a request, while
// each chart has its own debounce and revision so stale responses cannot win.
export function createVisibleSummaries(chartPayloads, options = {}) {
  const controller = new AbortController();
  const baseUrl = urlFor("/api/timeseries/aggregates");
  const cache = new Map();
  const charts = new Map();
  let disposed = false;

  function request(range) {
    const url = new URL(baseUrl);
    if (range && range !== "auto") {
      url.searchParams.set("visible_start", range[0]);
      url.searchParams.set("visible_end", range[1]);
    }
    const key = url.href;
    if (!cache.has(key)) {
      const promise = fetch(url, { signal: controller.signal }).then((response) => {
        if (!response.ok) throw new Error("Could not load visible-range totals.");
        return response.json();
      });
      cache.set(key, promise);
      promise.catch(() => cache.delete(key));
      if (cache.size > 12) cache.delete(cache.keys().next().value);
    }
    return cache.get(key);
  }

  function render(chart, payload) {
    const items = payload.groups[chart.group] || [];
    const byLabel = new Map(items.map((item) => [item.label, item]));
    const seen = new Set();
    const traces = [...(chart.element.data || [])];
    if (chart.group === "Prices") {
      traces.sort((a, b) => Number(b.name === "EPEX price") - Number(a.name === "EPEX price"));
    }
    function row(item, color) {
      return `<div class="visible-summary-row" title="${escapeHtml(item.description || "")}">
        <span class="visible-summary-label"><i style="background:${escapeHtml(color)}"></i>${escapeHtml(item.label)}</span>
        <strong>${escapeHtml(displayValue(item, payload.rows))}</strong>
      </div>`;
    }
    const rows = traces.flatMap((trace) => {
      const item = byLabel.get(trace.name);
      if (!item || trace.hoverinfo === "skip" || seen.has(trace.name)) return [];
      seen.add(trace.name);
      const color = trace.line?.color || trace.marker?.color || "#002B5C";
      return [row(item, color)];
    });
    const supplementaryColors = {
      volume_balance_net: CHART_COLORS.blueGreen,
      volume_balance_surplus: CHART_COLORS.green,
      volume_balance_shortage: CHART_COLORS.red,
      rt2_periods: CHART_COLORS.green,
    };
    items.filter((item) => item.supplementary).forEach((item) => {
      rows.push(row(item, supplementaryColors[item.name] || CHART_COLORS.blue));
    });
    const average = items.some((item) => item.aggregation === "mean");
    const aggregation = chart.group === "SCADA production envelope" ? "Cumulative energy" : average ? "Average" : "Total";
    chart.panel.innerHTML = `<h4>Visible range</h4>
      <p class="visible-summary-period">${escapeHtml(displayTime(payload.start))} –<br>${escapeHtml(displayTime(payload.end))}</p>
      <p class="visible-summary-caption">${aggregation} · ${escapeHtml(timestampLabel(options.timestampColumn))}</p>
      ${rows.join("") || '<p class="visible-summary-caption">No series available.</p>'}
      ${payload.rows ? "" : '<p class="visible-summary-caption">No data in this window.</p>'}`;
    chart.panel.setAttribute("aria-busy", "false");
  }

  function update(id, range) {
    const chart = charts.get(id);
    if (!chart || disposed) return;
    clearTimeout(chart.timer);
    const revision = ++chart.revision;
    chart.panel.setAttribute("aria-busy", "true");
    // Hide old numbers immediately, including while the user continues panning.
    chart.panel.innerHTML = '<h4>Visible range</h4><p class="visible-summary-caption">Updating…</p>';
    chart.timer = setTimeout(async () => {
      try {
        const payload = await request(range);
        if (!disposed && revision === chart.revision) render(chart, payload);
      } catch (error) {
        if (disposed || revision !== chart.revision) return;
        chart.panel.setAttribute("aria-busy", "false");
        chart.panel.innerHTML = '<h4>Visible range</h4><p class="visible-summary-caption">Totals unavailable.</p>';
      }
    }, UPDATE_DELAY_MS);
  }

  chartPayloads.forEach((payload, id) => {
    const element = document.getElementById(id);
    if (!element || !element.data?.length) return;
    const wrapper = document.createElement("div");
    wrapper.className = "chart-with-summary";
    element.replaceWith(wrapper);
    const panel = document.createElement("aside");
    panel.className = "visible-summary";
    panel.setAttribute("aria-label", `${payload.group} visible-range aggregates`);
    panel.setAttribute("aria-live", "polite");
    wrapper.append(element, panel);
    charts.set(id, { element, wrapper, panel, group: payload.group, revision: 0 });
    // Use the actual axis, including an anomaly inspection window if present.
    const axis = element.layout?.xaxis;
    update(id, axis?.autorange !== true && axis?.range ? axis.range : "auto");
    window.Plotly?.Plots?.resize(element)?.catch(() => {});
  });

  return {
    update,
    dispose() {
      disposed = true;
      controller.abort();
      charts.forEach((chart) => {
        clearTimeout(chart.timer);
        chart.wrapper.replaceWith(chart.element);
      });
    },
  };
}
