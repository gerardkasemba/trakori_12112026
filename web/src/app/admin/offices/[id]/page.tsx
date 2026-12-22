import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { reissueLicense, revokeLicense, saveCustomPrice } from "../../catalog-actions";
import { money } from "@/lib/plan-change";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Office" };

export default async function OfficeAdminPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<{ saved?: string; bad?: string }> }) {
  const { id } = await params;
  const query = await searchParams;
  const admin = createAdminClient();
  const { data: office } = await admin.from("office_accounts").select("*").eq("id", id).maybeSingle();
  if (!office) notFound();
  const [{ data: subscriptions }, { data: licenses }] = await Promise.all([
    admin.from("subscriptions").select("id, status, interval, cents, period_end, pending_switch_on").eq("office_id", id).order("created_at", { ascending: false }),
    admin.from("licenses").select("id, plan_name, status, valid_until, copier_limit, billing").eq("office_id", id).order("created_at", { ascending: false }),
  ]);
  const licenseIds = (licenses ?? []).map((license) => license.id);
  const { data: activations } = licenseIds.length
    ? await admin.from("license_activations").select("license_id, computer_name, pc_hash, moved_away_at").in("license_id", licenseIds)
    : { data: [] };
  return (
    <>
      <p className="text-sm"><Link href="/admin/offices" className="underline-offset-4 hover:underline">Offices</Link></p>
      <h1 className="text-3xl font-semibold">{office.company_name}</h1>
      <p className="text-muted">{office.contact_name} · {office.email}</p>
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {query.bad ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That change was not saved.</p> : null}
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Custom price</h2>
        <p className="mt-1 text-sm text-muted">Used the next time this office checks out. Leave a box empty to use the plan price.</p>
        <form action={saveCustomPrice.bind(null, office.id)} className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-sm">Monthly, USD<input name="custom_monthly" defaultValue={office.custom_monthly_cents == null ? "" : (office.custom_monthly_cents / 100).toFixed(2)} className="input mt-1" /></label>
            <label className="text-sm">Yearly, USD<input name="custom_yearly" defaultValue={office.custom_yearly_cents == null ? "" : (office.custom_yearly_cents / 100).toFixed(2)} className="input mt-1" /></label>
            <label className="text-sm">Copier cap, blank for none<input name="custom_copier_limit" defaultValue={office.custom_copier_limit ?? ""} className="input mt-1" /></label>
          </div>
          <button type="submit" className="btn btn-primary">Save custom price</button>
        </form>
      </section>
      <div className="grid items-start gap-6 lg:grid-cols-2">
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Subscription</h2>
        <ul className="mt-3 space-y-2 text-sm">
          {(subscriptions ?? []).map((row) => (
            <li key={row.id}>{row.status} · {row.interval} · {money(row.cents)}{row.period_end ? ` · renews ${String(row.period_end).slice(0, 10)}` : ""}{row.pending_switch_on ? ` · price changes ${row.pending_switch_on}` : ""}</li>
          ))}
          {(subscriptions ?? []).length === 0 ? <li className="text-muted">No subscription.</li> : null}
        </ul>
      </section>
      <section className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">License</h2>
        {(licenses ?? []).map((license) => (
          <div key={license.id} className="text-sm">
            <p>{license.plan_name} · {license.status} · {license.billing} · {license.copier_limit ?? "no cap"} · valid until {license.valid_until}</p>
            <ul className="mt-2 text-muted">
              {(activations ?? []).filter((row) => row.license_id === license.id).map((row) => (
                <li key={row.pc_hash}>{row.computer_name || "PC"} · {row.moved_away_at ? "moved away" : "on this PC"}</li>
              ))}
            </ul>
            <div className="mt-2 flex gap-2">
              <form action={revokeLicense.bind(null, license.id, office.id)}><button type="submit" className="btn btn-danger">Revoke license</button></form>
              <form action={reissueLicense.bind(null, license.id, office.id)}><button type="submit" className="btn btn-secondary">Reissue key</button></form>
            </div>
          </div>
        ))}
        {(licenses ?? []).length === 0 ? <p className="text-sm text-muted">No license yet. A license appears here after this office pays.</p> : null}
        <p className="border-t border-line pt-4 text-sm text-muted">To add days to a PC that is still on a trial, use <Link href="/admin/trials" className="underline-offset-4 hover:underline">Trials</Link>.</p>
      </section>
      </div>
    </>
  );
}
