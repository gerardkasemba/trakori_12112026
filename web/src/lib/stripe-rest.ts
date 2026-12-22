import "server-only";

import { createHmac, timingSafeEqual } from "node:crypto";
import { createAdminClient } from "@/lib/supabase/admin";

/** Stripe's REST API. Prices cannot be edited, so a price change creates a new one. */

export type StripeState = {
  ready: boolean;
  mode: "" | "test" | "live";
  source: "" | "server" | "admin";
  webhook: boolean;
  schema: boolean;
};

type StripeSecrets = { key: string; webhook: string; source: "" | "server" | "admin"; schema: boolean };

function modeOf(key: string): "" | "test" | "live" {
  if (key.startsWith("sk_live_")) return "live";
  if (key.startsWith("sk_test_")) return "test";
  return "";
}

async function loadSecrets(): Promise<StripeSecrets> {
  const envKey = (process.env.STRIPE_SECRET_KEY || "").trim();
  const envHook = (process.env.STRIPE_WEBHOOK_SECRET || "").trim();
  if (envKey) return { key: envKey, webhook: envHook, source: "server", schema: true };
  const { data, error } = await createAdminClient().from("stripe_settings").select("secret_key, webhook_secret").eq("id", 1).maybeSingle();
  if (error) {
    const missing = /schema cache|relation|does not exist/i.test(error.message);
    return { key: "", webhook: "", source: "", schema: !missing };
  }
  const key = String(data?.secret_key || "").trim();
  const webhook = String(data?.webhook_secret || "").trim();
  return { key, webhook, source: key ? "admin" : "", schema: true };
}

export async function stripeState(): Promise<StripeState> {
  const secrets = await loadSecrets();
  return {
    ready: Boolean(secrets.key),
    mode: modeOf(secrets.key),
    source: secrets.source,
    webhook: Boolean(secrets.webhook),
    schema: secrets.schema,
  };
}

export async function stripeReady(): Promise<boolean> {
  return (await stripeState()).ready;
}

export async function stripeWebhookSecret(): Promise<string> {
  return (await loadSecrets()).webhook;
}

type StripeObject = Record<string, unknown>;

export class StripeError extends Error {
  constructor(message: string) {
    super(message);
  }
}

export async function stripeAccount(key: string): Promise<{ id: string; livemode: boolean }> {
  const response = await fetch("https://api.stripe.com/v1/account", {
    headers: { Authorization: `Bearer ${key}` },
    cache: "no-store",
  });
  const json = (await response.json()) as StripeObject & { id?: string; livemode?: boolean };
  if (!response.ok || !json.id) throw new StripeError("Stripe did not accept that secret key.");
  return { id: String(json.id), livemode: Boolean(json.livemode) };
}

async function stripe(method: string, path: string, params?: URLSearchParams): Promise<StripeObject> {
  const key = (await loadSecrets()).key;
  if (!key) throw new StripeError("Stripe is not configured.");
  const response = await fetch(`https://api.stripe.com/v1/${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${key}`,
      ...(params ? { "Content-Type": "application/x-www-form-urlencoded" } : {}),
    },
    body: params,
  });
  const json = (await response.json()) as StripeObject & { error?: { message?: string } };
  if (!response.ok) throw new StripeError(json.error?.message || "Stripe refused the request.");
  return json;
}

export async function createProduct(name: string): Promise<string> {
  const product = await stripe("POST", "products", new URLSearchParams({ name: `TraKoRi ${name}` }));
  return String(product.id);
}

export async function createRecurringPrice(productId: string, cents: number, interval: "month" | "year"): Promise<string> {
  const price = await stripe(
    "POST",
    "prices",
    new URLSearchParams({
      product: productId,
      currency: "usd",
      unit_amount: String(cents),
      "recurring[interval]": interval,
    }),
  );
  return String(price.id);
}

export async function archivePrice(priceId: string): Promise<void> {
  if (!priceId) return;
  await stripe("POST", `prices/${priceId}`, new URLSearchParams({ active: "false" }));
}

