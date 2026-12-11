/**
 * A small in-memory limit for sign-in, reset, join, and pairing.
 * Each server process keeps its own counts. Host check-ins are limited in the database.
 */

type HeaderList = { get(name: string): string | null };

const buckets = new Map<string, number[]>();

/** True when this key has already been used `limit` times inside the window. */
export function tooMany(key: string, limit: number, windowMs: number, now = Date.now()): boolean {
  const start = now - windowMs;
  const kept = (buckets.get(key) ?? []).filter((stamp) => stamp > start);
  if (kept.length >= limit) {
    buckets.set(key, kept);
    return true;
  }
  kept.push(now);
  buckets.set(key, kept);
  return false;
}

/** Forget counted tries. Tests use this so one case does not affect the next. */
export function resetLimits(): void {
  buckets.clear();
}

/** Prefer the platform address. A forwarded list's last hop is the one the platform appended. */
export function clientAddress(headerList: HeaderList): string {
  const real = headerList.get("x-real-ip")?.trim() ?? "";
  if (real) return real.slice(0, 64);
  const parts = (headerList.get("x-forwarded-for") ?? "")
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
  return (parts[parts.length - 1] ?? "").slice(0, 64);
}
