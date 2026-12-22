"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { newLicenseCode } from "@/lib/codes";
import { requireAdmin } from "@/lib/dealer";
import { sendEmail } from "@/lib/notify";
import { addDays, money, switchOn } from "@/lib/plan-change";
import { archivePrice, createProduct, createPromotion, createRecurringPrice, stripeAccount, stripeReady, StripeError } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

function centsOf(raw: FormDataEntryValue | null): number | null {
  const text = String(raw ?? "").trim();
  if (!text) return null;
  if (!/^\d+(\.\d{1,2})?$/.test(text)) return null;
  return Math.round(Number(text) * 100);
}

async function logChange(admin: ReturnType<typeof createAdminClient>, email: string, userId: string, subject: string, field: string, oldValue: string, newValue: string) {
  if (oldValue === newValue) return;
  await admin.from("price_changes").insert({
    admin_user_id: userId,
    admin_email: email,
    subject,
    field,
    old_value: oldValue,
    new_value: newValue,
  });
}

export async function savePlan(planId: string, form: FormData): Promise<void> {
  const session = await requireAdmin();
  const admin = createAdminClient();
  const { data: plan } = await admin.from("plans").select("*").eq("id", planId).maybeSingle();
  if (!plan) redirect("/admin/plans");
  const name = String(form.get("name") ?? "").trim().slice(0, 80);
  const limitText = String(form.get("copier_limit") ?? "").trim();
  const contact = form.get("contact_only") === "1";
  const monthly = contact ? null : centsOf(form.get("monthly"));
  const yearly = contact ? null : centsOf(form.get("yearly"));
  const visible = form.get("visible") === "1";
  const sort = Number(form.get("sort_order") ?? plan.sort_order);
  if (!name || (!contact && (monthly == null || yearly == null))) redirect("/admin/plans?bad=1");
  const limit = contact || !limitText ? null : Number(limitText);
  if (limit !== null && (!Number.isInteger(limit) || limit < 1)) redirect("/admin/plans?bad=1");
  const priceChanged = monthly !== plan.monthly_cents || yearly !== plan.yearly_cents;
  if (priceChanged && form.get("confirm") !== "yes") redirect(`/admin/plans?confirm=${planId}`);
  let monthlyId = plan.stripe_monthly_price_id as string;
  let yearlyId = plan.stripe_yearly_price_id as string;
  let productId = plan.stripe_product_id as string;
  if (priceChanged && !contact && await stripeReady()) {
    try {
      if (!productId) productId = await createProduct(name);
      if (monthly !== plan.monthly_cents && monthly != null) {
        const created = await createRecurringPrice(productId, monthly, "month");
        await archivePrice(monthlyId);
        await admin.from("plan_prices").insert({ plan_id: planId, interval: "monthly", cents: monthly, stripe_price_id: created, archived_at: null });
        if (monthlyId) await admin.from("plan_prices").update({ archived_at: new Date().toISOString() }).eq("stripe_price_id", monthlyId);
        monthlyId = created;
      }
      if (yearly !== plan.yearly_cents && yearly != null) {
        const created = await createRecurringPrice(productId, yearly, "year");
        await archivePrice(yearlyId);
        await admin.from("plan_prices").insert({ plan_id: planId, interval: "yearly", cents: yearly, stripe_price_id: created });
        if (yearlyId) await admin.from("plan_prices").update({ archived_at: new Date().toISOString() }).eq("stripe_price_id", yearlyId);
        yearlyId = created;
      }
    } catch (err) {
      console.error("stripe price", err);
      redirect("/admin/plans?stripe=0");
    }
  }
  await admin.from("plans").update({
    name,
    copier_limit: limit,
    contact_only: contact,
    monthly_cents: monthly,
    yearly_cents: yearly,
    visible,
    sort_order: Number.isInteger(sort) ? sort : plan.sort_order,
    stripe_product_id: productId,
    stripe_monthly_price_id: monthlyId,
    stripe_yearly_price_id: yearlyId,
    updated_at: new Date().toISOString(),
  }).eq("id", planId);
  await logChange(admin, session.email, session.userId, plan.slug, "monthly_cents", String(plan.monthly_cents ?? ""), String(monthly ?? ""));
  await logChange(admin, session.email, session.userId, plan.slug, "yearly_cents", String(plan.yearly_cents ?? ""), String(yearly ?? ""));
  await logChange(admin, session.email, session.userId, plan.slug, "copier_limit", String(plan.copier_limit ?? ""), String(limit ?? ""));
  revalidatePath("/admin/plans");
  revalidatePath("/pricing");
  redirect("/admin/plans?saved=1");
}

