import { NextResponse } from "next/server";
import { getSession } from "@/lib/dealer";
import { siteUrl } from "@/lib/env";
import { createCustomer, checkoutSession, stripeReady, StripeError } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const session = await getSession();
  if (!session) return NextResponse.redirect(new URL("/office/login?next=/pricing", siteUrl()));
  const form = await request.formData();
  const planId = String(form.get("plan") ?? "");
  const interval = form.get("interval") === "yearly" ? "yearly" : "monthly";
  const admin = createAdminClient();
  const { data: office } = await admin.from("office_accounts").select("id, email, company_name, stripe_customer_id, custom_monthly_cents, custom_yearly_cents").eq("user_id", session.userId).maybeSingle();
  if (!office) return NextResponse.redirect(new URL("/office/signup", siteUrl()));
  if (!await stripeReady()) return NextResponse.redirect(new URL("/pricing?stripe=0", siteUrl()));
  const { data: plan } = await admin.from("plans").select("id, name, contact_only, stripe_product_id, stripe_monthly_price_id, stripe_yearly_price_id, monthly_cents, yearly_cents").eq("id", planId).eq("visible", true).maybeSingle();
  if (!plan || plan.contact_only) return NextResponse.redirect(new URL("/pricing", siteUrl()));
  const custom = interval === "yearly" ? office.custom_yearly_cents : office.custom_monthly_cents;
  let priceId = interval === "yearly" ? plan.stripe_yearly_price_id : plan.stripe_monthly_price_id;
  if (custom && plan.stripe_product_id) {
    const { createRecurringPrice } = await import("@/lib/stripe-rest");
    priceId = await createRecurringPrice(plan.stripe_product_id, custom, interval === "yearly" ? "year" : "month");
  }
  if (!priceId) return NextResponse.redirect(new URL("/pricing?stripe=0", siteUrl()));
  try {
    let customer = office.stripe_customer_id as string;
    if (!customer) {
      customer = await createCustomer(office.email, office.company_name);
      await admin.from("office_accounts").update({ stripe_customer_id: customer }).eq("id", office.id);
    }
    const url = await checkoutSession({
      priceId,
      customerId: customer,
      officeId: office.id,
      planId: plan.id,
      interval,
      successUrl: `${siteUrl()}/account?paid=1`,
      cancelUrl: `${siteUrl()}/pricing`,
    });
    return NextResponse.redirect(url, 303);
  } catch (err) {
    console.error("checkout", err);
    const message = err instanceof StripeError ? "stripe=0" : "stripe=0";
    return NextResponse.redirect(new URL(`/pricing?${message}`, siteUrl()));
  }
}
