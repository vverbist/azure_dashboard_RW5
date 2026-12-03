import { getElement } from "../dom.js";
import { escapeHtml } from "../formatters.js";

function formatDataDate(value) {
  const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return null;

  const [, year, month, day] = match;
  const date = new Date(Number(year), Number(month) - 1, Number(day));
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
}

function renderAvailability(targetId, label, value, fallback) {
  const displayValue = formatDataDate(value) || fallback;
  getElement(targetId).innerHTML = `
    <span>${escapeHtml(label)}</span>
    <strong>${escapeHtml(displayValue)}</strong>
  `;
}

export function renderDataAvailability(value, fallback = "Unavailable") {
  renderAvailability(
    "data-available-through",
    "Data available through",
    value,
    fallback,
  );
}

export function renderScadaDataAvailability(value, fallback = "Unavailable") {
  renderAvailability(
    "scada-data-available-through",
    "SCADA available through",
    value,
    fallback,
  );
}

export function renderSelectedPeriodScope(context) {
  const rows = context?.rows?.toLocaleString?.() || context?.rows || 0;
  getElement("selected-period-scope").textContent =
    `Uses ${context?.period || "the selected range"} with ${rows} rows.`;
  const coverage = context?.reporting_coverage;
  const target = getElement("reporting-coverage");
  target.hidden = !coverage;
  if (!coverage) return;
  const requested = `${formatDataDate(coverage.requested_start)}–${formatDataDate(coverage.requested_end)}`;
  const available = coverage.available_start
    ? `${formatDataDate(coverage.available_start)}–${formatDataDate(coverage.available_end)}`
    : "No data in this period";
  const status = coverage.status === "complete" ? "Full interval coverage"
    : coverage.status === "unavailable" ? "No data available" : "Partial period · totals use available data";
  const missingYears = coverage.missing_years?.length
    ? ` Missing yearly files: ${coverage.missing_years.join(", ")}.` : "";
  target.textContent = `Reporting period: ${requested}. Data present: ${available}. ` +
    `${coverage.days_present} of ${coverage.expected_days} days; ${coverage.coverage_pct}% of expected 15-minute intervals. ` +
    `${status}.${missingYears} See Data quality for missing source values.`;
}