export async function addPlan(form: FormData): Promise<void> {
  const session = await requireAdmin();
  const name = String(form.get("name") ?? "").trim();
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
  if (slug.length < 2) redirect("/admin/plans?bad=1");
  const admin = createAdminClient();
  const { error } = await admin.from("plans").insert({ slug, name, contact_only: true, visible: false, sort_order: 50 });
  if (error) redirect("/admin/plans?bad=1");
  await logChange(admin, session.email, session.userId, slug, "plan", "", "added");
  revalidatePath("/admin/plans");
  redirect("/admin/plans?saved=1");
}

export async function moveSubscribers(planId: string): Promise<void> {
  const session = await requireAdmin();
  const admin = createAdminClient();
  const { data: plan } = await admin.from("plans").select("name, slug, stripe_monthly_price_id, stripe_yearly_price_id, monthly_cents, yearly_cents").eq("id", planId).maybeSingle();
  if (!plan) redirect("/admin/plans");
  const { data: rows } = await admin.from("subscriptions").select("id, office_id, stripe_subscription_id, stripe_price_id, interval, period_end, cents").eq("plan_id", planId).in("status", ["active", "past_due", "trialing"]);
  const now = new Date();
  for (const row of rows ?? []) {
    const next = row.interval === "yearly" ? plan.stripe_yearly_price_id : plan.stripe_monthly_price_id;
    if (!next || next === row.stripe_price_id) continue;
    const periodEnd = row.period_end ? new Date(row.period_end) : now;
    const when = switchOn(periodEnd, now, row.interval === "yearly" ? "yearly" : "monthly");
    const day = when.toISOString().slice(0, 10);
    await admin.from("subscriptions").update({ pending_stripe_price_id: next, pending_switch_on: day }).eq("id", row.id);
    const { data: office } = await admin.from("office_accounts").select("email").eq("id", row.office_id).maybeSingle();
    const nextCents = row.interval === "yearly" ? plan.yearly_cents : plan.monthly_cents;
    if (office?.email) {
      await sendEmail(
        office.email,
        "Your TraKoRi price is changing",
        `Your ${plan.name} plan stays ${money(row.cents)} until ${day}. After that it is ${money(nextCents)} ${row.interval}.`,
      );
    }
    await logChange(admin, session.email, session.userId, plan.slug, "move_subscribers", String(row.cents), `${nextCents} on ${day}`);
  }
  revalidatePath("/admin/plans");
  redirect("/admin/plans?moved=1");
}

