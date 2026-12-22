import "server-only";

import { keyUntil, todayUtc } from "@/lib/office-license";
import { changeSubscriptionPrice, stripeReady } from "@/lib/stripe-rest";
import { formatLicenseCode, newLicenseCode } from "@/lib/codes";
import { licenseSigningKey, signLicense, type LicenseClaims } from "@/lib/license-token";
import { createAdminClient } from "@/lib/supabase/admin";

type Admin = ReturnType<typeof createAdminClient>;
type StripeObject = Record<string, unknown>;

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function meta(object: StripeObject): Record<string, string> {
  const raw = object.metadata;
  if (!raw || typeof raw !== "object") return {};
  return Object.fromEntries(Object.entries(raw as Record<string, unknown>).map(([key, value]) => [key, text(value)]));
}

/** True when this event was stored. False when Stripe is repeating one we already handled. */
export async function claimEvent(admin: Admin, id: string): Promise<boolean> {
  const { error } = await admin.from("stripe_events").insert({ id });
  if (!error) return true;
  if (error.code === "23505") return false;
  throw new Error(error.message);
}

async function ensureLicense(admin: Admin, officeId: string, planId: string, interval: "monthly" | "yearly", periodEnd: string | null) {
  const { data: office } = await admin.from("office_accounts").select("company_name, custom_copier_limit").eq("id", officeId).maybeSingle();
  const { data: plan } = await admin.from("plans").select("name, copier_limit").eq("id", planId).maybeSingle();
  if (!office || !plan) return;
  const limit = office.custom_copier_limit ?? plan.copier_limit;
  const today = todayUtc();
  const until = keyUntil(interval, today, periodEnd);
  const { data: existing } = await admin.from("licenses").select("id, copier_limit, status").eq("office_id", officeId).order("created_at", { ascending: false }).limit(1).maybeSingle();
  if (existing && existing.status !== "revoked") {
    const current = existing.copier_limit as number | null;
    const lower = typeof limit === "number" && typeof current === "number" && limit < current;
    await admin.from("licenses").update({
      plan_id: planId,
      plan_name: plan.name,
      billing: interval,
      company_name: office.company_name,
      ...(lower ? {} : { copier_limit: limit, valid_until: until }),
    }).eq("id", existing.id);
    return;
  }
  await admin.from("licenses").insert({
    office_id: officeId,
    plan_id: planId,
    plan_name: plan.name,
    copier_limit: limit,
    billing: interval,
    status: "active",
    valid_until: until,
    company_name: office.company_name,
  });
}

async function saveSubscription(admin: Admin, input: {
  officeId: string;
  planId: string;
  interval: "monthly" | "yearly";
  stripeSubscriptionId: string;
  stripePriceId: string;
  status: string;
  periodEnd: string | null;
  invoiceId: string;
}) {
  const allowed = new Set(["trialing", "active", "past_due", "canceled", "unpaid", "incomplete"]);
  const status = allowed.has(input.status) ? input.status : "incomplete";
  const { data: plan } = await admin.from("plans").select("monthly_cents, yearly_cents").eq("id", input.planId).maybeSingle();
  const cents = input.interval === "yearly" ? Number(plan?.yearly_cents ?? 0) : Number(plan?.monthly_cents ?? 0);
  const row = {
    office_id: input.officeId,
    plan_id: input.planId,
    stripe_subscription_id: input.stripeSubscriptionId,
    stripe_price_id: input.stripePriceId,
    interval: input.interval,
    status,
    period_end: input.periodEnd,
    cents,
    latest_invoice_id: input.invoiceId,
    updated_at: new Date().toISOString(),
  };
  const { data: existing } = await admin.from("subscriptions").select("id").eq("stripe_subscription_id", input.stripeSubscriptionId).maybeSingle();
  if (existing) await admin.from("subscriptions").update(row).eq("id", existing.id);
  else await admin.from("subscriptions").insert(row);
  if (status === "active" || status === "trialing" || status === "past_due") {
    await ensureLicense(admin, input.officeId, input.planId, input.interval, input.periodEnd);
  }
}

function periodEndOf(subscription: StripeObject): string | null {
  const stamp = subscription.current_period_end;
  if (typeof stamp !== "number") return null;
  return new Date(stamp * 1000).toISOString();
}

function priceOf(subscription: StripeObject): string {
  const items = subscription.items as { data?: { price?: { id?: string } }[] } | undefined;
  return text(items?.data?.[0]?.price?.id);
}

