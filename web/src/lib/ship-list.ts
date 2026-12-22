// Toner that should leave the warehouse. Days come from the forecast; a shipment
// stays off the list until the installed cartridge lifts the level.

export type TonerLine = { text?: string; act?: boolean; supply?: string; days?: number };
export type ForecastLine = { label?: string; days?: string };

const TONERS: [string, string][] = [
  ["black toner", "black_toner"],
  ["cyan toner", "cyan_toner"],
  ["magenta toner", "magenta_toner"],
  ["yellow toner", "yellow_toner"],
  ["toner", "toner"],
];

export type ShipNeed = {
  supplyKey: string;
  color: string;
  days: number;
  level: number | null;
};

export function daysFromText(text: string): number | null {
  const range = text.match(/about\s+(\d+)\s*[–-]\s*(\d+)\s+working days/i);
  if (range) return Number(range[1]);
  const about = text.match(/about\s+(\d+)\s+days/i);
  if (about) return Number(about[1]);
  if (/\btoday\b/i.test(text)) return 0;
  return null;
}

function levelOf(supplies: Record<string, number | null> | null | undefined, key: string): number | null {
  const value = supplies?.[key];
  return typeof value === "number" ? value : null;
}

function supplyFromText(text: string): { key: string; color: string } | null {
  const lower = text.toLowerCase();
  for (const [label, key] of TONERS) {
    if (lower.startsWith(label)) return { key, color: label.replace(/\b\w/g, (letter) => letter.toUpperCase()) };
  }
  return null;
}

export function tonerNeeds(
  supplies: Record<string, number | null> | null | undefined,
  toner: TonerLine[] | null | undefined,
  forecast: ForecastLine[] | null | undefined,
  withinDays: number,
): ShipNeed[] {
  const found = new Map<string, ShipNeed>();

  for (const line of toner ?? []) {
    const key = line.supply || supplyFromText(line.text ?? "")?.key;
    const days = typeof line.days === "number" ? line.days : daysFromText(line.text ?? "");
    if (!key || days == null || days > withinDays) continue;
    const named = supplyFromText(key.replace(/_/g, " ")) ?? supplyFromText(`${key.replace(/_/g, " ")} is`);
    found.set(key, {
      supplyKey: key,
      color: named?.color ?? key.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase()),
      days,
      level: levelOf(supplies, key),
    });
  }

  for (const line of forecast ?? []) {
    const parsed = supplyFromText(line.label ?? "");
    const days = daysFromText(line.days ?? "");
    if (!parsed || days == null || days > withinDays || found.has(parsed.key)) continue;
    found.set(parsed.key, {
      supplyKey: parsed.key,
      color: parsed.color,
      days,
      level: levelOf(supplies, parsed.key),
    });
  }

  return [...found.values()].sort((a, b) => a.days - b.days || a.color.localeCompare(b.color));
}

/** A shipped cartridge stays hidden until the level jumps, which means it was installed. */
export function shipmentStillCovers(levelAtShip: number | null, currentLevel: number | null): boolean {
  if (currentLevel == null || levelAtShip == null) return true;
  return currentLevel < levelAtShip + 25;
}