export async function saveSettings(form: FormData): Promise<void> {
  const session = await requireAdmin();
  const trial = Number(form.get("trial_days"));
  const grace = Number(form.get("grace_days"));
  const label = String(form.get("yearly_discount_label") ?? "").trim().slice(0, 80);
  const freeBenefits = String(form.get("free_benefits") ?? "").trim().slice(0, 2000);
  const monthlyBenefits = String(form.get("monthly_benefits") ?? "").trim().slice(0, 2000);
  const yearlyBenefits = String(form.get("yearly_benefits") ?? "").trim().slice(0, 2000);
  if (!Number.isInteger(trial) || trial < 0 || trial > 365) redirect("/admin/settings?bad=1");
  if (!Number.isInteger(grace) || grace < 0 || grace > 90) redirect("/admin/settings?bad=1");
  if (!label || !freeBenefits || !monthlyBenefits || !yearlyBenefits) redirect("/admin/settings?bad=1");
  const postedVersion = String(form.get("host_version") ?? "").trim();
  if (postedVersion && !/^\d+(\.\d+){1,3}$/.test(postedVersion)) redirect("/admin/settings?bad=1");
  const admin = createAdminClient();
  const { data: current, error: readError } = await admin.from("platform_settings").select("trial_days, grace_days, yearly_discount_label, free_benefits, monthly_benefits, yearly_benefits").eq("id", 1).single();
  if (readError || !current) redirect(/column|schema cache/i.test(readError?.message ?? "") ? "/admin/settings?benefits=0" : "/admin/settings?bad=1");
  const { error } = await admin.from("platform_settings").update({
    trial_days: trial,
    grace_days: grace,
    yearly_discount_label: label,
    free_benefits: freeBenefits,
    monthly_benefits: monthlyBenefits,
    yearly_benefits: yearlyBenefits,
    updated_at: new Date().toISOString(),
  }).eq("id", 1);
  if (error) redirect("/admin/settings?benefits=0");
  await logChange(admin, session.email, session.userId, "settings", "trial_days", String(current.trial_days), String(trial));
  await logChange(admin, session.email, session.userId, "settings", "grace_days", String(current.grace_days), String(grace));
  await logChange(admin, session.email, session.userId, "settings", "yearly_discount_label", current.yearly_discount_label, label);
  if (postedVersion) {
    const { data: versionRow } = await admin.from("platform_settings").select("host_version").eq("id", 1).maybeSingle();
    const { error: versionError } = await admin.from("platform_settings").update({ host_version: postedVersion }).eq("id", 1);
    if (versionError) redirect("/admin/settings?version=0");
    await logChange(admin, session.email, session.userId, "settings", "host_version", String(versionRow?.host_version ?? ""), postedVersion);
  }
  revalidatePath("/admin/settings");
  revalidatePath("/pricing");
  redirect("/admin/settings?saved=1");
}

async function syncOfficePlan(admin: ReturnType<typeof createAdminClient>): Promise<void> {
  const { data: plan } = await admin.from("plans").select("id, name, monthly_cents, yearly_cents, stripe_product_id, stripe_monthly_price_id, stripe_yearly_price_id").eq("visible", true).eq("contact_only", false).order("sort_order").limit(1).maybeSingle();
  if (!plan || plan.monthly_cents == null || plan.yearly_cents == null) return;
  let productId = String(plan.stripe_product_id || "");
  if (!productId) productId = await createProduct(String(plan.name));
  let monthlyId = String(plan.stripe_monthly_price_id || "");
  let yearlyId = String(plan.stripe_yearly_price_id || "");
  if (!monthlyId) monthlyId = await createRecurringPrice(productId, plan.monthly_cents, "month");
  if (!yearlyId) yearlyId = await createRecurringPrice(productId, plan.yearly_cents, "year");
  await admin.from("plans").update({
    stripe_product_id: productId,
    stripe_monthly_price_id: monthlyId,
    stripe_yearly_price_id: yearlyId,
  }).eq("id", plan.id);
}

