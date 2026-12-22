// Black, color and total counts. Unnamed extra counters are not treated as color.

export type Counts = { black: number | null; color: number | null; total: number | null };

const BLACK = new Set(["black", "bk", "k", "mono", "monochrome"]);
const COLOR = new Set(["color", "colour", "full color", "color pages"]);

export function splitMeters(meters: { label?: string; pages?: number }[] | null | undefined): Counts {
  let total: number | null = null;
  let black: number | null = null;
  let color: number | null = null;
  for (const meter of meters ?? []) {
    const label = (meter.label ?? "").trim().toLowerCase();
    const pages = meter.pages;
    if (typeof pages !== "number" || !Number.isInteger(pages) || pages < 0) continue;
    if (label === "total") total = pages;
    else if (BLACK.has(label)) black = black == null ? pages : black + pages;
    else if (COLOR.has(label)) color = color == null ? pages : color + pages;
  }
  if (black != null && color == null && total != null && total >= black) color = total - black;
  else if (color != null && black == null && total != null && total >= color) black = total - color;
  return { black, color, total };
}

export function countsFrom(source: {
  total_pages?: number | null;
  black_pages?: number | null;
  color_pages?: number | null;
  meters?: { label?: string; pages?: number }[] | null;
}): Counts {
  const split = splitMeters(source.meters);
  return {
    total: source.total_pages ?? split.total,
    black: source.black_pages ?? split.black,
    color: source.color_pages ?? split.color,
  };
}

export function pagesUsed(start: number | null, end: number | null): number | null {
  if (start == null || end == null || end < start) return null;
  return end - start;
}

/** Calendar day in US Eastern, which is how dealers talk about a billing day. */
export function calendarDay(value: string | Date = new Date(), timeZone = "America/New_York"): string {
  const date = typeof value === "string" ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
}

export function closestReading<T extends { read_at: string }>(readings: T[], periodDate: string): { row: T; estimated: boolean } | null {
  const target = Date.parse(`${periodDate}T12:00:00Z`);
  if (Number.isNaN(target)) return null;
  let best: T | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const row of readings) {
    const at = Date.parse(row.read_at);
    if (Number.isNaN(at)) continue;
    const distance = Math.abs(at - target);
    if (distance < bestDistance) {
      best = row;
      bestDistance = distance;
    }
  }
  if (!best) return null;
  return { row: best, estimated: calendarDay(best.read_at) !== periodDate };
}

export function billingDate(year: number, month: number, billingDay: number): string {
  const day = Math.min(Math.max(billingDay, 1), 28);
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

export function shiftMonth(year: number, month: number, delta: number): { year: number; month: number } {
  const index = year * 12 + (month - 1) + delta;
  return { year: Math.floor(index / 12), month: (index % 12) + 1 };
}

export type ReadingLike = {
  read_at: string;
  total_pages?: number | null;
  black_pages?: number | null;
  color_pages?: number | null;
  meters?: { label?: string; pages?: number }[] | null;
};

/** Counts to store for a billing day. A check-in on that day is exact; anything else is estimated. */
export function snapshotFrom(
  current: Counts & { last_seen_at?: string | null },
  readings: ReadingLike[],
  periodDate: string,
  today = calendarDay(),
): { counts: Counts; readAt: string | null; estimated: boolean } | null {
  if (periodDate > today) return null;
  if (current.last_seen_at && calendarDay(current.last_seen_at) === periodDate) {
    return {
      counts: { black: current.black, color: current.color, total: current.total },
      readAt: current.last_seen_at,
      estimated: false,
    };
  }
  const closest = closestReading(readings, periodDate);
  if (closest) {
    return { counts: countsFrom(closest.row), readAt: closest.row.read_at, estimated: closest.estimated };
  }
  if (current.total == null && current.black == null && current.color == null) return null;
  return {
    counts: { black: current.black, color: current.color, total: current.total },
    readAt: current.last_seen_at ?? null,
    estimated: true,
  };
}
