import { applyStripeEvent, claimEvent } from "@/lib/office-billing";
import { readStripeEvent, stripeWebhookSecret } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const secret = await stripeWebhookSecret();
  if (!secret) return new Response("Stripe webhook secret is not set.", { status: 503 });
  const payload = await request.text();
  const event = readStripeEvent(payload, request.headers.get("stripe-signature") ?? "", secret);
  if (!event || typeof event.id !== "string") return new Response("Bad signature.", { status: 400 });
  const fresh = await claimEvent(createAdminClient(), event.id);
  if (!fresh) return Response.json({ ok: true, duplicate: true });
  try {
    await applyStripeEvent(event);
  } catch (err) {
    console.error("stripe webhook", err);
    await createAdminClient().from("stripe_events").delete().eq("id", event.id);
    return new Response("Not applied.", { status: 500 });
  }
  return Response.json({ ok: true });
}