export async function connectStripe(form: FormData): Promise<void> {
  const session = await requireAdmin();
  if ((process.env.STRIPE_SECRET_KEY || "").trim()) redirect("/admin/settings?stripe=server");
  const pastedKey = String(form.get("secret_key") ?? "").trim();
  const pastedHook = String(form.get("webhook_secret") ?? "").trim();
  const admin = createAdminClient();
  const { data: current, error } = await admin.from("stripe_settings").select("secret_key, webhook_secret, mode").eq("id", 1).maybeSingle();
  if (error) redirect("/admin/settings?stripe_schema=0");
  const key = pastedKey || String(current?.secret_key || "");
  const hook = pastedHook || String(current?.webhook_secret || "");
  const mode = key.startsWith("sk_live_") ? "live" : key.startsWith("sk_test_") ? "test" : "";
  if (!mode || !hook.startsWith("whsec_")) redirect("/admin/settings?stripe=0");
  if (mode === "live" && form.get("live_ok") !== "1") redirect("/admin/settings?stripe=live");
  let account: { id: string; livemode: boolean };
  try {
    account = await stripeAccount(key);
  } catch (err) {
    if (err instanceof StripeError) redirect("/admin/settings?stripe=0");
    throw err;
  }
  if (account.livemode !== (mode === "live")) redirect("/admin/settings?stripe=0");
  const { error: writeError } = await admin.from("stripe_settings").upsert({
    id: 1,
    secret_key: key,
    webhook_secret: hook,
    mode,
    account_id: account.id,
    updated_at: new Date().toISOString(),
  });
  if (writeError) redirect("/admin/settings?stripe_schema=0");
  if (current?.mode && current.mode !== mode) {
    await admin.from("plans").update({ stripe_product_id: "", stripe_monthly_price_id: "", stripe_yearly_price_id: "" }).eq("visible", true);
  }
  try {
    await syncOfficePlan(admin);
  } catch (err) {
    console.error("stripe plan", err instanceof StripeError ? "Stripe did not create the plan price." : err);
    redirect("/admin/settings?stripe_plan=0");
  }
  await logChange(admin, session.email, session.userId, "settings", "stripe", current?.mode || "off", mode);
  revalidatePath("/admin/settings");
  revalidatePath("/pricing");
  revalidatePath("/admin/plans");
  redirect("/admin/settings?stripe_saved=1");
}

export async function disconnectStripe(): Promise<void> {
  const session = await requireAdmin();
  if ((process.env.STRIPE_SECRET_KEY || "").trim()) redirect("/admin/settings?stripe=server");
  const admin = createAdminClient();
  const { data: current, error } = await admin.from("stripe_settings").select("mode").eq("id", 1).maybeSingle();
  if (error) redirect("/admin/settings?stripe_schema=0");
  const { error: writeError } = await admin.from("stripe_settings").update({
    secret_key: "",
    webhook_secret: "",
    mode: "",
    account_id: "",
    updated_at: new Date().toISOString(),
  }).eq("id", 1);
  if (writeError) redirect("/admin/settings?stripe_schema=0");
  await logChange(admin, session.email, session.userId, "settings", "stripe", current?.mode || "off", "off");
  revalidatePath("/admin/settings");
  revalidatePath("/pricing");
  redirect("/admin/settings?stripe_off=1");
}

export async function addDiscount(form: FormData): Promise<void> {
  await requireAdmin();
  const code = String(form.get("code") ?? "").trim().toUpperCase().replace(/[^A-Z0-9-]/g, "").slice(0, 40);
  const percent = form.get("kind") === "percent" ? Number(form.get("percent")) : null;
  const amount = form.get("kind") === "amount" ? centsOf(form.get("amount")) : null;
  if (code.length < 2 || (percent == null && amount == null)) redirect("/admin/discounts?bad=1");
  if (percent != null && (!Number.isInteger(percent) || percent < 1 || percent > 100)) redirect("/admin/discounts?bad=1");
  let stripeId = "";
  if (await stripeReady()) {
    try {
      stripeId = await createPromotion({ code, ...(percent ? { percent } : {}), ...(amount ? { amountCents: amount } : {}) });
    } catch (err) {
      if (err instanceof StripeError) redirect("/admin/discounts?stripe=0");
      throw err;
    }
  }
  const { error } = await createAdminClient().from("discount_codes").insert({
    code,
    percent_off: percent,
    amount_off_cents: amount,
    stripe_promotion_code_id: stripeId,
    active: true,
  });
  if (error) redirect("/admin/discounts?bad=1");
  revalidatePath("/admin/discounts");
  redirect("/admin/discounts?saved=1");
}

export async function endDiscount(id: string): Promise<void> {
  await requireAdmin();
  await createAdminClient().from("discount_codes").update({ active: false }).eq("id", id);
  revalidatePath("/admin/discounts");
}