export async function createCustomer(email: string, name: string): Promise<string> {
  const customer = await stripe("POST", "customers", new URLSearchParams({ email, name }));
  return String(customer.id);
}

export async function checkoutSession(input: {
  priceId: string;
  customerId: string;
  officeId: string;
  planId: string;
  interval: "monthly" | "yearly";
  successUrl: string;
  cancelUrl: string;
}): Promise<string> {
  const session = await stripe(
    "POST",
    "checkout/sessions",
    new URLSearchParams({
      mode: "subscription",
      customer: input.customerId,
      "line_items[0][price]": input.priceId,
      "line_items[0][quantity]": "1",
      success_url: input.successUrl,
      cancel_url: input.cancelUrl,
      client_reference_id: input.officeId,
      "metadata[office_id]": input.officeId,
      "metadata[plan_id]": input.planId,
      "metadata[interval]": input.interval,
      "subscription_data[metadata][office_id]": input.officeId,
      "subscription_data[metadata][plan_id]": input.planId,
      "subscription_data[metadata][interval]": input.interval,
      allow_promotion_codes: "true",
    }),
  );
  const url = session.url;
  if (typeof url !== "string" || !url) throw new StripeError("Stripe did not return a checkout page.");
  return url;
}

export async function portalSession(customerId: string, returnUrl: string): Promise<string> {
  const session = await stripe(
    "POST",
    "billing_portal/sessions",
    new URLSearchParams({ customer: customerId, return_url: returnUrl }),
  );
  const url = session.url;
  if (typeof url !== "string" || !url) throw new StripeError("Stripe did not return a billing page.");
  return url;
}

export async function subscriptionItemId(subscriptionId: string): Promise<string> {
  const subscription = await stripe("GET", `subscriptions/${subscriptionId}`);
  const items = subscription.items as { data?: { id?: string }[] } | undefined;
  const id = items?.data?.[0]?.id;
  if (!id) throw new StripeError("That subscription has no price to change.");
  return id;
}

export async function changeSubscriptionPrice(subscriptionId: string, priceId: string): Promise<void> {
  const item = await subscriptionItemId(subscriptionId);
  await stripe(
    "POST",
    `subscriptions/${subscriptionId}`,
    new URLSearchParams({
      "items[0][id]": item,
      "items[0][price]": priceId,
      proration_behavior: "none",
    }),
  );
}

export async function createPromotion(input: { code: string; percent?: number; amountCents?: number }): Promise<string> {
  const coupon = new URLSearchParams({ duration: "forever", name: input.code });
  if (input.percent) coupon.set("percent_off", String(input.percent));
  if (input.amountCents) {
    coupon.set("amount_off", String(input.amountCents));
    coupon.set("currency", "usd");
  }
  const created = await stripe("POST", "coupons", coupon);
  const promo = await stripe(
    "POST",
    "promotion_codes",
    new URLSearchParams({ coupon: String(created.id), code: input.code }),
  );
  return String(promo.id);
}

/** Stripe-Signature header. Rejects a signature older than five minutes. */
export function readStripeEvent(payload: string, header: string, secret: string): Record<string, unknown> | null {
  const fields = new Map<string, string[]>();
  for (const piece of header.split(",")) {
    const [key, value] = piece.split("=", 2);
    if (!key || !value) continue;
    const list = fields.get(key) ?? [];
    list.push(value);
    fields.set(key, list);
  }
  const stamp = fields.get("t")?.[0];
  const signatures = fields.get("v1") ?? [];
  if (!stamp || signatures.length === 0) return null;
  const age = Math.abs(Date.now() / 1000 - Number(stamp));
  if (!Number.isFinite(age) || age > 300) return null;
  const expected = createHmac("sha256", secret).update(`${stamp}.${payload}`).digest("hex");
  const matched = signatures.some((candidate) => {
    const left = Buffer.from(expected);
    const right = Buffer.from(candidate);
    return left.length === right.length && timingSafeEqual(left, right);
  });
  if (!matched) return null;
  try {
    const event = JSON.parse(payload) as Record<string, unknown>;
    return event && typeof event === "object" ? event : null;
  } catch {
    return null;
  }
}
