import { OFFLINE_AFTER_MS, lowSupplies } from "@/lib/format";

export type CopierFilter = {
  brand: string;
  status: string;
  toner: boolean;
  offline: boolean;
};

export function copierFilterOf(query: { brand?: string; status?: string; toner?: string; offline?: string }): CopierFilter {
  return {
    brand: String(query.brand ?? "").trim(),
    status: String(query.status ?? "").trim(),
    toner: query.toner === "1",
    offline: query.offline === "1",
  };
}

export function copierMatches(
  copier: { brand: string; status: string; supplies: Record<string, number | null> | null; last_seen_at: string | null },
  filter: CopierFilter,
  now = Date.now(),
): boolean {
  if (filter.brand && copier.brand.toLowerCase() !== filter.brand.toLowerCase()) return false;
  if (filter.status && copier.status.toLowerCase() !== filter.status.toLowerCase()) return false;
  if (filter.toner && lowSupplies(copier.supplies).length === 0) return false;
  if (filter.offline && !copierOffline(copier, now)) return false;
  return true;
}

export function copierOffline(
  copier: { status: string; last_seen_at: string | null },
  now = Date.now(),
): boolean {
  if (copier.status.toLowerCase() === "offline") return true;
  if (!copier.last_seen_at) return true;
  return now - new Date(copier.last_seen_at).getTime() > OFFLINE_AFTER_MS;
}

export function searchTerm(raw: string): string {
  return raw.replace(/[%_,()"\\]/g, " ").replace(/\s+/g, " ").trim().slice(0, 80);
}
