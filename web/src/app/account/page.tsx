import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { SiteHeader } from "@/components/site-header";
import { getSession } from "@/lib/dealer";
import { shareCodeFor } from "@/lib/office-billing";
import { money } from "@/lib/plan-change";
import { senderView, tenantFromOffice } from "@/lib/scan-send";
import { createAdminClient } from "@/lib/supabase/admin";
import { privateMetadata } from "@/lib/seo";
import { checkScanDomain, checkScanFrom, removeScanDomain, saveScanFrom, saveScanName, startScanDomain } from "./scan-actions";

export const metadata: Metadata = privateMetadata("Your plan", "/account");

export default async function AccountPage({ searchParams }: { searchParams: Promise<{ paid?: string; billing?: string; scan?: string; address?: string; name?: string; display?: string }> }) {
  const query = await searchParams;
  const session = await getSession();
  if (!session) redirect("/office/login?next=/account");
  const admin = createAdminClient();
  const { data: office } = await admin.from("office_accounts").select("id, company_name, email, stripe_customer_id").eq("user_id", session.userId).maybeSingle();
  if (!office) {
    return (
      <>
        <SiteHeader />
        <main className="mx-auto max-w-3xl px-6 py-12">
          <h1 className="text-3xl font-semibold">This sign-in is not an office account</h1>
          <p className="mt-3 text-muted">Dealer accounts use the dealer dashboard. An office that pays TraKoRi directly uses a separate account.</p>
          <div className="mt-6 flex gap-3">
            {session.dealer ? <Link href="/dashboard" className="btn btn-primary">Dealer dashboard</Link> : null}
            <Link href="/office/signup" className="btn btn-secondary">Create an office account</Link>
          </div>
        </main>
      </>
    );
  }
  const [{ data: subscription }, { data: license }] = await Promise.all([
    admin.from("subscriptions").select("status, interval, cents, period_end, pending_switch_on").eq("office_id", office.id).order("created_at", { ascending: false }).limit(1).maybeSingle(),
    admin.from("licenses").select("id, plan_name, status, valid_until, copier_limit, billing, company_name").eq("office_id", office.id).neq("status", "revoked").order("created_at", { ascending: false }).limit(1).maybeSingle(),
  ]);
  const { data: activation } = license
    ? await admin.from("license_activations").select("computer_name, moved_away_at").eq("license_id", license.id).is("moved_away_at", null).maybeSingle()
    : { data: null };
  let key = "";
  if (license) {
    try {
      key = (await shareCodeFor(license.id)) ?? "";
    } catch (err) {
      console.error("license key", err);
    }
  }
  const tenant = await tenantFromOffice(session.userId);
  let sender = null;
  try {
    sender = tenant ? await senderView(tenant) : null;
  } catch (err) {
    console.error("scan sender", err);
  }

  return (
    <>
      <SiteHeader />
      <main className="mx-auto max-w-3xl space-y-6 px-6 py-12">
        <div>
          <p className="eyebrow">{office.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Your plan</h1>
        </div>
        {query.paid ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Payment received. Paste the key into TraKoRi on the office PC. It starts working without a reinstall.</p> : null}
        {query.billing === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Billing could not be opened.</p> : null}
        {query.scan === "saved" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Add the DNS records below, then check again. Scans keep going out from the TraKoRi address until the domain is verified.</p> : null}
        {query.scan === "checked" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">TraKoRi checked the DNS records.</p> : null}
        {query.scan === "removed" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">This office is sending from the TraKoRi address again.</p> : null}
        {query.scan === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">The sending domain could not be updated. An admin may still need to set up Resend.</p> : null}
        {query.scan === "from" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">This office is sending from the TraKoRi address below.</p> : null}
        {query.scan === "from0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That TraKoRi address could not be saved. Enter only the name before @, using letters, numbers, dots, or hyphens, and pick a name another office is not using.</p> : null}
        {query.scan === "free" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">{query.address || "That TraKoRi address"} is available.</p> : null}
        {query.scan === "taken" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Another office already uses {query.address || "that TraKoRi address"}. Choose a different name.</p> : null}
        <section className="card p-6 text-sm">
          <h2 className="text-lg font-semibold">Plan</h2>
          {subscription ? (
            <dl className="mt-3 space-y-1">
              <div>{license?.plan_name ?? "Plan"} · {subscription.interval} · {money(subscription.cents)}</div>
              <div className="text-muted">Status: {subscription.status}{subscription.period_end ? ` · next payment ${String(subscription.period_end).slice(0, 10)}` : ""}</div>
              {subscription.pending_switch_on ? <div className="text-muted">The price changes on {subscription.pending_switch_on}.</div> : null}
            </dl>
          ) : (
            <p className="mt-3 text-muted">No plan yet. The free trial runs in the TraKoRi app on the office PC.</p>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            <Link href="/pricing" className="btn btn-secondary">Change plan</Link>
            {office.stripe_customer_id ? (
              <form action="/api/billing/portal" method="post"><button type="submit" className="btn btn-primary">Manage billing</button></form>
            ) : null}
          </div>
          {subscription?.status === "past_due" ? <p className="mt-3 text-bad">Update your card. TraKoRi keeps working until the current key expires, then for the grace days.</p> : null}
        </section>
        <section className="card p-6">
          <h2 className="text-lg font-semibold">License key</h2>
          {license && key ? (
            <>
              <p className="mt-2 text-sm text-muted">Licensed to {license.company_name}. {license.plan_name}{license.copier_limit == null ? ", every copier" : `, ${license.copier_limit} copiers`}. Valid until {license.valid_until}. {activation?.computer_name ? `On ${activation.computer_name}.` : "Not on a PC yet."}</p>
              <p className="mt-3 font-mono text-3xl font-semibold tracking-widest">{key}</p>
              <p className="mt-2 text-sm text-muted">In TraKoRi, open Settings, then License, and enter this code once. It works on that PC only.</p>
            </>
          ) : (
            <p className="mt-2 text-sm text-muted">A short code appears here once this office has a license.</p>
          )}
        </section>
        <section className="card p-6">
          <h2 className="text-lg font-semibold">Scan email</h2>
          <p className="mt-2 text-sm text-muted">Closed relay saves the scan on the office PC and emails it. Until this office verifies its own domain, the email comes from {sender?.managedAddress || "the TraKoRi address"}. Recipients see the From name.</p>
          {sender ? <p className="mt-2 text-sm">Now sending as {sender.fromDisplay} &lt;{sender.fromAddress}&gt;. {sender.sendMode === "native" ? "This office domain is verified." : "This office is using the TraKoRi address."}</p> : <p className="mt-2 text-sm text-muted">Scan sending appears here after Resend is in the database.</p>}
          {sender?.sendMode !== "native" ? (
            <form action={saveScanFrom} className="mt-4 grid max-w-xl gap-3">
              <label className="text-sm">From name
                <input name="from_display" defaultValue={query.display || sender?.fromDisplay || ""} placeholder="Office name" autoComplete="organization" className="input mt-1" />
              </label>
              <label className="text-sm">TraKoRi address
                <span className="mt-1 flex items-center gap-2">
                  <input name="managed_from" defaultValue={query.name || sender?.managedFrom || sender?.defaultManagedFrom || "scan"} placeholder={sender?.defaultManagedFrom || "scan"} autoComplete="off" spellCheck={false} className="input" />
                  <span className="whitespace-nowrap">@{sender?.managedDomain || "trakori.com"}</span>
                </span>
              </label>
              <div className="flex flex-wrap gap-2">
                <button type="submit" formAction={checkScanFrom} className="btn btn-secondary">Check this address</button>
                <button type="submit" className="btn btn-primary">Save this address</button>
              </div>
            </form>
          ) : (
            <form action={saveScanName} className="mt-4 grid max-w-xl gap-3">
              <label className="text-sm">From name
                <input name="from_display" defaultValue={sender?.fromDisplay || ""} placeholder="Office name" autoComplete="organization" className="input mt-1" />
              </label>
              <button type="submit" className="btn btn-primary w-fit">Save From name</button>
            </form>
          )}
          <form action={startScanDomain} className="mt-4 grid max-w-xl gap-3">
            <label className="text-sm">Office domain<input name="domain" defaultValue={sender?.pendingDomain || sender?.domain || ""} placeholder="smithdental.com" className="input mt-1" required /></label>
            <button type="submit" className="btn btn-primary w-fit">Use this domain</button>
          </form>
          {(sender?.pendingRecords.length ? sender.pendingRecords : sender?.dnsRecords ?? []).length ? (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead><tr><th className="py-2 pr-3">Type</th><th className="py-2 pr-3">Name</th><th className="py-2">Value</th></tr></thead>
                <tbody>
                  {(sender?.pendingRecords.length ? sender.pendingRecords : sender?.dnsRecords ?? []).map((record) => (
                    <tr key={`${record.type}-${record.name}-${record.value}`} className="border-t border-line">
                      <td className="py-2 pr-3">{record.type}</td>
                      <td className="py-2 pr-3 font-mono">{record.name}</td>
                      <td className="break-all py-2 font-mono">{record.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <div className="mt-4 flex flex-wrap gap-2">
            <form action={checkScanDomain}><button type="submit" className="btn btn-secondary">Check DNS again</button></form>
            {sender?.domain || sender?.pendingDomain ? <form action={removeScanDomain}><button type="submit" className="btn btn-secondary">Use the TraKoRi address</button></form> : null}
          </div>
        </section>
      </main>
    </>
  );
}
