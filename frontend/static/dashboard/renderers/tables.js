import { getElement } from "../dom.js";
import { escapeHtml, formatCell } from "../formatters.js";
import { monthKey } from "../monthNavigation.js";
import { metricHelpButton } from "../metricHelp.js";

export function monthlyColumns(row = {}) {
  const keys = Object.keys(row);
  const totals = new Set(["YTD", "YTD total", "Period total"]);
  return [keys[0], ...keys.slice(1).filter((key) => totals.has(key)),
    ...keys.slice(1).filter((key) => !totals.has(key)).reverse()]
    .filter(Boolean).map((key, index) => ({ key, label: key,
      sticky: index === 0, month: monthKey(key), className: totals.has(key) ? "period-total" : "" }));
}

function renderStructuredCell(content) {
  if (content?.type === "stacked") {
    const secondary =
      content.secondaryText === null || content.secondaryText === undefined
        ? ""
        : `<span class="table-cell-secondary">${escapeHtml(content.secondaryText)}</span>`;
    return `<span class="table-cell-stack"><span class="table-cell-primary">${escapeHtml(formatCell(content.primaryText))}</span>${secondary}</span>`;
  }
  return escapeHtml(formatCell(content?.text));
}

export function renderEmptyState(targetOrId, message) {
  const target =
    typeof targetOrId === "string" ? getElement(targetOrId) : targetOrId;
  target.innerHTML = `<div class="empty-state">${escapeHtml(message)}</div>`;
}

export function renderTable(targetId, rows, options = {}) {
  const target = getElement(targetId);
  const tableClass = options.tableClass || "";
  const rowClassName = options.rowClassName || (() => "");
  const hiddenColumns = new Set(options.hiddenColumns || []);
  const extraColumns = options.extraColumns || [];
  const renderCellContent = options.renderCellContent;
  const renderCell =
    options.renderCell ||
    ((row, col) => escapeHtml(formatCell(row[col])));

  if (!rows || !rows.length) {
    renderEmptyState(target, "No data available.");
    return;
  }

  // An explicit `columns` list takes full control of which columns show and
  // in what order, bypassing the automatic key discovery below.
  const allColumns = options.columns
    ? options.columns.map((col) => ({
        key: col.key,
        label: col.label || col.key,
        render: col.render,
        extra: Boolean(col.render),
        sticky: Boolean(col.sticky),
        className: col.className || "",
        month: col.month,
      }))
    : [
        ...Object.keys(rows[0])
          .filter((col) => !hiddenColumns.has(col))
          .map((key) => ({ key, label: key, extra: false })),
        ...extraColumns.map((col) => ({
          key: col.key,
          label: col.label || col.key,
          render: col.render || (() => ""),
          extra: true,
        })),
      ];
  const cellClass = (col) => [col.sticky ? "sticky-col" : "", col.className || ""].filter(Boolean).join(" ");
  target.innerHTML = `
    <div class="table-wrap" tabindex="0" role="region" aria-label="${escapeHtml(options.label || "Data table; scroll to see more columns")}">
      <table${tableClass ? ` class="${escapeHtml(tableClass)}"` : ""}>
        <thead><tr>${allColumns.map((col) => `<th scope="col" class="${escapeHtml(cellClass(col))}">${col.month ? `<button type="button" class="month-link" data-open-month="${escapeHtml(col.month)}" aria-label="Open ${escapeHtml(col.label)} overview">${escapeHtml(col.label)} <span aria-hidden="true">↗</span></button>` : escapeHtml(col.label)}</th>`).join("")}</tr></thead>
        <tbody>
          ${rows
            .map(
              (row) => `
            ${options.groupLabel?.(row) ? `<tr class="table-group-heading"><th scope="rowgroup" colspan="${allColumns.length}">${escapeHtml(options.groupLabel(row))}</th></tr>` : ""}
            <tr${rowClassName(row) ? ` class="${escapeHtml(rowClassName(row))}"` : ""}>${allColumns.map((col, index) => `<td class="${escapeHtml(cellClass(col))}">${col.extra ? col.render(row) : renderCellContent ? renderStructuredCell(renderCellContent(row, col.key)) : renderCell(row, col.key)}${index === 0 && tableClass.includes("monthly-kpi-table") ? metricHelpButton(row[col.key]) : ""}</td>`).join("")}</tr>
          `,
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
}

export function renderTableError(targetId, message) {
  renderEmptyState(targetId, message);
}
