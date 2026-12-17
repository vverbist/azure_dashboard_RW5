import { apiGet, isAbortError, loadDatasets } from "./api.js";
import {
  applyQuickPeriod,
  bindControlEvents,
  bindZoomSyncToggle,
  currentState,
  populateDatasetOptions,
  readControls,
  setupTabs,
  switchTab,
  switchAnalysisTab,
  updateDateBounds,
  updateQuickPeriodMonths,
  updateTimestampOptions,
} from "./controls.js";
import { bindElements, clearError, getElement, setStatus, showError } from "./dom.js";
import { escapeHtml } from "./formatters.js";
import { updateState } from "./state.js";
import { renderAssumptionStrip } from "./renderers/assumptions.js";
import {
  renderDataAvailability,
  renderScadaDataAvailability,
  renderSelectedPeriodScope,
} from "./renderers/context.js";
import { renderCompleteness } from "./renderers/completeness.js";
import { renderUserBadge } from "./renderers/user.js";
import { renderDownloads } from "./renderers/downloads.js";
import { renderKpis, renderNarrative } from "./renderers/kpis.js";
import { renderMonthly, renderMonthlyError } from "./renderers/monthly.js";
import {
  renderAnomalies,
  renderAnomaliesError,
} from "./renderers/anomalies.js";
import { renderTable, renderTableError } from "./renderers/tables.js";
import {
  renderScadaEnvelope,
  renderScadaEnvelopeError,
} from "./renderers/scada.js";
import { showChartEmpty } from "./charts/layout.js";
import { renderLineChart } from "./charts/lineChart.js";
import { renderAllTimeseries } from "./charts/timeseriesRouter.js";
import { renderWaterfall } from "./charts/waterfallChart.js";
import { renderOverviewCharts } from "./charts/overviewCharts.js";
import { bindMetricHelp } from "./metricHelp.js";
import { setRefreshState } from "./refreshState.js";

let initialized = false;
let catalogReady = false;
let refreshToken = 0;
let activeRefreshController = null;
let lastTimeseriesResults = [];
let lastScadaEnvelope = null;

const EVENT_WINDOW_PADDING_HOURS = 2;

function renderSynchronizedTimeseries(results, options = {}) {
  const additionalCharts = lastScadaEnvelope?.available
    ? [{ id: "scada-envelope-chart", payload: lastScadaEnvelope }]
    : [];
  renderAllTimeseries(results, { ...options, additionalCharts });
}

function beginRefresh() {
  if (activeRefreshController) {
    activeRefreshController.abort();
  }

  activeRefreshController = new AbortController();
  refreshToken += 1;

  return {
    token: refreshToken,
    signal: activeRefreshController.signal,
  };
}

function isCurrentRefresh(token) {
  return token === refreshToken;
}

async function loadDashboardData(signal) {
  const [dashboard, ...overview] = await Promise.allSettled([
    apiGet("/api/dashboard", {}, { signal }),
    apiGet("/api/timeseries", { chart_group: "Volumes", resampling_rule: "D" }, { signal }),
    apiGet("/api/timeseries", { chart_group: "Revenue components", resampling_rule: "D" }, { signal }),
  ]);
  if (dashboard.status === "rejected") throw dashboard.reason;
  return { ...dashboard.value.sections, overview };
}

function resultValue(result) {
  return result.status === "fulfilled" ? result.value : null;
}

function resultMessage(prefix, result) {
  const reason =
    result?.reason?.message || result?.reason || result?.error || "";
  return reason ? `${prefix}: ${reason}` : prefix;
}

function countOptionalFailures(results) {
  const coreFailures = [
    results.monthly,
    results.revenueBridge,
    results.strike,
    results.anomalies,
    results.quality,
    results.scada,
  ].filter((result) => result?.status === "rejected").length;
  const timeseriesFailures = (results.timeseries || []).filter(
    (result) => result.status === "rejected",
  ).length;

  return coreFailures + timeseriesFailures + (results.overview || []).filter((item) => item.status === "rejected").length;
}

