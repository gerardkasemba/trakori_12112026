import type { Metadata } from "next";
import Link from "next/link";
import { deleteFreeLicense, issueLicense, revokeFreeLicense } from "../catalog-actions";
import { money } from "@/lib/plan-change";
import { shareCodeFor } from "@/lib/office-billing";
import { listInUse } from "@/lib/paying";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Licenses" };

const TONE: Record<string, string> = {
  active: "bg-good/10 text-good",
  revoked: "bg-bad/10 text-bad",
  locked: "bg-warn/10 text-warn",
};

type License = {
  id: string;
  office_id: string | null;
  company_name: string;
  plan_name: string;
  status: string;
  billing: string;
  valid_until: string;
  issued_cents?: number | null;
};

function priceOf(cents: number | null | undefined): string {
  if (cents == null) return "Plan price";
  if (cents === 0) return "Free";
  return money(cents);
}

export default async function LicensesPage({ searchParams }: { searchParams: Promise<{ issued?: string; bad?: string; schema?: string; sign?: string; saved?: string; free?: string }> }) {
  const query = await searchParams;
  const admin = createAdminClient();
  const full = await admin.from("licenses").select("id, office_id, company_name, plan_name, status, billing, valid_until, issued_cents").order("valid_until");
  const result = full.error && /issued_cents|column|schema cache/i.test(full.error.message)
    ? await admin.from("licenses").select("id, office_id, company_name, plan_name, status, billing, valid_until").order("valid_until")
    : full;
  const licenses = (result.data ?? []) as License[];
  const { data: named } = await admin.from("trials").select("company_name").neq("company_name", "").order("company_name");
  const companies = [...new Set((named ?? []).map((row) => String(row.company_name ?? "").trim()).filter((name) => name.length > 1))];
  const codes = new Map<string, string>();
  for (const license of licenses) {
    if (license.status === "revoked") continue;
    const code = await shareCodeFor(license.id);
    if (code) codes.set(license.id, code);
  }
  const issued = licenses.find((license) => license.id === query.issued);
  const key = issued ? codes.get(issued.id) ?? "" : "";
  const needsCode = licenses.some((license) => license.status !== "revoked" && !codes.get(license.id));
  const inUse = await listInUse();
  const usedIds = new Set(inUse.map((row) => row.id));

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Licenses</h1>
        <p className="mt-2 text-muted">Each license has a short code like LK-XXXX-XXXX. The office PC turns that code into a signed key. Free and discounted keys stay valid until the date you set. They do not renew on their own.</p>
      </div>
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved. The office PC drops that key the next time it is online.</p> : null}
      {query.bad ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Check the company, the months, and the discount.</p> : null}
      {query.free === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Revoke and delete are only for a free key that is already in use.</p> : null}
      {query.schema === "0" ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">Run supabase/migrations/20261212000900_admin_issued_licenses.sql and supabase/migrations/20261212001000_license_share_code.sql in the Supabase SQL editor, then try again.</p> : null}
      {needsCode ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">Short codes are not in the database yet. Run supabase/migrations/20261212001000_license_share_code.sql in the Supabase SQL editor, then reload.</p> : null}
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Keys in use</h2>
        <p className="mt-1 text-sm text-muted">A key that has been entered, and the company using it. A free key can be revoked or deleted. A paid key stays.</p>
        {inUse.length === 0 ? <p className="mt-3 text-sm text-muted">No key has been entered on a PC yet.</p> : (
          <ul className="mt-4 divide-y divide-line">
            {inUse.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span className="font-medium">{row.officeId ? <Link href={`/admin/offices/${row.officeId}`} className="underline-offset-4 hover:underline">{row.company}</Link> : row.company}</span>
                <span className="flex flex-wrap items-center gap-3">
                  <span className="font-mono text-lg tracking-widest">{row.key || "Code not ready"}</span>
                  {row.free ? (
                    <>
                      <form action={revokeFreeLicense.bind(null, row.id)}><button type="submit" className="btn btn-secondary">Revoke</button></form>
                      <form action={deleteFreeLicense.bind(null, row.id)}><button type="submit" className="btn btn-danger">Delete</button></form>
                    </>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {issued && key ? (
        <section className="card p-6">
          <h2 className="text-lg font-semibold">{issued.company_name}</h2>
          <p className="mt-1 text-sm text-muted">{priceOf(issued.issued_cents)} · {issued.billing} · valid until {issued.valid_until}. On the office PC, open Settings, then License, and enter this code.</p>
          <p className="mt-3 font-mono text-3xl font-semibold tracking-widest">{key}</p>
        </section>
      ) : null}
      <form action={issueLicense} className="card grid gap-4 p-6 lg:grid-cols-3">
        <h2 className="text-lg font-semibold lg:col-span-3">Create a key</h2>
        <label className="text-sm">Company
          <input name="company_name" list="trial-companies" className="input mt-1" required />
        </label>
        <datalist id="trial-companies">
          {companies.map((company) => <option key={company} value={company} />)}
        </datalist>
        <label className="text-sm">Billing
          <select name="billing" className="input mt-1" defaultValue="yearly">
            <option value="monthly">Monthly</option>
            <option value="yearly">Yearly</option>
          </select>
        </label>
        <label className="text-sm">Valid for, months
          <input name="months" type="number" min={1} max={36} defaultValue={12} className="input mt-1" required />
        </label>
        <label className="text-sm">Offer
          <select name="offer" className="input mt-1" defaultValue="free">
            <option value="free">Free</option>
            <option value="percent">Percent off the plan price</option>
            <option value="amount">A set price in dollars</option>
          </select>
        </label>
        <label className="text-sm">Percent off
          <input name="percent" type="number" min={1} max={100} className="input mt-1" />
        </label>
        <label className="text-sm">Price, USD
          <input name="amount" className="input mt-1" placeholder="19.00" />
        </label>
        <div className="lg:col-span-3">
          <button type="submit" className="btn btn-primary">Create key</button>
        </div>
      </form>
      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line text-muted">
            <tr>
              <th className="px-5 py-3 font-medium">Company</th>
              <th className="px-5 py-3 font-medium">Plan</th>
              <th className="px-5 py-3 font-medium">Price</th>
              <th className="px-5 py-3 font-medium">Billing</th>
              <th className="px-5 py-3 font-medium">Valid until</th>
              <th className="px-5 py-3 font-medium">Key</th>
              <th className="px-5 py-3 font-medium">In use</th>
              <th className="px-5 py-3 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {licenses.map((license) => (
              <tr key={license.id} className="border-b border-line last:border-0">
                <td className="px-5 py-4">
                  {license.office_id ? (
                    <Link href={`/admin/offices/${license.office_id}`} className="font-medium underline-offset-4 hover:underline">{license.company_name}</Link>
                  ) : (
                    <span className="font-medium">{license.company_name}</span>
                  )}
                </td>
                <td className="px-5 py-4">{license.plan_name}</td>
                <td className="px-5 py-4">{priceOf(license.issued_cents)}</td>
                <td className="px-5 py-4">{license.billing}</td>
                <td className="px-5 py-4">{license.valid_until}</td>
                <td className="px-5 py-4 font-mono tracking-wide">{codes.get(license.id) ?? ""}</td>
                <td className="px-5 py-4">{usedIds.has(license.id) ? "Yes" : "Not entered"}</td>
                <td className="px-5 py-4">
                  <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${TONE[license.status] ?? ""}`}>{license.status}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {licenses.length === 0 ? <p className="p-6 text-muted">No licenses yet.</p> : null}
      </div>
    </>
  );
}
