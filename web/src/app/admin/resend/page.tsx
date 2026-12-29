import type { Metadata } from "next";
import { checkManagedDomain, connectResend, disconnectResend, saveManagedDomain } from "./actions";
import { resendState } from "@/lib/resend";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Resend" };

export default async function ResendPage({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const query = await searchParams;
  const admin = createAdminClient();
  const [state, fullSenders] = await Promise.all([
    resendState(),
    admin.from("scan_senders").select("display_name, send_mode, domain, domain_status, reply_to, managed_from, updated_at").order("updated_at", { ascending: false }).limit(50),
  ]);
  const senders = fullSenders.error && /managed_from|column|schema cache/i.test(fullSenders.error.message)
    ? await admin.from("scan_senders").select("display_name, send_mode, domain, domain_status, reply_to, updated_at").order("updated_at", { ascending: false }).limit(50)
    : fullSenders;
  const schemaMissing = query.schema === "0" || !state.schema || Boolean(senders.error);
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Resend</h1>
        <p className="mt-2 text-muted">One TraKoRi Resend account sends closed-relay scans. The API key stays on the server. Offices never see it.</p>
      </div>
      {schemaMissing ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">This site still cannot see the Resend tables. In the Supabase project this site uses, open the SQL editor and run all of supabase/migrations/20261220000100_resend_scan_relay.sql. The result must show true for resend_settings, scan_senders, and scan_links. Then refresh this page.</p> : null}
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Resend is connected. The key will not be shown again.</p> : null}
      {query.off ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">Resend is disconnected. Closed relay keeps the scan on the office PC until Resend is connected again.</p> : null}
      {query.resend === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Resend did not accept that API key. Use a key that starts with re_.</p> : null}
      {query.resend === "server" ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">This server already has a Resend key in its environment. That key is the one TraKoRi uses.</p> : null}
      {query.resend === "missing" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Connect Resend before saving the sending domain.</p> : null}
      {query.domain_saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">The managed sending domain is saved. Add the DNS records, then check again.</p> : null}
      {query.checked ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">Resend checked the DNS records. They are not verified yet.</p> : null}
      {query.verified ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">The managed sending domain is verified.</p> : null}
      {query.domain === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Enter a domain such as relay.trakori.com, and a sender name such as scan.</p> : null}
      {query.domain === "resend" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Resend did not accept that domain. Check the key and try again.</p> : null}

      <section className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">API key</h2>
        <p className="text-sm text-muted">Create the key in the TraKoRi Resend account. After you connect, this page never shows the key again.</p>
        {state.ready ? <p className="text-sm">Resend is on. {state.source === "server" ? "The key comes from the server environment." : "The key was saved by an admin."}</p> : <p className="text-sm">Resend is off. Closed relay can still save a scan on the office PC.</p>}
        {state.source === "server" ? null : (
          <form action={connectResend} className="grid max-w-xl gap-4">
            <label className="text-sm">API key<input name="api_key" type="password" autoComplete="off" placeholder={state.ready ? "Saved. Paste a new key to replace it." : "re_..."} className="input mt-1" /></label>
            <button type="submit" className="btn btn-primary w-fit">Connect Resend</button>
          </form>
        )}
        {state.source === "admin" ? (
          <form action={disconnectResend}>
            <button type="submit" className="btn btn-secondary">Disconnect Resend</button>
          </form>
        ) : null}
      </section>

      <section className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">Managed sending domain</h2>
        <p className="text-sm text-muted">Until an office verifies its own domain, scans go out from this address. The display name is the office name. Replies go to the office contact.</p>
        <p className="text-sm">Current sender: {state.managedAddress}. Status: {state.managedStatus.replace("_", " ")}.</p>
        <form action={saveManagedDomain} className="grid max-w-xl gap-4">
          <label className="text-sm">Domain<input name="managed_domain" defaultValue={state.managedDomain} className="input mt-1" required /></label>
          <label className="text-sm">Sender name<input name="managed_from" defaultValue={state.managedFrom} className="input mt-1" required /></label>
          <button type="submit" className="btn btn-primary w-fit">Save sending domain</button>
        </form>
        {state.managedRecords.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead><tr><th className="py-2 pr-3">Type</th><th className="py-2 pr-3">Name</th><th className="py-2 pr-3">Value</th><th className="py-2">Status</th></tr></thead>
              <tbody>
                {state.managedRecords.map((record) => (
                  <tr key={`${record.type}-${record.name}-${record.value}`} className="border-t border-line">
                    <td className="py-2 pr-3">{record.type}{record.priority != null ? ` ${record.priority}` : ""}</td>
                    <td className="py-2 pr-3 font-mono">{record.name}</td>
                    <td className="break-all py-2 pr-3 font-mono">{record.value}</td>
                    <td className="py-2">{record.status || state.managedStatus}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {state.managedDomainId ? (
          <form action={checkManagedDomain}>
            <button type="submit" className="btn btn-secondary">Check DNS again</button>
          </form>
        ) : null}
      </section>

      <section className="card p-6">
        <h2 className="text-lg font-semibold">Office sending</h2>
        <p className="mt-1 text-sm text-muted">An office adds its own domain from TraKoRi on the office PC, or from the office account page. Until that domain is verified, TraKoRi keeps sending from the managed address.</p>
        <ul className="mt-4 space-y-2 text-sm">
          {(senders.data ?? []).map((row) => (
            <li key={`${row.display_name}-${row.updated_at}`}>{row.display_name || "Office"} · {row.send_mode === "native" ? `own domain ${row.domain}` : `${("managed_from" in row && row.managed_from) || state.managedFrom}@${state.managedDomain}`} · {row.domain_status.replace("_", " ")}</li>
          ))}
          {(senders.data ?? []).length === 0 ? <li className="text-muted">No office has opened scan sending yet.</li> : null}
        </ul>
      </section>
    </>
  );
}
