import { CONTROL_IDS, getElement } from "./dom.js";
import { resizeChartsIn } from "./charts/layout.js";
import { escapeHtml, asDateInput, timestampLabel } from "./formatters.js";
import {
  getState,
  getStateValue,
  setStateValue,
  updateState,
} from "./state.js";
import { parseNumberInput } from "./validation.js";
import { reportingOptions, reportingDates, lastFullMonth, currentMonth, currentCalendarYear } from "./reportingPeriods.js";

const NUMERIC_CONTROLS = {
  greenchoice_afslag_percentage: {},
  greenchoice_afslag_floor: {},
  gvo_value: {},
  strike_price: {},
  row_count: { integer: true },
};

function readControlValue(id) {
  const element = getElement(id);

  if (NUMERIC_CONTROLS[id]) {
    return parseNumberInput(
      element.value,
      getStateValue(id),
      NUMERIC_CONTROLS[id],
    );
  }

  return element.value;
}

export function readControls() {
  const nextValues = {};

  CONTROL_IDS.forEach((id) => {
    nextValues[id] = readControlValue(id);
  });

  return updateState(nextValues);
}

export function writeControl(id, value) {
  setStateValue(id, value);

  const element = getElement(id);
  if (element) element.value = value ?? "";
}

function setDateLimits(bounds) {
  if (!bounds) return;

  ["start_date", "end_date"].forEach((id) => {
    const element = getElement(id);
    element.min = getStateValue("reporting_period") === "custom" ? "" : bounds.start;
    element.max = getStateValue("reporting_period") === "custom" ? "" : bounds.end;
  });
}

export function updateDateBounds(summary) {
  const coverage = summary?.context?.reporting_coverage;
  if (coverage) {
    updateState({ dataBounds: coverage.available_start && coverage.available_end
      ? { start: coverage.available_start, end: coverage.available_end } : null });
    setDateLimits(getStateValue("fullBounds"));
    return;
  }
  const period = summary?.context?.period || "";
  const matches = period.match(/(\d{4}-\d{2}-\d{2}).*to\s+(\d{4}-\d{2}-\d{2})/);

  if (!matches) return;

  const dataBounds = { start: matches[1], end: matches[2] };
  const state = updateState({ dataBounds });
  setDateLimits(state.fullBounds || dataBounds);
}

export function applyQuickPeriod() {
  const state = readControls();

  if (state.reporting_period === "custom") {
    updateState({ fullBounds: { start: state.start_date, end: state.end_date } });
    return;
  }

  if (state.quick_period === "All data") {
    writeControl("start_date", state.fullBounds?.start || "");
    writeControl("end_date", state.fullBounds?.end || "");
    return;
  }

  if (state.quick_period === "Current month") {
    const dates = currentMonth(state.fullBounds);
    if (dates) {
      writeControl("start_date", dates.start);
      writeControl("end_date", dates.end);
    } else {
      writeControl("quick_period", "All data");
      writeControl("start_date", state.fullBounds?.start || "");
      writeControl("end_date", state.fullBounds?.end || "");
    }
    return;
  }

  if (state.quick_period === "Last full month" && state.fullBounds?.end) {
    const dates = lastFullMonth(state.fullBounds, state.dataBounds?.end || state.latestAvailable);
    writeControl("start_date", dates.start);
    writeControl("end_date", dates.end);
    return;
  }

  if (state.quick_period.startsWith("month:")) {
    const selected = state.monthPeriods.find(
      (month) => month.value === state.quick_period,
    );

    if (selected) {
      writeControl("start_date", selected.start);
      writeControl("end_date", selected.end);
    }
  }
}

export function updateQuickPeriodMonths(monthly) {
  const monthValues =
    monthly?.months || (monthly?.chart_data?.rows || []).map((row) => row.Month);
  const months = monthValues
    .filter((month) => /^\d{4}-\d{2}$/.test(month))
    .map((month) => {
      const [year, monthNumber] = month.split("-").map(Number);
      const start = `${month}-01`;
      const endDate = new Date(year, monthNumber, 0);
      const end = asDateInput(endDate);
      const label = new Intl.DateTimeFormat("en", {
        month: "long",
        year: "numeric",
      }).format(new Date(year, monthNumber - 1, 1));

      return { value: `month:${month}`, label, start, end };
    });

  const patch = { monthPeriods: months };

  if (getStateValue("reporting_period")) {
    // Reporting bounds include dates whose data has not arrived yet.
  } else if (monthly?.start_date && monthly?.end_date) {
    patch.fullBounds = {
      start: monthly.start_date,
      end: monthly.end_date,
    };
  } else if (months.length) {
    patch.fullBounds = {
      start: months[0].start,
      end: months[months.length - 1].end,
    };
  }

  const state = updateState(patch);

  if (state.fullBounds) {
    setDateLimits(state.fullBounds);
  }

  const quickPeriod = getElement("quick_period");
  const current = quickPeriod.value;
  const fixed = [
    { value: "Current month", label: "Current month (to date)" },
    { value: "All data", label: "Entire reporting period" },
    { value: "Last full month", label: "Last full month" },
    ...months,
    { value: "Custom range", label: "Custom range" },
  ];

  quickPeriod.innerHTML = fixed
    .map(
      (item) =>
        `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`,
    )
    .join("");
  quickPeriod.value = fixed.some((item) => item.value === current)
    ? current
    : "All data";
  setStateValue("quick_period", quickPeriod.value);

  const before = getState();
  if (
    quickPeriod.value === "Current month" ||
    quickPeriod.value === "Last full month" ||
    quickPeriod.value.startsWith("month:")
  ) {
    applyQuickPeriod();
  }
  const after = getState();
  return before.start_date !== after.start_date || before.end_date !== after.end_date;
}

