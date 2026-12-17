import { getElement, setStatus } from "./dom.js";

const RESULT_SELECTORS = "#kpis, #additional-kpis, .chart-frame, #timeseries-plots, .download-row, .table-wrap, #narrative, #assumption-strip, #inspection-strip";
let lastLoaded = "";

export function setRefreshState(state, { scope = "", failures = 0 } = {}) {
  const busy = state === "loading";
  const stale = ["loading", "dirty", "error"].includes(state);
  if (state === "ready" || state === "warning") lastLoaded = scope;
  const previous = lastLoaded ? ` Previous results (${lastLoaded}) remain visible but are not current.` : "";
  const messages = {
    loading: `Updating dashboard…${previous || " Results will appear when loading finishes."}`,
    dirty: `Settings changed. Refresh to apply them.${previous}`,
    error: `Could not update the dashboard. Retry to load the selected settings.${previous}`,
    warning: `Updated ${scope}; ${failures} section${failures === 1 ? "" : "s"} could not load. Retry to reload the dashboard.`,
    ready: `Updated ${scope}.`,
  };
  getElement("refresh-message").textContent = messages[state];
  getElement("refresh-feedback").dataset.state = state;
  getElement("retry-refresh").hidden = !["error", "warning", "dirty"].includes(state);
  getElement("retry-refresh").textContent = state === "dirty" ? "Apply changes" : "Retry refresh";
  document.querySelectorAll(".tab-panel").forEach((panel) => panel.setAttribute("aria-busy", String(busy)));
  document.querySelectorAll(RESULT_SELECTORS).forEach((element) => {
    element.inert = stale;
    element.classList.toggle("results-stale", stale);
  });
  document.querySelectorAll('button[type="submit"]').forEach((button) => {
    if (button.form?.id !== "controls") return;
    button.dataset.idleLabel ||= button.textContent.trim();
    button.disabled = busy;
    button.textContent = busy ? "Updating…" : button.dataset.idleLabel;
  });
  setStatus({ loading: "Updating…", dirty: "Changes not applied", error: "Refresh failed", warning: "Updated with warnings", ready: "Up to date" }[state]);
}
