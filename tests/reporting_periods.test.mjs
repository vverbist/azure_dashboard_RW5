import test from "node:test";
import assert from "node:assert/strict";
import { reportingDates, reportingOptions, lastFullMonth, currentMonth } from "../frontend/static/dashboard/reportingPeriods.js";

test("current month uses Amsterdam calendar dates, including the New Year boundary", () => {
  assert.deepEqual(currentMonth({ start: "2027-01-01", end: "2027-12-31" }, new Date("2026-12-31T23:30:00Z")),
    { start: "2027-01-01", end: "2027-01-01" });
  assert.deepEqual(currentMonth({ start: "2028-01-01", end: "2028-12-31" }, new Date("2028-02-15T12:00:00Z")),
    { start: "2028-02-01", end: "2028-02-15" });
});

test("current month stays inside the report and leaves historical reports available in full", () => {
  const now = new Date("2026-12-09T12:00:00Z");
  assert.deepEqual(currentMonth({ start: "2026-12-05", end: "2026-12-20" }, now),
    { start: "2026-12-05", end: "2026-12-09" });
  assert.equal(currentMonth({ start: "2025-01-01", end: "2025-12-31" }, now), null);
});

test("reporting options identify July–June explicitly and default to latest calendar year", () => {
  const options = reportingOptions([2026, 2027]);
  assert.equal(options[0].value, "calendar:2027");
  assert.equal(options.find((item) => item.value === "july:2026").label, "2026–2027 · Jul–Jun");
});

test("rolling dates cover completed months across New Year and leap years", () => {
  assert.deepEqual(reportingDates("rolling", "2027-01-02"), { start: "2026-01-01", end: "2026-12-31" });
  assert.deepEqual(reportingDates("rolling", "2028-02-29"), { start: "2027-03-01", end: "2028-02-29" });
});

test("January shortcut falls back to available January data", () => {
  assert.deepEqual(lastFullMonth({ start: "2027-01-01", end: "2027-12-31" }, "2027-01-05"),
    { start: "2027-01-01", end: "2027-01-05" });
});

test("last full month stays within the report and works across a year boundary", () => {
  assert.deepEqual(lastFullMonth({ start: "2026-07-01", end: "2027-06-30" }, "2027-01-05"),
    { start: "2026-12-01", end: "2026-12-31" });
});

test("a fully published December is the last full month in a historical calendar year", () => {
  assert.deepEqual(lastFullMonth({ start: "2026-01-01", end: "2026-12-31" }, "2027-01-05"),
    { start: "2026-12-01", end: "2026-12-31" });
});

test("quick month refresh uses reporting coverage rather than the narrowed summary range", async () => {
  const { updateState } = await import("../frontend/static/dashboard/state.js");
  const { CONTROL_IDS } = await import("../frontend/static/dashboard/dom.js");
  const { applyQuickPeriod, updateDateBounds, currentState } = await import("../frontend/static/dashboard/controls.js");
  const values = { dataset: "", reporting_period: "july:2026", quick_period: "Last full month", timestamp_col: "timestamp_Ams",
    start_date: "2026-07-01", end_date: "2027-06-30", resampling_rule: "Original",
    greenchoice_afslag_percentage: "17", greenchoice_afslag_floor: "10", gvo_value: "0", strike_price: "0", row_count: "10" };
  const elements = Object.fromEntries(CONTROL_IDS.map((id) => [id, { value: values[id] }]));
  globalThis.document = { getElementById: (id) => elements[id], body: { contains: () => true } };
  updateState({ ...values, fullBounds: { start: "2026-07-01", end: "2027-06-30" }, dataBounds: null, latestAvailable: "2027-01-05" });
  applyQuickPeriod();
  const summary = { context: { period: "2026-12-01 to 2026-12-31", reporting_coverage: {
    available_start: "2026-07-01", available_end: "2027-01-05" } } };
  for (let i = 0; i < 3; i += 1) {
    updateDateBounds(summary);
    applyQuickPeriod();
    assert.equal(currentState().start_date, "2026-12-01");
    assert.equal(currentState().end_date, "2026-12-31");
  }
  delete globalThis.document;
});
