// Turn a check-in into the alerts inbox. The same problem keeps one fingerprint
// so it is not opened again every 15 minutes.

import { dateTime, isToner, supplyLabel } from "@/lib/format";

export const ALERT_KINDS = ["down", "jam", "service_code", "toner", "offline", "integration_drift"] as const;
export type AlertKind = (typeof ALERT_KINDS)[number];

export type DerivedAlert = {
  kind: AlertKind;
  fingerprint: string;
  title: string;
  detail: string;
  urgency: number;
};

const SERVICE_CODE = /\b(?:SC\s*\d{2,4}|E\d{3,4}|C\d{3,4}|CF\d{3,4})\b/i;

export type CopierFacts = {
  id: string;
  name: string;
  status: string;
  supplies: Record<string, number | null> | null;
  alerts: { text?: string }[];
  codes: string[];
};

function clean(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

export function alertsForCopier(copier: CopierFacts): DerivedAlert[] {
  const status = copier.status.toLowerCase();
  const texts = copier.alerts.map((item) => clean(item.text ?? "")).filter(Boolean);
  const found: DerivedAlert[] = [];

  if (
    status === "offline" ||
    status === "down" ||
    status === "error" ||
    status === "unreachable" ||
    texts.some((text) => /offline|unreachable|not responding/i.test(text))
  ) {
    found.push({
      kind: "down",
      fingerprint: `copier:${copier.id}:down`,
      title: `${copier.name} is down`,
      detail: copier.status || "Not responding",
      urgency: 1,
    });
  }

  if (status.includes("jam") || texts.some((text) => /jam/i.test(text))) {
    const jam = texts.find((text) => /jam/i.test(text));
    found.push({
      kind: "jam",
      fingerprint: `copier:${copier.id}:jam`,
      title: `${copier.name} is jammed`,
      detail: jam || copier.status || "Paper jam",
      urgency: 1,
    });
  }

  const codes = new Set<string>();
  for (const code of copier.codes) {
    const text = clean(code);
    if (text) codes.add(text.toUpperCase());
  }
  for (const text of texts) {
    const match = text.match(SERVICE_CODE);
    if (match) codes.add(match[0].toUpperCase().replace(/\s+/g, ""));
    else if (/service (code|call|requested)/i.test(text)) codes.add(text);
  }
  for (const code of codes) {
    found.push({
      kind: "service_code",
      fingerprint: `copier:${copier.id}:code:${code.toLowerCase()}`,
      title: `${copier.name} reports ${code}`,
      detail: code,
      urgency: 2,
    });
  }

  for (const [key, value] of Object.entries(copier.supplies ?? {})) {
    if (!isToner(key) || typeof value !== "number" || value < 0 || value >= 10) continue;
    const label = supplyLabel(key);
    found.push({
      kind: "toner",
      fingerprint: `copier:${copier.id}:toner:${key}`,
      title: `${label} is low on ${copier.name}`,
      detail: `${label} is at ${value}%`,
      urgency: 3,
    });
  }

  return found;
}

export function offlineAlert(hostId: string, computerName: string, lastSeen: string | null): DerivedAlert {
  const name = computerName || "Office PC";
  return {
    kind: "offline",
    fingerprint: `host:${hostId}:offline`,
    title: `${name} has not checked in`,
    detail: lastSeen ? `Last check-in ${dateTime(lastSeen)}` : "No check-in since it was connected",
    urgency: 2,
  };
}

export function copierName(copier: { brand?: string; model?: string; share_name?: string; local_id?: string }): string {
  return [copier.brand, copier.model].filter(Boolean).join(" ") || copier.share_name || copier.local_id || "Copier";
}