export async function saveCustomPrice(officeId: string, form: FormData): Promise<void> {
  const session = await requireAdmin();
  const monthly = centsOf(form.get("custom_monthly"));
  const yearly = centsOf(form.get("custom_yearly"));
  const limitText = String(form.get("custom_copier_limit") ?? "").trim();
  const limit = limitText ? Number(limitText) : null;
  if ((form.get("custom_monthly") && monthly == null) || (limit !== null && (!Number.isInteger(limit) || limit < 1))) {
    redirect(`/admin/offices/${officeId}?bad=1`);
  }
  const admin = createAdminClient();
  await admin.from("office_accounts").update({
    custom_monthly_cents: monthly,
    custom_yearly_cents: yearly,
    custom_copier_limit: limit,
  }).eq("id", officeId);
  await logChange(admin, session.email, session.userId, officeId, "custom_price", "", `${monthly ?? ""}/${yearly ?? ""}/${limit ?? ""}`);
  revalidatePath(`/admin/offices/${officeId}`);
  redirect(`/admin/offices/${officeId}?saved=1`);
}

async function freeKeyInUse(licenseId: string): Promise<string | null> {
  if (!/^[0-9a-f-]{36}$/i.test(licenseId)) return null;
  const admin = createAdminClient();
  const { data: license } = await admin.from("licenses").select("id, company_name, issued_cents, status").eq("id", licenseId).maybeSingle();
  if (!license || license.issued_cents !== 0 || license.status === "revoked") return null;
  const { data: activation } = await admin.from("license_activations").select("id").eq("license_id", licenseId).is("moved_away_at", null).maybeSingle();
  if (!activation) return null;
  return String(license.company_name ?? "");
}

export async function revokeFreeLicense(licenseId: string): Promise<void> {
  const session = await requireAdmin();
  const company = await freeKeyInUse(licenseId);
  if (!company) redirect("/admin/licenses?free=0");
  const admin = createAdminClient();
  const { error } = await admin.from("licenses").update({ status: "revoked", revoked_at: new Date().toISOString() }).eq("id", licenseId).eq("issued_cents", 0);
  if (error) redirect("/admin/licenses?free=0");
  await logChange(admin, session.email, session.userId, company.slice(0, 80) || "license", "license", "free", "revoked");
  revalidatePath("/admin/licenses");
  revalidatePath("/admin");
  redirect("/admin/licenses?saved=1");
}

export async function deleteFreeLicense(licenseId: string): Promise<void> {
  const session = await requireAdmin();
  const company = await freeKeyInUse(licenseId);
  if (!company) redirect("/admin/licenses?free=0");
  const admin = createAdminClient();
  const { error } = await admin.from("licenses").delete().eq("id", licenseId).eq("issued_cents", 0);
  if (error) redirect("/admin/licenses?free=0");
  await logChange(admin, session.email, session.userId, company.slice(0, 80) || "license", "license", "free", "deleted");
  revalidatePath("/admin/licenses");
  revalidatePath("/admin");
  redirect("/admin/licenses?saved=1");
}

export async function revokeLicense(licenseId: string, officeId: string): Promise<void> {
  await requireAdmin();
  await createAdminClient().from("licenses").update({ status: "revoked", revoked_at: new Date().toISOString() }).eq("id", licenseId);
  revalidatePath(`/admin/offices/${officeId}`);
}

export async function reissueLicense(licenseId: string, officeId: string): Promise<void> {
  await requireAdmin();
  await createAdminClient().from("licenses").update({ status: "active", revoked_at: null, move_reset_at: new Date().toISOString() }).eq("id", licenseId);
  revalidatePath(`/admin/offices/${officeId}`);
}

export async function saveTrialCompany(form: FormData): Promise<void> {
  await requireAdmin();
  const hash = String(form.get("pc_hash") ?? "").trim();
  const company = String(form.get("company_name") ?? "").trim().replace(/\s+/g, " ").slice(0, 160);
  if (!/^[a-f0-9]{64}$/.test(hash) || company.length < 2) redirect("/admin/trials?bad=1");
  const { error } = await createAdminClient().from("trials").update({ company_name: company }).eq("pc_hash", hash);
  if (error) redirect(/company_name|column|schema cache/i.test(error.message ?? "") ? "/admin/trials?company=0" : "/admin/trials?bad=1");
  revalidatePath("/admin/trials");
  revalidatePath("/admin");
  redirect("/admin/trials?saved=1");
}