function renderSummary(summary) {
  renderDataAvailability(summary.context?.data_available_through);
  renderCompleteness(summary.context?.completeness);
  renderSelectedPeriodScope(summary.context);
  renderAssumptionStrip(currentState(), summary.commercial_basis);
  renderKpis(summary.headline_kpis);
  renderNarrative(summary.executive_narrative);
  renderTable(
    "commercial-table",
    summary.commercial_breakdown?.formatted || [],
  );
  renderDownloads("summary-downloads", [
    { label: "Filtered data", path: "/api/downloads/filtered-data" },
    { label: "Summary table", path: "/api/downloads/summary-table" },
    { label: "Variance table", path: "/api/downloads/variance-table" },
  ]);
}

function renderRevenueBridge(result) {
  if (result.status === "fulfilled") {
    renderWaterfall(
      "revenue-bridge-chart",
      "Revenue bridge",
      result.value.components,
    );
    return;
  }

  showChartEmpty(
    "revenue-bridge-chart",
    resultMessage("Could not load revenue bridge", result),
  );
}

function renderStrikeExposure(result) {
  if (result.status === "fulfilled") {
    renderLineChart(
      "strike-chart",
      "EPEX price versus strike price",
      result.value,
      "EUR/MWh",
    );
    renderTable("strike-table", result.value.summary || []);
    return;
  }

  showChartEmpty(
    "strike-chart",
    resultMessage("Could not load strike-price exposure", result),
  );
  renderTableError(
    "strike-table",
    resultMessage("Could not load strike-price table", result),
  );
}

function renderQuality(result) {
  if (result.status === "fulfilled") {
    const quality = result.value;
    renderTable("quality-table", quality.data_quality_checks || []);
    renderTable("assumptions-table", quality.selected_assumptions || []);
    renderTable("recognized-table", quality.recognized_columns || []);
    updateTimestampOptions(quality.timestamp_columns || []);
    return;
  }

  renderTableError(
    "quality-table",
    resultMessage("Could not load data quality checks", result),
  );
  renderTableError(
    "assumptions-table",
    resultMessage("Could not load selected assumptions", result),
  );
  renderTableError(
    "recognized-table",
    resultMessage("Could not load recognized columns", result),
  );
}

function paddedLocalIso(value, paddingHours) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  date.setHours(date.getHours() + paddingHours);

  return [
    date.getFullYear(),
    String(date.getMonth() + 1).padStart(2, "0"),
    String(date.getDate()).padStart(2, "0"),
  ].join("-") + `T${[
    String(date.getHours()).padStart(2, "0"),
    String(date.getMinutes()).padStart(2, "0"),
    String(date.getSeconds()).padStart(2, "0"),
  ].join(":")}`;
}

function renderInspectionStrip() {
  const target = getElement("inspection-strip");
  const inspection = currentState().activeInspection;

  if (!inspection) {
    target.hidden = true;
    target.innerHTML = "";
    return;
  }

  target.hidden = false;
  target.innerHTML = `
    <strong>Inspecting ${escapeHtml(inspection.type || "anomaly event")}</strong>
    <span>${escapeHtml(inspection.start)} to ${escapeHtml(inspection.end)}</span>
    <button class="clear-inspection-button" type="button">Clear zoom</button>
  `;
  target.querySelector(".clear-inspection-button")?.addEventListener("click", () => {
    updateState({ activeInspection: null });
    renderInspectionStrip();
    renderSynchronizedTimeseries(lastTimeseriesResults, {
      timestampColumn: currentState().timestamp_col,
    });
  });
}