export async function applyStripeEvent(event: StripeObject): Promise<void> {
  const type = text(event.type);
  const object = (event.data as { object?: StripeObject } | undefined)?.object;
  if (!object) return;
  const admin = createAdminClient();
  if (type === "checkout.session.completed") {
    const details = meta(object);
    const officeId = details.office_id || text(object.client_reference_id);
    const planId = details.plan_id;
    const interval = details.interval === "yearly" ? "yearly" : "monthly";
    const subscriptionId = text(object.subscription);
    if (!officeId || !planId || !subscriptionId) return;
    const customer = text(object.customer);
    if (customer) await admin.from("office_accounts").update({ stripe_customer_id: customer }).eq("id", officeId);
    await saveSubscription(admin, {
      officeId,
      planId,
      interval,
      stripeSubscriptionId: subscriptionId,
      stripePriceId: "",
      status: "active",
      periodEnd: null,
      invoiceId: text(object.invoice),
    });
    return;
  }
  if (type === "customer.subscription.created" || type === "customer.subscription.updated" || type === "customer.subscription.deleted") {
    const details = meta(object);
    const subscriptionId = text(object.id);
    const { data: known } = await admin.from("subscriptions").select("office_id, plan_id, interval").eq("stripe_subscription_id", subscriptionId).maybeSingle();
    const officeId = details.office_id || text(known?.office_id);
    const planId = details.plan_id || text(known?.plan_id);
    const interval = details.interval === "yearly" || known?.interval === "yearly" ? "yearly" : "monthly";
    if (!officeId || !planId) return;
    await saveSubscription(admin, {
      officeId,
      planId,
      interval,
      stripeSubscriptionId: subscriptionId,
      stripePriceId: priceOf(object),
      status: type.endsWith("deleted") ? "canceled" : text(object.status),
      periodEnd: periodEndOf(object),
      invoiceId: text(object.latest_invoice),
    });
    return;
  }
  if (type === "invoice.payment_failed" || type === "invoice.paid") {
    const subscriptionId = text(object.subscription);
    if (!subscriptionId) return;
    const status = type === "invoice.paid" ? "active" : "past_due";
    await admin.from("subscriptions").update({
      status,
      latest_invoice_id: text(object.id),
      updated_at: new Date().toISOString(),
    }).eq("stripe_subscription_id", subscriptionId);
  }
}

/** Applies price moves whose 30-day notice has passed. Called from the daily job. */
export async function applyDuePriceMoves(): Promise<number> {
  if (!await stripeReady()) return 0;
  const admin = createAdminClient();
  const today = todayUtc();
  const { data } = await admin
    .from("subscriptions")
    .select("id, stripe_subscription_id, pending_stripe_price_id, pending_switch_on")
    .lte("pending_switch_on", today)
    .neq("pending_stripe_price_id", "");
  let moved = 0;
  for (const row of data ?? []) {
    if (!row.stripe_subscription_id || !row.pending_stripe_price_id) continue;
    await changeSubscriptionPrice(row.stripe_subscription_id, row.pending_stripe_price_id);
    await admin.from("subscriptions").update({
      stripe_price_id: row.pending_stripe_price_id,
      pending_stripe_price_id: "",
      pending_switch_on: null,
      updated_at: new Date().toISOString(),
    }).eq("id", row.id);
    moved += 1;
  }
  return moved;
}

/** The short code a person copies. The signed license stays on the office PC after activation. */
export async function shareCodeFor(licenseId: string): Promise<string | null> {
  const admin = createAdminClient();
  const { data } = await admin.from("licenses").select("id, status, share_code").eq("id", licenseId).maybeSingle();
  if (!data || data.status === "revoked") return null;
  const existing = formatLicenseCode(String(data.share_code ?? ""));
  if (existing) return existing;
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const raw = newLicenseCode();
    const { error } = await admin.from("licenses").update({ share_code: raw }).eq("id", licenseId).is("share_code", null);
    if (!error) return formatLicenseCode(raw);
    if (!/duplicate|unique/i.test(error.message ?? "")) return null;
  }
  return null;
}

/** A key the account page can show before it is bound to a PC. */
export async function unboundKey(licenseId: string): Promise<string | null> {
  const admin = createAdminClient();
  const { data } = await admin.from("licenses").select("id, plan_name, copier_limit, billing, valid_until, company_name, status").eq("id", licenseId).maybeSingle();
  if (!data || data.status === "revoked") return null;
  const claims: LicenseClaims = {
    v: 1,
    lic: data.id,
    company: data.company_name,
    plan: data.plan_name,
    limit: data.copier_limit,
    billing: data.billing,
    until: String(data.valid_until).slice(0, 10),
    pc: "",
    iat: todayUtc(),
  };
  return signLicense(claims, licenseSigningKey());
}
