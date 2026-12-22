/** Per-client billing. Money is integer cents. A page rate is an integer number of
 * hundredths of a cent, so 125 is $0.0125 per page. */

export const PLANS = ["none", "flat", "per_page", "base_overage"] as const;
export const PAY_METHODS = ["check", "ach", "card", "cash"] as const;

export type BillPlan = (typeof PLANS)[number];
export type PayMethod = (typeof PAY_METHODS)[number];

export type BilledService = {
  id: string;
  catalog: string;
  name: string;
  cents: number;
  cadence: "monthly" | "once";
  periodYear: number;
  periodMonth: number;
};

export type BillingTerms = {
  plan: BillPlan;
  flatCents: number;
  baseCents: number;
  includedBlack: number;
  includedColor: number;
  blackRate: number;
  colorRate: number;
  minimumCents: number;
  payMethod: PayMethod;
  billToName: string;
  billToEmail: string;
  instructions: string;
  services: BilledService[];
};

export type PageTotals = {
  black: number | null;
  color: number | null;
  waiting: boolean;
  estimated: boolean;
};

export type Charge = {
  cents: number | null;
  ready: boolean;
  lines: string[];
};

export type StoredBill = {
  id: string;
  client_id: string;
  amount_cents: number | null;
  summary: string;
  status: "open" | "sent" | "paid";
  sent_at: string | null;
  sent_to: string;
  sent_via: "" | "email" | "manual";
  paid_on: string | null;
  paid_method: string;
  paid_reference: string;
  recorded_email: string;
  receipt_at: string | null;
};

export const PLAN_LABEL: Record<BillPlan, string> = {
  none: "Not billed",
  flat: "Flat monthly",
  per_page: "Per page",
  base_overage: "Base plus overage",
};

export const PAY_LABEL: Record<PayMethod, string> = {
  check: "Check",
  ach: "Bank transfer",
  card: "Card",
  cash: "In person",
};

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const MAX_CENTS = 100_000_000;
const MAX_RATE = 100_000;

export function money(cents: number): string {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(Math.round(cents));
  return `${sign}$${Math.floor(abs / 100).toLocaleString("en-US")}.${String(abs % 100).padStart(2, "0")}`;
}

export function formatRate(units: number): string {
  const frac = String(Math.abs(Math.round(units)) % 10000).padStart(4, "0");
  const trimmed = frac.replace(/0+$/, "");
  const shown = trimmed.length >= 2 ? trimmed : frac.slice(0, 2);
  return `$${Math.floor(Math.abs(units) / 10000).toLocaleString("en-US")}.${shown}`;
}

export function centsToInput(cents: number): string {
  return `${Math.floor(cents / 100)}.${String(cents % 100).padStart(2, "0")}`;
}

export function unitsToInput(units: number): string {
  const frac = String(units % 10000).padStart(4, "0");
  const trimmed = frac.replace(/0+$/, "");
  const shown = trimmed.length >= 2 ? trimmed : frac.slice(0, 2);
  return `${Math.floor(units / 10000)}.${shown}`;
}

export function periodLabel(year: number, month: number): string {
  const name = MONTHS[month - 1];
  return name ? `${name} ${year}` : "";
}

export function formatDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!match) return "";
  const month = MONTHS[Number(match[2]) - 1];
  if (!month) return "";
  return `${month} ${Number(match[3])}, ${match[1]}`;
}

export function parseTerms(value: unknown): BillingTerms {
  let raw: unknown = value;
  if (typeof value === "string") {
    try {
      raw = JSON.parse(value);
    } catch {
      raw = {};
    }
  }
  const record = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const plan = PLANS.includes(record.plan as BillPlan) ? (record.plan as BillPlan) : "none";
  const payMethod = PAY_METHODS.includes(record.payMethod as PayMethod) ? (record.payMethod as PayMethod) : "check";
  return {
    plan,
    flatCents: whole(record.flatCents, MAX_CENTS),
    baseCents: whole(record.baseCents, MAX_CENTS),
    includedBlack: whole(record.includedBlack, 10_000_000),
    includedColor: whole(record.includedColor, 10_000_000),
    blackRate: whole(record.blackRate, MAX_RATE),
    colorRate: whole(record.colorRate, MAX_RATE),
    minimumCents: whole(record.minimumCents, MAX_CENTS),
    payMethod,
    billToName: clip(record.billToName, 120),
    billToEmail: clip(record.billToEmail, 254).toLowerCase(),
    instructions: clip(record.instructions, 500),
    services: parseServices(record.services),
  };
}

