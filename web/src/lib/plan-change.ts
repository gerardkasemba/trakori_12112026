/** When a new price may reach an office that already pays. Never sooner than 30 days. */

const DAY = 86_400_000;

export function addMonths(day: Date, months: number): Date {
  const next = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth() + months, day.getUTCDate()));
  return next;
}

export function switchOn(periodEnd: Date, now: Date, interval: "monthly" | "yearly"): Date {
  const earliest = now.getTime() + 30 * DAY;
  let when = periodEnd.getTime();
  const step = interval === "yearly" ? 12 : 1;
  let guard = 0;
  while (when < earliest && guard < 24) {
    when = addMonths(new Date(when), step).getTime();
    guard += 1;
  }
  return new Date(when);
}

export function money(cents: number | null | undefined): string {
  if (cents == null) return "Contact us";
  const dollars = cents / 100;
  return dollars % 1 === 0 ? `$${dollars.toLocaleString("en-US")}` : `$${dollars.toFixed(2)}`;
}

function utcDay(day: string): Date {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(day);
  if (!match) return new Date(NaN);
  return new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])));
}

/** Last day of a trial that started on `started` and lasts `trialDays` days. */
export function trialEnd(started: string, trialDays: number): string {
  const date = utcDay(started);
  date.setUTCDate(date.getUTCDate() + Math.max(0, trialDays - 1));
  return date.toISOString().slice(0, 10);
}

export function addDays(day: string, days: number): string {
  const value = utcDay(day);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}