function inspectAnomalyEvent(event) {
  const { start, end, type } = event.detail || {};
  const zoomStart = paddedLocalIso(start, -EVENT_WINDOW_PADDING_HOURS);
  const zoomEnd = paddedLocalIso(end, EVENT_WINDOW_PADDING_HOURS);

  if (!zoomStart || !zoomEnd) return;

  updateState({
    activeInspection: { start, end, type, zoomStart, zoomEnd },
  });
  switchTab("analysis");
  switchAnalysisTab("analysis-charts");
  setStatus(`Inspecting ${type || "anomaly event"}`);
  renderInspectionStrip();
  renderSynchronizedTimeseries(lastTimeseriesResults, {
    timestampColumn: currentState().timestamp_col,
    inspectionWindow: currentState().activeInspection,
  });

  getElement("timeseries-plots").scrollIntoView({
    behavior: "smooth",
    block: "start",
  });
}

export async function refreshDashboard() {
  const refresh = beginRefresh();

  clearError();
  setRefreshState("loading");

  try {
    if (!catalogReady) {
      const datasetPayload = await loadDatasets({ signal: refresh.signal });
      if (!isCurrentRefresh(refresh.token)) return;
      populateDatasetOptions(datasetPayload);
      updateQuickPeriodMonths(datasetPayload.default_context);
      catalogReady = true;
    }
    applyQuickPeriod();
    const requested = readControls();
    const results = await loadDashboardData(refresh.signal);

    if (!isCurrentRefresh(refresh.token)) return;

    if (results.summary.status === "rejected") {
      throw new Error(resultMessage("Could not load summary", results.summary));
    }

    const summary = resultValue(results.summary);
    updateDateBounds(summary);

    if (results.monthly.status === "fulfilled") {
      const periodChanged = updateQuickPeriodMonths(results.monthly.value);
      if (periodChanged) {
        await refreshDashboard();
        return;
      }
      renderMonthly(results.monthly.value);
    } else {
      renderMonthlyError(
        resultMessage("Could not load monthly overview", results.monthly),
      );
    }

    renderSummary(summary);
    renderOverviewCharts(results.overview);
    renderRevenueBridge(results.revenueBridge);
    renderStrikeExposure(results.strike);
    if (results.scada.status === "fulfilled") {
      lastScadaEnvelope = results.scada.value.selected_period;
      renderScadaDataAvailability(results.scada.value.data_available_through);
      renderScadaEnvelope(lastScadaEnvelope);
    } else {
      lastScadaEnvelope = null;
      renderScadaDataAvailability(null);
      renderScadaEnvelopeError(
        resultMessage("Could not load SCADA production envelope", results.scada),
      );
    }

    if (results.anomalies.status === "fulfilled") {
      renderAnomalies(results.anomalies.value);
    } else {
      renderAnomaliesError(
        resultMessage("Could not load anomaly tables", results.anomalies),
      );
    }

    lastTimeseriesResults = results.timeseries;
    renderInspectionStrip();
    renderSynchronizedTimeseries(results.timeseries, {
      timestampColumn: currentState().timestamp_col,
      inspectionWindow: currentState().activeInspection,
    });
    renderQuality(results.quality);

    const optionalFailures = countOptionalFailures(results);
    setRefreshState(optionalFailures ? "warning" : "ready", {
      scope: `${requested.start_date} to ${requested.end_date}`,
      failures: optionalFailures,
    });
  } catch (error) {
    if (isAbortError(error) || !isCurrentRefresh(refresh.token)) return;

    setRefreshState("error");
    showError(error.message || String(error));
  }
}

export async function init() {
  if (initialized) return;
  initialized = true;

  bindElements();
  bindMetricHelp();
  setupTabs();
  bindZoomSyncToggle();
  document.addEventListener("inspect-anomaly-event", inspectAnomalyEvent);
  bindControlEvents({ onRefresh: refreshDashboard, onDirty: () => {
    activeRefreshController?.abort();
    refreshToken += 1;
    clearError();
    setRefreshState("dirty");
  } });
  getElement("retry-refresh").addEventListener("click", () => {
    if (getElement("controls").reportValidity()) refreshDashboard();
  });

  // Best-effort: surface the signed-in user (Azure Easy Auth). Never blocks the dashboard.
  apiGet("/api/me")
    .then((me) => renderUserBadge(me))
    .catch(() => {});

  await refreshDashboard();
}

init();