export function parseBill(value: unknown): StoredBill | null {
  if (!value || typeof value !== "object") return null;
  const row = value as Record<string, unknown>;
  const status = row.status === "sent" || row.status === "paid" ? row.status : "open";
  const via = row.sent_via === "email" || row.sent_via === "manual" ? row.sent_via : "";
  return {
    id: clip(row.id, 80),
    client_id: clip(row.client_id, 80),
    amount_cents: row.amount_cents == null ? null : whole(row.amount_cents, MAX_CENTS),
    summary: clip(row.summary, 4000),
    status,
    sent_at: typeof row.sent_at === "string" ? row.sent_at : null,
    sent_to: clip(row.sent_to, 254),
    sent_via: via,
    paid_on: typeof row.paid_on === "string" ? row.paid_on : null,
    paid_method: clip(row.paid_method, 40),
    paid_reference: clip(row.paid_reference, 80),
    recorded_email: clip(row.recorded_email, 254),
    receipt_at: typeof row.receipt_at === "string" ? row.receipt_at : null,
  };
}

export function pageTotals(
  lines: { blackUsed: number | null; colorUsed: number | null; waiting: boolean; estimated: boolean }[],
): PageTotals {
  if (!lines.length) return { black: 0, color: 0, waiting: false, estimated: false };
  const split = lines.every((line) => line.blackUsed != null && line.colorUsed != null);
  return {
    black: split ? lines.reduce((sum, line) => sum + (line.blackUsed ?? 0), 0) : null,
    color: split ? lines.reduce((sum, line) => sum + (line.colorUsed ?? 0), 0) : null,
    waiting: lines.some((line) => line.waiting),
    estimated: lines.some((line) => line.estimated),
  };
}

export function chargeFor(terms: BillingTerms, pages: PageTotals, period?: { year: number; month: number }): Charge {
  return withServices(pageCharge(terms, pages), terms, period);
}

export function servicesThisPeriod(terms: BillingTerms, year: number, month: number): BilledService[] {
  return terms.services.filter((service) => service.cadence === "monthly" || (service.periodYear === year && service.periodMonth === month));
}

export function hasBill(terms: BillingTerms, year: number, month: number): boolean {
  return terms.plan !== "none" || servicesThisPeriod(terms, year, month).length > 0;
}