export function updateTimestampOptions(options) {
  if (!options.length) return;

  const timestampControl = getElement("timestamp_col");
  const current = timestampControl.value;
  const ams = options.includes("timestamp_Ams") ? ["timestamp_Ams"] : [];
  const utc = ["timestamp_UTC", "timestamp_utc", "timestamp"].find((option) =>
    options.includes(option),
  );
  const timezoneOptions = [...ams, ...(utc ? [utc] : [])];
  const usableOptions = timezoneOptions.length ? timezoneOptions : options;

  timestampControl.innerHTML = usableOptions
    .map(
      (option) =>
        `<option value="${escapeHtml(option)}">${escapeHtml(timestampLabel(option))}</option>`,
    )
    .join("");
  timestampControl.value = usableOptions.includes(current)
    ? current
    : usableOptions[0];
  setStateValue("timestamp_col", timestampControl.value);
}

export function populateDatasetOptions(data) {
  const datasets = data.datasets || [];
  const datasetControl = getElement("dataset");

  datasetControl.innerHTML = datasets
    .map(
      (name) =>
        `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`,
    )
    .join("");
  datasetControl.value = data.default_dataset || datasets[0] || "";
  setStateValue("dataset", datasetControl.value);
  const options = reportingOptions(data.reporting_years || [], data.default_context?.end_date);
  getElement("reporting_period").innerHTML = options.map((item) =>
    `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`).join("");
  setStateValue("latestAvailable", data.default_context?.end_date);
  writeControl("reporting_period", `calendar:${currentCalendarYear()}`);
  applyReportingPeriod();
}

function applyReportingPeriod() {
  const state = readControls();
  const bounds = reportingDates(state.reporting_period, state.latestAvailable);
  updateState({ fullBounds: bounds, dataBounds: null, monthPeriods: [], activeInspection: null });
  writeControl("quick_period", currentMonth(bounds) ? "Current month" : "All data");
  getElement("quick_period").disabled = state.reporting_period === "custom";
  if (bounds) {
    writeControl("start_date", bounds.start);
    writeControl("end_date", bounds.end);
  }
  setDateLimits(bounds || { start: "", end: "" });
  applyQuickPeriod();
}

export function setupTabs() {
  document.querySelectorAll(".tab-button").forEach((button) => {
    button.addEventListener("click", () => {
      switchTab(button.dataset.tab);
    });
  });
}

export function switchTab(tabId) {
  const button = document.querySelector(`.tab-button[data-tab="${tabId}"]`);
  const panel = getElement(tabId);

  document
    .querySelectorAll(".tab-button")
    .forEach((item) => item.classList.remove("active"));
  document
    .querySelectorAll(".tab-panel")
    .forEach((item) => item.classList.remove("active"));

  if (button) button.classList.add("active");
  panel.classList.add("active");

  // The panel was display:none until now; resize its charts once layout settles so they
  // fill the newly-visible width instead of staying at their hidden (near-zero) size.
  requestAnimationFrame(() => resizeChartsIn(panel));
}

export function bindControlEvents({ onRefresh }) {
  getElement("reporting_period").addEventListener("change", () => {
    applyReportingPeriod();
    onRefresh();
  });
  getElement("controls").addEventListener("submit", (event) => {
    event.preventDefault();
    onRefresh();
  });

  getElement("quick_period").addEventListener("change", () => {
    applyQuickPeriod();
    onRefresh();
  });

  getElement("timestamp_col").addEventListener("change", onRefresh);

  getElement("start_date").addEventListener("change", () => {
    writeControl("reporting_period", "custom");
    getElement("quick_period").disabled = true;
    setDateLimits({ start: "", end: "" });
    writeControl("quick_period", "Custom range");
  });

  getElement("end_date").addEventListener("change", () => {
    writeControl("reporting_period", "custom");
    getElement("quick_period").disabled = true;
    setDateLimits({ start: "", end: "" });
    writeControl("quick_period", "Custom range");
  });

  getElement("dataset").addEventListener("change", () => {
    updateState({
      dataBounds: null,
      fullBounds: null,
      monthPeriods: [],
    });
    writeControl("quick_period", "Last full month");
    writeControl("start_date", "");
    writeControl("end_date", "");
    onRefresh();
  });
}

export function bindZoomSyncToggle() {
  const syncToggle = getElement("sync-chart-zoom");
  const autoScaleToggle = getElement("autoscale-y-on-zoom");
  setStateValue("syncChartZoom", syncToggle.checked);
  setStateValue("autoScaleYOnZoom", autoScaleToggle.checked);

  syncToggle.addEventListener("change", () => {
    setStateValue("syncChartZoom", syncToggle.checked);
  });

  autoScaleToggle.addEventListener("change", () => {
    setStateValue("autoScaleYOnZoom", autoScaleToggle.checked);
  });
}

export function currentState() {
  return getState();
}
