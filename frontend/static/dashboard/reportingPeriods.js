import { asDateInput } from "./formatters.js";

export function currentCalendarYear(now = new Date()) {
  return Number(new Intl.DateTimeFormat("en", { timeZone: "Europe/Amsterdam", year: "numeric" }).format(now));
}

export function reportingOptions(years, latest = null) {
  const sorted = [...new Set([...years, currentCalendarYear()])].sort((a, b) => b - a);
  const julyYears = [...new Set(years.flatMap((year) => [year, year - 1]))].sort((a, b) => b - a);
  return [
    ...sorted.map((year) => ({ value: `calendar:${year}`, label: `${year} · Calendar year` })),
    ...julyYears.filter((year) => !latest || `${year}-07-01` <= latest)
      .map((year) => ({ value: `july:${year}`, label: `${year}–${year + 1} · Jul–Jun` })),
    { value: "rolling", label: "Rolling 12 completed months" },
    { value: "custom", label: "Custom dates" },
  ];
}

export function reportingDates(period, latest) {
  const [kind, yearText] = period.split(":");
  const year = Number(yearText);
  if (kind === "calendar") return { start: `${year}-01-01`, end: `${year}-12-31` };
  if (kind === "july") return { start: `${year}-07-01`, end: `${year + 1}-06-30` };
  if (period === "rolling" && latest) {
    const date = new Date(`${latest}T12:00:00`);
    const monthEnd = new Date(date.getFullYear(), date.getMonth() + 1, 0);
    const end = date.getDate() === monthEnd.getDate()
      ? monthEnd : new Date(date.getFullYear(), date.getMonth(), 0);
    const start = new Date(end.getFullYear() - 1, end.getMonth() + 1, 1);
    return { start: asDateInput(start), end: asDateInput(end) };
  }
  return null;
}

export function lastFullMonth(bounds, latest) {
  if (!latest || latest > bounds.end) latest = bounds.end;
  const max = new Date(`${latest || bounds.end}T12:00:00`);
  const monthEnd = new Date(max.getFullYear(), max.getMonth() + 1, 0);
  const end = max.getDate() === monthEnd.getDate()
    ? monthEnd : new Date(max.getFullYear(), max.getMonth(), 0);
  const start = new Date(end.getFullYear(), end.getMonth(), 1);
  // January-only exports and other short windows have no preceding month.
  if (asDateInput(end) < bounds.start) return { ...bounds, end: latest >= bounds.start && latest < bounds.end ? latest : bounds.end };
  return { start: asDateInput(start) < bounds.start ? bounds.start : asDateInput(start),
    end: asDateInput(end) > bounds.end ? bounds.end : asDateInput(end) };
}

export function currentMonth(bounds, now = new Date()) {
  if (!bounds) return null;
  const parts = new Intl.DateTimeFormat("en", {
    timeZone: "Europe/Amsterdam", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(now);
  const year = parts.find((part) => part.type === "year").value;
  const month = parts.find((part) => part.type === "month").value;
  const start = `${year}-${month}-01`;
  const day = parts.find((part) => part.type === "day").value;
  const end = `${year}-${month}-${day}`;
  if (end < bounds.start || start > bounds.end) return null;
  return { start: start < bounds.start ? bounds.start : start,
    end: end > bounds.end ? bounds.end : end };
}