function pageCharge(terms: BillingTerms, pages: PageTotals): Charge {
  if (terms.plan === "none") {
    return { cents: null, ready: true, lines: ["Meters are kept here. This client is not billed in TraKoRi."] };
  }
  if (terms.plan === "flat") {
    return { cents: terms.flatCents, ready: true, lines: [`Flat monthly ${money(terms.flatCents)}`] };
  }
  if (terms.plan === "per_page" && terms.blackRate === 0 && terms.colorRate === 0 && terms.minimumCents === 0) {
    return { cents: null, ready: false, lines: ["Set a price per black page or per color page."] };
  }
  const ratesMatter = terms.plan === "per_page" || terms.blackRate > 0 || terms.colorRate > 0;
  if (ratesMatter && pages.waiting) {
    return { cents: null, ready: false, lines: ["The billing day has not arrived, so this amount is not final."] };
  }
  if (ratesMatter && (pages.black == null || pages.color == null)) {
    return {
      cents: null,
      ready: false,
      lines: ["Black and color page counts are needed before this amount can be calculated."],
    };
  }
  const black = pages.black ?? 0;
  const color = pages.color ?? 0;
  if (terms.plan === "per_page") {
    const blackCents = pageCostCents(black, terms.blackRate);
    const colorCents = pageCostCents(color, terms.colorRate);
    return finish(blackCents + colorCents, terms.minimumCents, [
      `${count(black)} black × ${formatRate(terms.blackRate)} = ${money(blackCents)}`,
      `${count(color)} color × ${formatRate(terms.colorRate)} = ${money(colorCents)}`,
    ], pages.estimated);
  }
  const extraBlack = Math.max(0, black - terms.includedBlack);
  const extraColor = Math.max(0, color - terms.includedColor);
  const blackCents = pageCostCents(extraBlack, terms.blackRate);
  const colorCents = pageCostCents(extraColor, terms.colorRate);
  return finish(terms.baseCents + blackCents + colorCents, terms.minimumCents, [
    `Base ${money(terms.baseCents)} includes ${count(terms.includedBlack)} black and ${count(terms.includedColor)} color`,
    extraBlack
      ? `${count(extraBlack)} extra black × ${formatRate(terms.blackRate)} = ${money(blackCents)}`
      : "No black overage",
    extraColor
      ? `${count(extraColor)} extra color × ${formatRate(terms.colorRate)} = ${money(colorCents)}`
      : "No color overage",
  ], pages.estimated);
}

export function billStanding(
  terms: BillingTerms,
  charge: Charge,
  bill: StoredBill | null,
): { label: string; cents: number | null; tone: "neutral" | "due" | "paid" } {
  if (bill?.status === "paid" && bill.amount_cents != null) {
    return { label: `Paid ${money(bill.amount_cents)}`, cents: bill.amount_cents, tone: "paid" };
  }
  if (bill?.status === "sent" && bill.amount_cents != null) {
    return { label: `Sent ${money(bill.amount_cents)}`, cents: bill.amount_cents, tone: "neutral" };
  }
  if (terms.plan === "none" && (charge.cents == null || !charge.ready)) return { label: "Not billed", cents: null, tone: "neutral" };
  if (!charge.ready || charge.cents == null) return { label: "Not ready", cents: null, tone: "due" };
  return { label: `Due ${money(charge.cents)}`, cents: charge.cents, tone: "due" };
}

export function describeTerms(terms: BillingTerms): string {
  const services = servicePhrase(terms);
  if (terms.plan === "none" && !terms.services.length) return "Not billed in TraKoRi. Meters are still kept.";
  const payment = terms.payMethod === "cash" ? "Payment is in person." : `Payment is by ${PAY_LABEL[terms.payMethod].toLowerCase()}.`;
  const who = terms.billToEmail
    ? `Bills go to ${terms.billToName ? `${terms.billToName} (${terms.billToEmail})` : terms.billToEmail}.`
    : "No billing email yet.";
  const lead = terms.plan === "none" ? "Services only." : `${PLAN_LABEL[terms.plan]}.`;
  return `${lead} ${payment} ${who}${services}`;
}

export type TermsError = "plan" | "money" | "rate" | "pages" | "email" | "pay" | "service";

export function termsFromForm(form: FormData): { terms: BillingTerms } | { error: TermsError } {
  const plan = String(form.get("plan") ?? "");
  if (!PLANS.includes(plan as BillPlan)) return { error: "plan" };
  const flatCents = moneyToCents(String(form.get("flat") ?? ""));
  const baseCents = moneyToCents(String(form.get("base") ?? ""));
  const minimumCents = moneyToCents(String(form.get("minimum") ?? ""));
  if (flatCents == null || baseCents == null || minimumCents == null) return { error: "money" };
  const blackRate = rateToUnits(String(form.get("black_rate") ?? ""));
  const colorRate = rateToUnits(String(form.get("color_rate") ?? ""));
  if (blackRate == null || colorRate == null) return { error: "rate" };
  const includedBlack = pageField(String(form.get("included_black") ?? ""));
  const includedColor = pageField(String(form.get("included_color") ?? ""));
  if (includedBlack == null || includedColor == null) return { error: "pages" };
  const pay = String(form.get("pay_method") ?? "");
  if (!PAY_METHODS.includes(pay as PayMethod)) return { error: "pay" };
  const billToEmail = clip(form.get("bill_to_email"), 254).toLowerCase();
  if (billToEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(billToEmail)) return { error: "email" };
  const services = servicesFromForm(form);
  if (!services) return { error: "service" };
  return {
    terms: {
      plan: plan as BillPlan,
      flatCents,
      baseCents,
      includedBlack,
      includedColor,
      blackRate,
      colorRate,
      minimumCents,
      payMethod: pay as PayMethod,
      billToName: clip(form.get("bill_to_name"), 120),
      billToEmail,
      instructions: clip(form.get("instructions"), 500),
      services,
    },
  };
}

