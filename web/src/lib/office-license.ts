import "server-only";

import { addDays, trialEnd } from "@/lib/plan-change";
import { licenseSigningKey, signLicense, signTrial, type LicenseClaims } from "@/lib/license-token";
import { createAdminClient } from "@/lib/supabase/admin";

type Admin = ReturnType<typeof createAdminClient>;

const HASH = /^[a-f0-9]{64}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export function pcHashOk(value: string): boolean {
  return HASH.test(value);
}

export function todayUtc(): string {
  return new Date().toISOString().slice(0, 10);
}

type LicenseRow = {
  id: string;
  office_id: string | null;
  plan_name: string;
  copier_limit: number | null;
  billing: "monthly" | "yearly";
  status: string;
  valid_until: string;
  company_name: string;
  move_reset_at: string | null;
};

export function keyUntil(billing: "monthly" | "yearly", today: string, periodEnd: string | null): string {
  if (billing === "monthly") return addDays(today, 45);
  return addDays((periodEnd ?? today).slice(0, 10), 30);
}

export function issueToken(row: LicenseRow, pc: string, until: string, today: string, grace = 7): string {
  const days = Number.isInteger(grace) && grace >= 0 && grace <= 90 ? grace : 7;
  const claims: LicenseClaims = {
    v: 1,
    lic: row.id,
    company: row.company_name,
    plan: row.plan_name,
    limit: row.copier_limit,
    billing: row.billing,
    until,
    pc,
    iat: today,
    grace: days,
  };
  return signLicense(claims, licenseSigningKey());
}

async function settings(admin: Admin): Promise<{ trialDays: number; graceDays: number; yearlyLabel: string }> {
  const { data } = await admin.from("platform_settings").select("trial_days, grace_days, yearly_discount_label").eq("id", 1).maybeSingle();
  return {
    trialDays: Number(data?.trial_days ?? 30),
    graceDays: Number(data?.grace_days ?? 7),
    yearlyLabel: String(data?.yearly_discount_label ?? "2 months free"),
  };
}

export async function publicPlans() {
  const admin = createAdminClient();
  const [planResult, config] = await Promise.all([
    admin.from("plans").select("id, slug, name, copier_limit, contact_only, monthly_cents, yearly_cents, sort_order").eq("visible", true).order("sort_order"),
    settings(admin),
  ]);
  return { plans: planResult.data ?? [], ...config };
}

export async function startTrial(pc: string, started: string, email: string, computer = "", company = "") {
  if (!pcHashOk(pc)) return { error: "That PC id is not valid." as const };
  const admin = createAdminClient();
  const config = await settings(admin);
  const mail = email.trim().slice(0, 254);
  const name = computer.trim().slice(0, 120);
  const office = company.trim().replace(/\s+/g, " ").slice(0, 160);
  const { data: existing } = await admin.from("trials").select("started_on, ends_on, email").eq("pc_hash", pc).maybeSingle();
  if (existing) {
    await rememberOffice(admin, pc, mail, name, office, String(existing.email ?? ""));
    const startedOn = String(existing.started_on).slice(0, 10);
    const endsOn = String(existing.ends_on).slice(0, 10);
    return {
      started: startedOn,
      ends: endsOn,
      already: endsOn < todayUtc(),
      graceDays: config.graceDays,
      token: trialReceipt(pc, startedOn, endsOn, config.graceDays),
    };
  }
  const today = todayUtc();
  let start = DAY.test(started) ? started : today;
  if (start > today) start = today;
  const oldest = addDays(today, -(config.trialDays + config.graceDays));
  if (start < oldest) start = today;
  const ends = trialEnd(start, config.trialDays);
  const { error } = await insertTrial(admin, { pc_hash: pc, started_on: start, ends_on: ends, email: mail, computer_name: name, company_name: office });
  if (error) return { error: "The trial could not be started." as const };
  return { started: start, ends, already: false, graceDays: config.graceDays, token: trialReceipt(pc, start, ends, config.graceDays) };
}

async function insertTrial(admin: Admin, row: { pc_hash: string; started_on: string; ends_on: string; email: string; computer_name: string; company_name: string }) {
  let payload: Record<string, string> = { ...row };
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const result = await admin.from("trials").insert(payload);
    if (!result.error) return result;
    const message = result.error.message ?? "";
    if (/computer_name/i.test(message) && "computer_name" in payload) {
      payload = { ...payload };
      delete payload.computer_name;
      continue;
    }
    if (/company_name/i.test(message) && "company_name" in payload) {
      payload = { ...payload };
      delete payload.company_name;
      continue;
    }
    return result;
  }
  return admin.from("trials").insert(payload);
}

async function rememberOffice(admin: Admin, pc: string, email: string, computer: string, company: string, storedEmail: string) {
  const patch: Record<string, string> = {};
  if (computer) patch.computer_name = computer;
  if (company) patch.company_name = company;
  if (email) patch.email = email;
  else if (storedEmail && storedEmail === computer) patch.email = "";
  if (!Object.keys(patch).length) return;
  let payload = { ...patch };
  for (let attempt = 0; attempt < 3; attempt += 1) {
    const { error } = await admin.from("trials").update(payload).eq("pc_hash", pc);
    if (!error) return;
    const message = error.message ?? "";
    if (/computer_name/i.test(message) && "computer_name" in payload) {
      payload = { ...payload };
      delete payload.computer_name;
      continue;
    }
    if (/company_name/i.test(message) && "company_name" in payload) {
      payload = { ...payload };
      delete payload.company_name;
      continue;
    }
    return;
  }
}

