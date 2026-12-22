import "server-only";

import { formatLicenseCode } from "@/lib/codes";
import { shareCodeFor } from "@/lib/office-billing";
import { money } from "@/lib/plan-change";
import { createAdminClient } from "@/lib/supabase/admin";

export type Payer = {
  id: string;
  company: string;
  email: string;
  kind: "Office" | "Dealer";
  officeId: string | null;
  billing: string;
  amount: string;
  validUntil: string;
  pc: string;
  payStatus: string;
  code: string;
};

export type InUse = {
  id: string;
  key: string;
  company: string;
  computer: string;
  officeId: string | null;
  free: boolean;
};

type LicenseRow = {
  id: string;
  office_id: string | null;
  company_name: string;
  plan_name: string;
  plan_id?: string | null;
  status: string;
  billing: string;
  valid_until: string;
  issued_cents?: number | null;
  share_code?: string | null;
};

const PAYING_SUB = new Set(["active", "past_due", "trialing"]);

function same(left: string, right: string): boolean {
  return left.trim().toLowerCase() === right.trim().toLowerCase() && left.trim().length > 1;
}

/** Offices and dealers with a paid license. A free key is left out. */
export async function listPayers(): Promise<Payer[]> {
  const admin = createAdminClient();
  const full = await admin.from("licenses").select("id, office_id, company_name, plan_name, plan_id, status, billing, valid_until, issued_cents, share_code").eq("status", "active");
  const licenseResult = full.error && /issued_cents|plan_id|share_code|column|schema cache/i.test(full.error.message)
    ? await admin.from("licenses").select("id, office_id, company_name, plan_name, status, billing, valid_until").eq("status", "active")
    : full;
  const licenses = (licenseResult.data ?? []) as LicenseRow[];
  const [{ data: offices }, { data: dealers }, { data: plans }, { data: subscriptions }, { data: activations }] = await Promise.all([
    admin.from("office_accounts").select("id, company_name, email"),
    admin.from("dealers").select("id, company_name, email, status"),
    admin.from("plans").select("id, name, monthly_cents, yearly_cents"),
    admin.from("subscriptions").select("office_id, status, interval, cents, period_end").order("created_at", { ascending: false }),
    admin.from("license_activations").select("license_id, computer_name, moved_away_at, activated_at").order("activated_at", { ascending: true }),
  ]);
  const officeOf = new Map((offices ?? []).map((office) => [office.id, office]));
  const planOf = new Map((plans ?? []).map((plan) => [plan.id, plan]));
  const subOf = new Map<string, { status: string; interval: string; cents: number; period_end: string | null }>();
  for (const row of subscriptions ?? []) {
    if (!subOf.has(row.office_id)) subOf.set(row.office_id, row);
  }
  const firstPc = new Map<string, { computer_name: string; moved_away_at: string | null }>();
  for (const row of activations ?? []) {
    if (!firstPc.has(row.license_id)) firstPc.set(row.license_id, row);
  }

  const payers: Payer[] = [];
  for (const license of licenses) {
    const issued = license.issued_cents;
    const sub = license.office_id ? subOf.get(license.office_id) : undefined;
    const paidRecorded = typeof issued === "number" && issued > 0;
    const paidPlan = issued == null && (!sub || PAYING_SUB.has(sub.status));
    const paidSubscription = Boolean(sub && PAYING_SUB.has(sub.status) && sub.cents > 0);
    if (issued === 0 || (!paidRecorded && !paidPlan && !paidSubscription)) continue;
    const office = license.office_id ? officeOf.get(license.office_id) : undefined;
    const company = license.company_name || office?.company_name || "Office";
    const email = office?.email ?? "";
    const dealer = (dealers ?? []).find((row) => same(row.company_name, company) || (email && same(row.email, email)));
    const plan = license.plan_id ? planOf.get(license.plan_id) : (plans ?? []).find((row) => row.name === license.plan_name);
    const listPrice = license.billing === "yearly" ? plan?.yearly_cents : plan?.monthly_cents;
    const cents = paidRecorded ? issued : (sub && sub.cents > 0 ? sub.cents : listPrice);
    const used = firstPc.get(license.id);
    const code = formatLicenseCode(String(license.share_code ?? "")) || (used ? (await shareCodeFor(license.id)) ?? "" : "");
    payers.push({
      id: license.id,
      company,
      email: dealer?.email || email,
      kind: dealer ? "Dealer" : "Office",
      officeId: license.office_id,
      billing: license.billing,
      amount: typeof cents === "number" ? money(cents) : "Plan price",
      validUntil: String(license.valid_until).slice(0, 10),
      pc: used ? (used.computer_name || "Entered") : "Not entered",
      payStatus: sub?.status ?? "active",
      code,
    });
  }
  payers.sort((left, right) => left.company.localeCompare(right.company));
  return payers;
}

/** Keys that have been entered on a PC, with the company using each one. */
export async function listInUse(): Promise<InUse[]> {
  const admin = createAdminClient();
  const { data: activations } = await admin.from("license_activations").select("license_id, computer_name").is("moved_away_at", null);
  const computerOf = new Map((activations ?? []).map((row) => [row.license_id as string, String(row.computer_name ?? "")]));
  const ids = [...computerOf.keys()];
  if (ids.length === 0) return [];
  const full = await admin.from("licenses").select("id, office_id, company_name, status, share_code, issued_cents").in("id", ids);
  const result = full.error && /share_code|issued_cents|column|schema cache/i.test(full.error.message)
    ? await admin.from("licenses").select("id, office_id, company_name, status").in("id", ids)
    : full;
  const rows = (result.data ?? []) as { id: string; office_id: string | null; company_name: string; status: string; share_code?: string | null; issued_cents?: number | null }[];
  const used: InUse[] = [];
  for (const license of rows) {
    if (license.status === "revoked") continue;
    const key = formatLicenseCode(String(license.share_code ?? "")) || (await shareCodeFor(license.id)) || "";
    used.push({
      id: license.id,
      key,
      company: license.company_name.trim() || "Company not set",
      computer: computerOf.get(license.id) || "This PC",
      officeId: license.office_id,
      free: license.issued_cents === 0,
    });
  }
  used.sort((left, right) => left.company.localeCompare(right.company));
  return used;
}