function servicesFromForm(form: FormData): BilledService[] | null {
  const names = form.getAll("service_name");
  if (names.length > 40) return null;
  const amounts = form.getAll("service_amount");
  const cadences = form.getAll("service_cadence");
  const catalogs = form.getAll("service_catalog");
  const ids = form.getAll("service_id");
  const year = Number(form.get("year"));
  const month = Number(form.get("month"));
  const services: BilledService[] = [];
  for (let index = 0; index < names.length; index += 1) {
    const name = clip(names[index], 80);
    if (!name) continue;
    const cents = moneyToCents(String(amounts[index] ?? ""));
    if (cents == null) return null;
    const cadence = String(cadences[index] ?? "") === "monthly" ? "monthly" : "once";
    if (cadence === "once" && (year < 2000 || year > 2100 || month < 1 || month > 12)) return null;
    services.push({
      id: clip(ids[index], 40) || `s${index + 1}`,
      catalog: clip(catalogs[index], 40) || "custom",
      name,
      cents,
      cadence,
      periodYear: cadence === "once" ? year : 0,
      periodMonth: cadence === "once" ? month : 0,
    });
  }
  return services;
}

function withServices(charge: Charge, terms: BillingTerms, period?: { year: number; month: number }): Charge {
  const services = terms.services.filter((service) => service.cadence === "monthly" || (period != null && service.periodYear === period.year && service.periodMonth === period.month));
  if (!services.length) return charge;
  const extraLines = services.map((service) => `${service.name} (${service.cadence === "monthly" ? "every month" : "this period"}) ${money(service.cents)}`);
  const extra = services.reduce((sum, service) => sum + service.cents, 0);
  if (!charge.ready) {
    return { cents: null, ready: false, lines: [...charge.lines, ...extraLines, "These services are included once the page amount is ready."] };
  }
  if (terms.plan === "none") {
    if (extra > MAX_CENTS) return { cents: null, ready: false, lines: ["This amount is too large to bill."] };
    return { cents: extra, ready: true, lines: extraLines };
  }
  const combined = (charge.cents ?? 0) + extra;
  if (combined > MAX_CENTS) return { cents: null, ready: false, lines: ["This amount is too large to bill."] };
  return { cents: combined, ready: true, lines: [...charge.lines, ...extraLines] };
}

function parseServices(value: unknown): BilledService[] {
  if (!Array.isArray(value)) return [];
  const services: BilledService[] = [];
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const name = clip(row.name, 80);
    if (!name) continue;
    const cadence = row.cadence === "once" ? "once" : "monthly";
    services.push({
      id: clip(row.id, 40) || `s${services.length + 1}`,
      catalog: clip(row.catalog, 40) || "custom",
      name,
      cents: whole(row.cents, MAX_CENTS),
      cadence,
      periodYear: cadence === "once" ? whole(row.periodYear, 2100) : 0,
      periodMonth: cadence === "once" ? Math.min(12, whole(row.periodMonth, 12)) : 0,
    });
    if (services.length >= 40) break;
  }
  return services;
}

