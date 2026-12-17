import test from "node:test";
import assert from "node:assert/strict";
import { monthKey, monthRange } from "../frontend/static/dashboard/monthNavigation.js";
import { monthlyColumns } from "../frontend/static/dashboard/renderers/tables.js";
import { metricHelpButton, METRIC_HELP } from "../frontend/static/dashboard/metricHelp.js";
import { setRefreshState } from "../frontend/static/dashboard/refreshState.js";

test("monthly headers link calendar months, never totals or metric names", () => {
  const columns = monthlyColumns({ KPI: "Delivered volume", "Jan 2026": "1 MWh", "Feb 2026": "2 MWh", "Period total": "3 MWh" });
  assert.deepEqual(columns.map((column) => column.month), [null, null, "2026-02", "2026-01"]);
  assert.equal(monthKey("Dec 2025"), "2025-12");
  assert.equal(monthKey("Unknown 2025"), null);
});

test("month navigation respects leap years, reporting edges and custom partial months", () => {
  assert.deepEqual(monthRange("2028-02", { start: "2027-07-01", end: "2028-06-30" }), { start: "2028-02-01", end: "2028-02-29" });
  assert.deepEqual(monthRange("2026-12", { start: "2026-12-05", end: "2026-12-17" }), { start: "2026-12-05", end: "2026-12-17" });
  assert.equal(monthRange("2026-06", { start: "2026-07-01", end: "2027-06-30" }), null);
  assert.equal(monthRange("2026-13", { start: "2026-01-01", end: "2026-12-31" }), null);
});

test("help covers distinct capture denominators and explains below-strike revenue", () => {
  assert.match(METRIC_HELP["Total capture price"], /metered delivered volume/);
  assert.match(METRIC_HELP["EPEX-only capture price"], /nominated volume/);
  assert.match(METRIC_HELP["Below-strike revenue"], /not a calculated revenue loss/);
  assert.match(metricHelpButton("Total capture"), /aria-haspopup="dialog"/);
  assert.equal(metricHelpButton("Unknown metric"), "");
});

test("refresh feedback prevents stale interactions and restores current results", () => {
  const elements = new Map();
  const make = () => ({ textContent: "", dataset: {}, hidden: false, disabled: false, inert: false, setAttribute(key, value) { this[key] = value; }, classList: { toggle() {} } });
  for (const id of ["status", "refresh-message", "refresh-feedback", "retry-refresh"]) elements.set(id, make());
  const result = make();
  const panel = make();
  const submit = { ...make(), textContent: "Refresh", form: { id: "controls" } };
  globalThis.document = {
    body: { contains: () => true },
    getElementById: (id) => elements.get(id),
    querySelectorAll: (selector) => selector === ".tab-panel" ? [panel] : selector === 'button[type="submit"]' ? [submit] : [result],
  };
  setRefreshState("ready", { scope: "2026-11-01 to 2026-11-30" });
  setRefreshState("loading");
  assert.equal(result.inert, true);
  assert.equal(submit.disabled, true);
  assert.equal(panel["aria-busy"], "true");
  assert.match(elements.get("refresh-message").textContent, /Previous results \(2026-11-01 to 2026-11-30\)/);
  setRefreshState("error");
  assert.equal(result.inert, true);
  assert.equal(elements.get("retry-refresh").hidden, false);
  assert.equal(submit.disabled, false);
  setRefreshState("dirty");
  assert.equal(result.inert, true);
  assert.equal(elements.get("retry-refresh").textContent, "Apply changes");
  setRefreshState("warning", { scope: "2026-12-01 to 2026-12-17", failures: 1 });
  assert.equal(result.inert, false);
  assert.match(elements.get("refresh-message").textContent, /1 section could not load/);
  setRefreshState("ready", { scope: "2026-12-01 to 2026-12-17" });
  assert.equal(elements.get("retry-refresh").hidden, true);
  assert.equal(submit.textContent, "Refresh");
  assert.equal(panel["aria-busy"], "false");
  delete globalThis.document;
});
