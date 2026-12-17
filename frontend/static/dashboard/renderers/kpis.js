import { getElement } from "../dom.js";
import { escapeHtml } from "../formatters.js";
import { metricHelpButton } from "../metricHelp.js";

export function renderKpis(kpis) {
  const order = ["delivered_volume", "total_revenue", "total_capture", "actual_vs_greenchoice"];
  const primary = order.map((key) => (kpis || []).find((kpi) => kpi.key === key)).filter(Boolean);
  getElement("kpis").innerHTML = primary
    .map(
      (kpi) => `
      <article class="kpi-card">
        <div class="kpi-label">${escapeHtml(kpi.label)}${metricHelpButton(kpi.label)}</div>
        <div class="kpi-value">${escapeHtml(kpi.formatted)}</div>
        ${kpi.status ? `<div class="kpi-status">${escapeHtml(kpi.status)}</div>` : ""}
      </article>
    `,
    )
    .join("");
  getElement("additional-kpis").innerHTML = (kpis || [])
    .filter((kpi) => !order.includes(kpi.key))
    .map((kpi) => `<article class="kpi-card"><div class="kpi-label">${escapeHtml(kpi.label)}${metricHelpButton(kpi.label)}</div><div class="kpi-value">${escapeHtml(kpi.formatted)}</div>${kpi.status ? `<div class="kpi-status">${escapeHtml(kpi.status)}</div>` : ""}</article>`)
    .join("");
}

export function renderNarrative(items) {
  const node = getElement("narrative");

  if (!items || !items.length) {
    node.innerHTML =
      "<li>Not enough recognized columns to generate an executive summary.</li>";
    return;
  }

  node.innerHTML = items
    .map((item) => `<li>${escapeHtml(item.text)}</li>`)
    .join("");
}
