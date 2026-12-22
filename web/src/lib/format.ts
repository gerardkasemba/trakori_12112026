// Small display helpers shared by the dashboard pages.

const HOUR = 3600_000;
const DAY = 24 * HOUR;

/** Check-ins arrive every 15 minutes; after 45 the office counts as offline. */
export const OFFLINE_AFTER_MS = 45 * 60_000;

export function ago(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const ms = now - new Date(iso).getTime();
  if (Number.isNaN(ms)) return "unknown";
  if (ms < 60_000) return "just now";
  if (ms < HOUR) return `${Math.round(ms / 60_000)} min ago`;
  if (ms < DAY) return `${Math.round(ms / HOUR)} h ago`;
  const days = Math.round(ms / DAY);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Days still in a trial, counting today. The day after `endsOn` is over. */
export function trialDaysLeft(endsOn: string, today = new Date()): number {
  const end = String(endsOn ?? "").slice(0, 10);
  const month = String(today.getMonth() + 1).padStart(2, "0");
  const day = String(today.getDate()).padStart(2, "0");
  const start = Date.parse(`${today.getFullYear()}-${month}-${day}T00:00:00`);
  const finish = Date.parse(`${end}T00:00:00`);
  if (Number.isNaN(finish) || Number.isNaN(start)) return 0;
  return Math.round((finish - start) / 86_400_000) + 1;
}

export function trialDaysLabel(left: number): string {
  if (left > 1) return `${left} days left`;
  if (left === 1) return "1 day left";
  return "Ended";
}

export function dateOnly(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export function pages(value: number | null | undefined): string {
  return typeof value === "number" ? value.toLocaleString("en-US") : "";
}

export type Connection = "connected" | "offline" | "waiting" | "disconnected";

export function connectionOf(
  host: { last_seen_at: string | null; revoked_at: string | null } | null | undefined,
  now = Date.now(),
): Connection {
  if (!host) return "waiting";
  if (host.revoked_at) return "disconnected";
  if (!host.last_seen_at) return "offline";
  return now - new Date(host.last_seen_at).getTime() > OFFLINE_AFTER_MS ? "offline" : "connected";
}

/** "black_toner" -> "Black toner" */
export function supplyLabel(key: string): string {
  const text = key.replace(/_/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function isToner(key: string): boolean {
  return key.endsWith("_toner") || key === "toner";
}

export function lowSupplies(supplies: Record<string, number | null> | null | undefined, below = 15): string[] {
  return Object.entries(supplies ?? {})
    .filter(([, value]) => typeof value === "number" && value >= 0 && value < below)
    .map(([key]) => supplyLabel(key));
}