function trialReceipt(pc: string, start: string, end: string, grace: number): string {
  try {
    return signTrial({ v: 1, pc, start, end, grace }, licenseSigningKey());
  } catch {
    return "";
  }
}

async function licenseById(admin: Admin, id: string): Promise<LicenseRow | null> {
  const { data } = await admin.from("licenses").select("id, office_id, plan_name, copier_limit, billing, status, valid_until, company_name, move_reset_at").eq("id", id).maybeSingle();
  return (data as LicenseRow | null) ?? null;
}

const USED = "This key was already used. A key works on one PC.";

export async function activateLicense(input: { licenseId: string; pc: string; computer: string; move: boolean }) {
  if (!pcHashOk(input.pc)) return { status: "bad" as const, message: "That PC id is not valid." };
  const admin = createAdminClient();
  const row = await licenseById(admin, input.licenseId);
  if (!row) return { status: "unknown" as const, message: "That license was not found." };
  if (row.status === "revoked") return { status: "revoked" as const, message: "This license was revoked." };
  if (row.status === "locked") return { status: "locked" as const, message: "This license is locked. Contact TraKoRi to review it." };
  const { data: history } = await admin.from("license_activations").select("id, pc_hash").eq("license_id", row.id).order("activated_at", { ascending: true }).limit(1);
  const owner = history?.[0];
  if (owner && owner.pc_hash !== input.pc) return { status: "used" as const, message: USED };
  const now = new Date().toISOString();
  const computer = input.computer.slice(0, 120);
  if (owner) {
    await admin.from("license_activations").update({ moved_away_at: now }).eq("license_id", row.id).neq("pc_hash", input.pc).is("moved_away_at", null);
    await admin.from("license_activations").update({ moved_away_at: null, last_seen_at: now, computer_name: computer }).eq("id", owner.id);
  } else {
    const { error } = await admin.from("license_activations").insert({
      license_id: row.id,
      pc_hash: input.pc,
      computer_name: computer,
      last_seen_at: now,
    });
    if (error) {
      const { data: again } = await admin.from("license_activations").select("pc_hash").eq("license_id", row.id).order("activated_at", { ascending: true }).limit(1);
      if (again?.[0]?.pc_hash === input.pc) {
        await admin.from("license_activations").update({ last_seen_at: now, computer_name: computer }).eq("license_id", row.id).eq("pc_hash", input.pc);
      } else {
        return { status: "used" as const, message: USED };
      }
    }
  }
  const today = todayUtc();
  const until = String(row.valid_until).slice(0, 10);
  const grace = (await settings(admin)).graceDays;
  return { status: "ok" as const, token: issueToken(row, input.pc, until, today, grace), valid_until: until };
}

export async function refreshLicense(licenseId: string, pc: string) {
  if (!pcHashOk(pc)) return { status: "bad" as const, message: "That PC id is not valid." };
  const admin = createAdminClient();
  const row = await licenseById(admin, licenseId);
  if (!row) return { status: "unknown" as const, message: "That license was not found." };
  if (row.status === "revoked") return { status: "revoked" as const, message: "This license was revoked." };
  if (row.status === "locked") return { status: "locked" as const, message: "This license is locked." };
  const { data: current } = await admin.from("license_activations").select("id, pc_hash").eq("license_id", row.id).is("moved_away_at", null).maybeSingle();
  if (!current || current.pc_hash !== pc) return { status: "moved" as const, message: "This license is no longer on this PC." };
  const subscription = row.office_id
    ? (await admin
        .from("subscriptions")
        .select("status, period_end, interval")
        .eq("office_id", row.office_id)
        .order("created_at", { ascending: false })
        .limit(1)
        .maybeSingle()).data
    : null;
  const status = String(subscription?.status ?? "");
  const paymentFailed = status === "past_due" || status === "unpaid";
  const today = todayUtc();
  let until = String(row.valid_until).slice(0, 10);
  if (subscription && status !== "canceled" && status !== "incomplete") {
    until = keyUntil(row.billing, today, subscription.period_end ? String(subscription.period_end) : null);
    await admin.from("licenses").update({ valid_until: until }).eq("id", row.id);
  }
  await admin.from("license_activations").update({ last_seen_at: new Date().toISOString() }).eq("id", current.id);
  const grace = (await settings(admin)).graceDays;
  return {
    status: "ok" as const,
    token: issueToken(row, pc, until, today, grace),
    valid_until: until,
    payment_failed: paymentFailed,
    server_today: today,
  };
}

/** PCs that currently have an active license key. A revoked or deleted key is not included. */
export async function activeLicensePcs(): Promise<Set<string>> {
  const admin = createAdminClient();
  const { data: activations } = await admin.from("license_activations").select("pc_hash, license_id").is("moved_away_at", null);
  const rows = activations ?? [];
  if (rows.length === 0) return new Set();
  const ids = [...new Set(rows.map((row) => String(row.license_id)))];
  const { data: licenses } = await admin.from("licenses").select("id").in("id", ids).eq("status", "active");
  const active = new Set((licenses ?? []).map((row) => String(row.id)));
  return new Set(rows.filter((row) => active.has(String(row.license_id))).map((row) => String(row.pc_hash)));
}

export async function deactivateLicense(licenseId: string, pc: string) {
  if (!pcHashOk(pc)) return;
  const admin = createAdminClient();
  await admin.from("license_activations").update({ moved_away_at: new Date().toISOString() }).eq("license_id", licenseId).eq("pc_hash", pc).is("moved_away_at", null);
}