function servicePhrase(terms: BillingTerms): string {
  const monthly = terms.services.filter((service) => service.cadence === "monthly").length;
  const once = terms.services.filter((service) => service.cadence === "once").length;
  if (!monthly && !once) return "";
  const parts = [monthly ? `${monthly} monthly` : "", once ? `${once} one-time` : ""].filter(Boolean);
  const count = monthly + once;
  return ` ${parts.join(" and ")} service${count === 1 ? "" : "s"}.`;
}

export function invoiceText(input: {
  company: string;
  client: string;
  period: string;
  lines: string[];
  cents: number;
  payLabel: string;
  billToName: string;
  instructions: string;
  meters: string[];
}): string {
  const parts = [
    input.billToName ? `Hello ${input.billToName},` : "Hello,",
    "",
    `${input.company} bill for ${input.client}`,
    input.period,
    "",
  ];
  if (input.meters.length) parts.push("Meters", ...input.meters, "");
  parts.push(...input.lines, "", `Amount due: ${money(input.cents)}`, `How to pay: ${input.payLabel}`);
  if (input.instructions) parts.push("", input.instructions);
  return parts.join("\n");
}

export function receiptText(input: {
  company: string;
  client: string;
  period: string;
  cents: number;
  payLabel: string;
  reference: string;
  paidOn: string;
  billToName: string;
}): string {
  const parts = [
    input.billToName ? `Hello ${input.billToName},` : "Hello,",
    "",
    `${input.company} received your payment for ${input.client}.`,
    input.period,
    "",
    `Amount: ${money(input.cents)}`,
    `Paid by: ${input.payLabel}`,
  ];
  if (input.reference) parts.push(`Reference: ${input.reference}`);
  parts.push(`Date: ${input.paidOn}`);
  return parts.join("\n");
}

export function payLabel(method: string): string {
  return PAY_METHODS.includes(method as PayMethod) ? PAY_LABEL[method as PayMethod] : method || "Payment";
}

function finish(subtotal: number, minimum: number, lines: string[], estimated: boolean): Charge {
  if (subtotal > MAX_CENTS) return { cents: null, ready: false, lines: ["This amount is too large to bill."] };
  const cents = Math.max(subtotal, minimum);
  const shown = [...lines];
  if (minimum > subtotal) shown.push(`Minimum ${money(minimum)}`);
  if (estimated) shown.push("At least one reading is estimated from the closest check-in.");
  return { cents, ready: true, lines: shown };
}

function pageCostCents(pages: number, rate: number): number {
  return Math.round((pages * rate) / 100);
}

function count(value: number): string {
  return value.toLocaleString("en-US");
}

function whole(value: unknown, max: number): number {
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n) || n < 0) return 0;
  return Math.min(Math.floor(n), max);
}

function clip(value: unknown, max: number): string {
  return String(value ?? "").replace(/\u0000/g, "").trim().slice(0, max);
}

function moneyToCents(input: string): number | null {
  const trimmed = input.trim();
  if (trimmed === "") return 0;
  if (!/^\d+(\.\d{1,2})?$/.test(trimmed)) return null;
  const [dollars, cents = ""] = trimmed.split(".");
  const value = Number(dollars) * 100 + Number(cents.padEnd(2, "0"));
  if (!Number.isSafeInteger(value) || value > MAX_CENTS) return null;
  return value;
}

function rateToUnits(input: string): number | null {
  const trimmed = input.trim();
  if (trimmed === "") return 0;
  if (!/^\d+(\.\d{1,4})?$/.test(trimmed)) return null;
  const [dollars, frac = ""] = trimmed.split(".");
  const units = Number(dollars) * 10000 + Number(frac.padEnd(4, "0"));
  if (!Number.isSafeInteger(units) || units > MAX_RATE) return null;
  return units;
}

function pageField(input: string): number | null {
  const trimmed = input.trim();
  if (trimmed === "") return 0;
  if (!/^\d+$/.test(trimmed)) return null;
  const value = Number(trimmed);
  if (value > 10_000_000) return null;
  return value;
}