export async function extendTrial(form: FormData): Promise<void> {
  await requireAdmin();
  const hash = String(form.get("pc_hash") ?? "").trim();
  const days = Number(form.get("days"));
  const officeId = String(form.get("office_id") ?? "");
  const back = officeId ? `/admin/offices/${officeId}` : "/admin/trials";
  const step = form.get("direction") === "remove" ? -1 : 1;
  if (!/^[a-f0-9]{64}$/.test(hash) || !Number.isInteger(days) || days < 1 || days > 365) redirect(`${back}?bad=1`);
  const admin = createAdminClient();
  const { data } = await admin.from("trials").select("started_on, ends_on").eq("pc_hash", hash).maybeSingle();
  if (!data) redirect(`${back}?bad=1`);
  const started = String(data.started_on).slice(0, 10);
  let ends = addDays(String(data.ends_on).slice(0, 10), step * days);
  if (ends < started) ends = started;
  await admin.from("trials").update({ ends_on: ends }).eq("pc_hash", hash);
  redirect(`${back}?saved=1`);
}

export async function issueLicense(form: FormData): Promise<void> {
  const session = await requireAdmin();
  const company = String(form.get("company_name") ?? "").trim().replace(/\s+/g, " ").slice(0, 160);
  const billing = form.get("billing") === "yearly" ? "yearly" : "monthly";
  const months = Number(form.get("months"));
  const offer = String(form.get("offer") ?? "free");
  if (company.length < 2 || !Number.isInteger(months) || months < 1 || months > 36) redirect("/admin/licenses?bad=1");
  const admin = createAdminClient();
  const { data: plan } = await admin.from("plans").select("id, name, monthly_cents, yearly_cents").eq("visible", true).eq("contact_only", false).order("sort_order").limit(1).maybeSingle();
  const list = billing === "yearly" ? plan?.yearly_cents : plan?.monthly_cents;
  let cents = 0;
  if (offer === "percent") {
    const percent = Number(form.get("percent"));
    if (!Number.isInteger(percent) || percent < 1 || percent > 100 || typeof list !== "number") redirect("/admin/licenses?bad=1");
    cents = Math.round(list * (100 - percent) / 100);
  } else if (offer === "amount") {
    const amount = centsOf(form.get("amount"));
    if (amount == null || amount < 0) redirect("/admin/licenses?bad=1");
    cents = amount;
  } else if (offer !== "free") {
    redirect("/admin/licenses?bad=1");
  }
  const until = monthsAhead(months);
  let data: { id: string } | null = null;
  let error: { message: string } | null = null;
  for (let attempt = 0; attempt < 5 && !data; attempt += 1) {
    const result = await admin.from("licenses").insert({
      office_id: null,
      plan_id: plan?.id ?? null,
      plan_name: plan?.name ?? "Office",
      copier_limit: null,
      billing,
      status: "active",
      valid_until: until,
      company_name: company,
      issued_cents: cents,
      share_code: newLicenseCode(),
    }).select("id").maybeSingle();
    data = result.data;
    error = result.error;
    if (error && !/duplicate|unique/i.test(error.message)) break;
  }
  if (error || !data) redirect(/office_id|issued_cents|share_code|column|schema cache|null/i.test(error?.message ?? "") ? "/admin/licenses?schema=0" : "/admin/licenses?bad=1");
  await logChange(admin, session.email, session.userId, company, "license", "", `${billing} ${cents} until ${until}`);
  revalidatePath("/admin/licenses");
  redirect(`/admin/licenses?issued=${data.id}`);
}

function monthsAhead(months: number): string {
  const now = new Date();
  const end = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + months, now.getUTCDate()));
  return end.toISOString().slice(0, 10);
}
