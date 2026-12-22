/** Monthly page use from stored readings. A month's count is its last reading
 * minus the previous month's last reading. */

export type UsageReading = {
  readAt: string;
  total: number | null;
  black: number | null;
  color: number | null;
};

export type MonthUsage = {
  month: string;
  total: number | null;
  black: number | null;
  color: number | null;
};

export function monthKey(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit" }).format(date);
  return parts.slice(0, 7);
}

export function monthlyUsage(readings: UsageReading[]): MonthUsage[] {
  const latest = new Map<string, UsageReading>();
  const ordered = [...readings].filter((reading) => monthKey(reading.readAt)).sort((a, b) => a.readAt.localeCompare(b.readAt));
  for (const reading of ordered) {
    latest.set(monthKey(reading.readAt), reading);
  }
  const months = [...latest.keys()].sort();
  return months.map((month, index) => {
    const current = latest.get(month);
    const previous = index > 0 ? latest.get(months[index - 1] ?? "") : undefined;
    return {
      month,
      total: used(previous?.total, current?.total),
      black: used(previous?.black, current?.black),
      color: used(previous?.color, current?.color),
    };
  });
}

function used(start: number | null | undefined, end: number | null | undefined): number | null {
  if (typeof start !== "number" || typeof end !== "number" || end < start) return null;
  return end - start;
}
