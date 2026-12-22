/** Brand family, firmware profile, and the color of one health-grid cell. */

export const CAPABILITIES = ["address_read", "smtp_read", "address_write", "smtp_write"] as const;
export type Capability = (typeof CAPABILITIES)[number];

export const CAPABILITY_LABEL: Record<Capability, string> = {
  address_read: "Address read",
  smtp_read: "SMTP read",
  address_write: "Address write",
  smtp_write: "SMTP write",
};

const FAMILIES: [string, string[]][] = [
  ["toshiba", ["toshiba", "e-studio", "estudio"]],
  ["ricoh", ["ricoh", "savin", "lanier", "aficio", "gestetner", "nashuatec", "rex-rotary", "rex rotary", "infotec"]],
  ["canon", ["canon", "imagerunner", "imagepress"]],
  ["kyocera", ["kyocera", "ecosys", "taskalfa", "copystar", "utax", "triumph-adler", "triumph adler"]],
  ["xerox", ["xerox", "altalink", "versalink", "fujifilm", "fuji xerox", "fuji-xerox", "apeos"]],
  ["konica", ["konica", "minolta", "bizhub"]],
  ["hp", ["hp ", "hp,", "hewlett", "laserjet", "hp laser", "color laserjet"]],
  ["brother", ["brother"]],
  ["sharp", ["sharp", "mx-"]],
];

const FAMILY_LABEL: Record<string, string> = {
  toshiba: "Toshiba",
  ricoh: "Ricoh",
  canon: "Canon",
  kyocera: "Kyocera",
  xerox: "Xerox",
  konica: "Konica Minolta",
  hp: "HP",
  brother: "Brother",
  sharp: "Sharp",
  other: "Other",
};

export function familyOf(brand: string, model: string): string {
  const text = ` ${brand} ${model} `.toLowerCase();
  for (const [name, tokens] of FAMILIES) {
    if (tokens.some((token) => text.includes(token))) return name;
  }
  return "other";
}

export function familyLabel(family: string): string {
  return FAMILY_LABEL[family] ?? family;
}

export function firmwareKey(value: string): string {
  const text = value.replace(/\s+/g, " ").trim();
  return text.slice(0, 80) || "unknown";
}

export type CheckResult = "pass" | "fail" | "skip";

export type LatestCheck = {
  capability: string;
  result: CheckResult;
  detail: string;
  ran_at: string;
};

export type CellTone = "good" | "partial" | "drift" | "idle";

export function cellTone(checks: LatestCheck[]): CellTone {
  const reads = checks.filter((check) => check.capability === "address_read" || check.capability === "smtp_read");
  if (!reads.length) return "idle";
  if (reads.some((check) => check.result === "fail")) return "drift";
  if (reads.some((check) => check.result === "skip") || reads.length < 2) return "partial";
  if (reads.every((check) => check.result === "pass")) return "good";
  return "partial";
}

export function failedCapability(checks: LatestCheck[]): string {
  const failed = checks.find((check) => check.result === "fail");
  if (!failed) return "";
  return CAPABILITY_LABEL[failed.capability as Capability] ?? failed.capability;
}

export function driftTitle(family: string, firmware: string, capability: string): string {
  const label = CAPABILITY_LABEL[capability as Capability] ?? capability;
  return `${familyLabel(family)} on firmware ${firmware}, ${label.toLowerCase()} failing`;
}

export function driftFingerprint(dealerId: string, family: string, firmware: string, capability: string): string {
  return `drift:${dealerId}:${family}:${firmware}:${capability}`.slice(0, 200);
}
