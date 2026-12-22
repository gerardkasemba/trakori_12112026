import { NextResponse } from "next/server";
import { getSession } from "@/lib/dealer";
import { siteUrl } from "@/lib/env";
import { portalSession, stripeReady } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

export async function POST() {
  const session = await getSession();
  if (!session) return NextResponse.redirect(new URL("/office/login?next=/account", siteUrl()));
  const { data: office } = await createAdminClient().from("office_accounts").select("stripe_customer_id").eq("user_id", session.userId).maybeSingle();
  if (!office?.stripe_customer_id || !await stripeReady()) return NextResponse.redirect(new URL("/account?billing=0", siteUrl()));
  try {
    const url = await portalSession(office.stripe_customer_id, `${siteUrl()}/account`);
    return NextResponse.redirect(url, 303);
  } catch (err) {
    console.error("portal", err);
    return NextResponse.redirect(new URL("/account?billing=0", siteUrl()));
  }
}
