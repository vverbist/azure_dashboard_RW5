const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function monthKey(label) {
  const match = /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) (\d{4})$/.exec(label);
  return match ? `${match[2]}-${String(MONTHS.indexOf(match[1]) + 1).padStart(2, "0")}` : null;
}

export function monthRange(key, bounds) {
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(key) || !bounds?.start || !bounds?.end) return null;
  const [year, month] = key.split("-").map(Number);
  const lastDay = new Date(Date.UTC(year, month, 0)).getUTCDate();
  const start = `${key}-01` > bounds.start ? `${key}-01` : bounds.start;
  const end = `${key}-${lastDay}` < bounds.end ? `${key}-${lastDay}` : bounds.end;
  return start <= end ? { start, end } : null;
}
