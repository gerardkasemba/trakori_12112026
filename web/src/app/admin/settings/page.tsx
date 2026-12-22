import type { Metadata } from "next";
import { connectStripe, disconnectStripe, saveSettings } from "../catalog-actions";
import { siteUrl } from "@/lib/env";
import { loadPlanCopy } from "@/lib/plan-benefits";
import { stripeState } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Settings" };

export default async function SettingsPage({ searchParams }: { searchParams: Promise<{ saved?: string; bad?: string; benefits?: string; stripe?: string; stripe_schema?: string; stripe_saved?: string; stripe_plan?: string; stripe_off?: string; version?: string }> }) {
  const query = await searchParams;
  const admin = createAdminClient();
  const [{ data }, copy, stripe, versionResult] = await Promise.all([
    admin.from("platform_settings").select("trial_days, grace_days, yearly_discount_label").eq("id", 1).maybeSingle(),
    loadPlanCopy(admin),
    stripeState(),
    admin.from("platform_settings").select("host_version").eq("id", 1).maybeSingle(),
  ]);
  const versionReady = !versionResult.error;
  const hostVersion = String(versionResult.data?.host_version ?? "1.0.0");
  const webhookUrl = `${siteUrl()}/api/stripe/webhook`;
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Settings</h1>
        <p className="mt-2 text-muted">Trial length, the words on the pricing page, and the Stripe account that charges an office. Resend for scan email is on the Resend page.</p>
      </div>
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {query.bad ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Check the numbers and leave at least one benefit in each list.</p> : null}
      {query.benefits === "0" || !copy.ready ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">The benefit lists are not in the database yet. Run supabase/migrations/20261212000600_plan_benefits.sql in the Supabase SQL editor, then save again.</p> : null}
      <section className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">Stripe</h2>
        <p className="text-sm text-muted">Office checkout uses this account. The secret key stays on the server. This page never shows it again after you connect.</p>
        {query.stripe_schema === "0" || !stripe.schema ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">Stripe is not in the database yet. Run supabase/migrations/20261212001100_stripe_settings.sql in the Supabase SQL editor, then connect again.</p> : null}
        {query.stripe_saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Stripe is connected. The pricing page can charge the office plan.</p> : null}
        {query.stripe_off ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">Stripe is disconnected. Checkout stays off.</p> : null}
        {query.stripe === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Stripe did not accept those keys. Use a secret key that starts with sk_test_ or sk_live_, and a webhook secret that starts with whsec_.</p> : null}
        {query.stripe === "live" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">A live key charges real cards. Check the live box, then connect again.</p> : null}
        {query.stripe === "server" ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">This server already has a Stripe key in its environment. That key is the one checkout uses.</p> : null}
        {query.stripe_plan === "0" ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">Stripe is saved, but the office price was not created there. Connect again after the plan has a monthly and a yearly price.</p> : null}
        {stripe.ready ? <p className="text-sm">Payments are on{stripe.mode === "live" ? " in live mode. Real cards are charged." : stripe.mode === "test" ? " in test mode. Cards are not really charged." : "."} {stripe.source === "server" ? "The key comes from the server environment." : "The key was saved by an admin."} {stripe.webhook ? "The webhook secret is saved." : "The webhook secret is missing, so a paid checkout will not unlock the office."}</p> : <p className="text-sm">Payments are off.</p>}
        <p className="text-sm">In Stripe, add a webhook endpoint for this address. Send checkout.session.completed, customer.subscription.created, customer.subscription.updated, customer.subscription.deleted, invoice.paid, and invoice.payment_failed. Then paste the signing secret below.</p>
        <p className="break-all rounded-lg bg-soft px-3 py-2 font-mono text-sm">{webhookUrl}</p>
        {stripe.source === "server" ? null : (
          <form action={connectStripe} className="grid max-w-xl gap-4">
            <label className="text-sm">Secret key<input name="secret_key" type="password" autoComplete="off" placeholder={stripe.ready ? "Saved. Paste a new key to replace it." : "sk_test_..."} className="input mt-1" /></label>
            <label className="text-sm">Webhook signing secret<input name="webhook_secret" type="password" autoComplete="off" placeholder={stripe.webhook ? "Saved. Paste a new secret to replace it." : "whsec_..."} className="input mt-1" /></label>
            <label className="flex items-start gap-2 text-sm"><input name="live_ok" type="checkbox" value="1" className="mt-1" /> This is the live Stripe account. Real cards will be charged.</label>
            <button type="submit" className="btn btn-primary w-fit">Connect Stripe</button>
          </form>
        )}
        {stripe.source === "admin" ? (
          <form action={disconnectStripe}>
            <button type="submit" className="btn btn-secondary">Disconnect Stripe</button>
          </form>
        ) : null}
      </section>
      <form action={saveSettings} className="space-y-6">
        {query.version === "0" || !versionReady ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">The program version is not in the database yet. Run supabase/migrations/20261212001200_host_version.sql in the Supabase SQL editor, then save again.</p> : null}
        <section className="card p-6">
          <h2 className="text-lg font-semibold">Program update</h2>
          <p className="mt-1 text-sm text-muted">Set this after you publish a new installer. An office PC on an older program shows a notice to download it and choose Update. The download is the same file as on the homepage.</p>
          {versionReady ? <label className="mt-4 block max-w-xs text-sm">Latest version<input name="host_version" defaultValue={hostVersion} pattern="\d+(\.\d+){1,3}" className="input mt-1" required /></label> : null}
        </section>
        <section className="card p-6">
          <h2 className="text-lg font-semibold">New office PCs</h2>
          <p className="mt-1 text-sm text-muted">An office that already started a trial keeps its end date. To add days to one of those PCs, use Trials. Set the length to 0 to offer no free trial.</p>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <label className="text-sm">Trial length, days<input name="trial_days" type="number" min={0} max={365} defaultValue={data?.trial_days ?? copy.trialDays} className="input mt-1" required /></label>
            <label className="text-sm">Grace days after a trial or a payment ends<input name="grace_days" type="number" min={0} max={90} defaultValue={data?.grace_days ?? 7} className="input mt-1" required /></label>
          </div>
        </section>
        <section className="card p-6">
          <h2 className="text-lg font-semibold">Pricing page</h2>
          <p className="mt-1 text-sm text-muted">One benefit per line. The prices themselves are on Plans.</p>
          <label className="mt-4 block max-w-md text-sm">Yearly discount label<input name="yearly_discount_label" defaultValue={data?.yearly_discount_label ?? copy.yearlyLabel} maxLength={80} className="input mt-1" required /></label>
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <label className="text-sm">Free benefits<textarea name="free_benefits" rows={8} defaultValue={copy.free} className="input mt-1" required /></label>
            <label className="text-sm">Monthly benefits<textarea name="monthly_benefits" rows={8} defaultValue={copy.monthly} className="input mt-1" required /></label>
            <label className="text-sm">Yearly benefits<textarea name="yearly_benefits" rows={8} defaultValue={copy.yearly} className="input mt-1" required /></label>
          </div>
        </section>
        <button type="submit" className="btn btn-primary">Save</button>
      </form>
    </>
  );
}
