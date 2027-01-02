import type { Metadata } from "next";
import { loadFieldKeys } from "@/lib/field-keys";
import { revokeFieldKey } from "./actions";
import { GenerateKeyForm } from "./generate-form";

export const metadata: Metadata = { title: "Field keys" };
export const dynamic = "force-dynamic";

const REASONS = [
  "No longer works with this dealer",
  "Laptop lost or stolen",
  "Key was shared",
  "Replaced with a new key",
];

function when(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString();
}

export default async function FieldKeysPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const query = await searchParams;
  const keys = await loadFieldKeys();
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Field keys</h1>
        <p className="mt-2 text-muted">Every technician who signs in to the Field Tool with their email appears here with their license. Revoke a license to stop it.</p>
      </div>
      {!keys.schema || query.schema === "0" ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          Field licenses are not ready on this site yet. In the Supabase project this site uses, open the SQL editor and run supabase/migrations/20270102000100_field_licenses.sql. Then refresh this page.
        </p>
      ) : null}
      {query.revoked === "1" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">That license was revoked. The technician sees your reason in the Field Tool.</p> : null}
      {query.revoked === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That license could not be revoked. Try again.</p> : null}
      {query.reason === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Enter a reason. The technician sees it in the Field Tool.</p> : null}
      <GenerateKeyForm />
      <datalist id="revoke-reasons">
        {REASONS.map((reason) => <option key={reason} value={reason} />)}
      </datalist>
      <section className="card p-6">
        <h2 className="mb-4 text-lg font-semibold">Technicians</h2>
        {keys.rows.length === 0 ? (
          <p className="text-sm text-muted">No technician has signed in yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-line text-muted">
                  <th className="py-2 pr-4 font-medium">Email</th>
                  <th className="py-2 pr-4 font-medium">Key</th>
                  <th className="py-2 pr-4 font-medium">Added</th>
                  <th className="py-2 pr-4 font-medium">Last used</th>
                  <th className="py-2 font-medium">License</th>
                </tr>
              </thead>
              <tbody>
                {keys.rows.map((row) => (
                  <tr key={row.id} className="border-b border-line/70 align-top">
                    <td className="py-3 pr-4">
                      {row.email || "No email"}
                      {row.source === "self" ? <span className="block text-xs text-muted">Requested in an earlier Field Tool</span> : null}
                    </td>
                    <td className="py-3 pr-4">{row.source === "email" ? "Email sign-in" : <span className="font-mono">…{row.key_hint}</span>}</td>
                    <td className="py-3 pr-4">{when(row.created_at)}</td>
                    <td className="py-3 pr-4">{when(row.last_used_at) || "Not used yet"}</td>
                    <td className="py-3">
                      {row.revoked_at ? (
                        <>
                          <span className="font-medium text-bad">Revoked</span>
                          <span className="block text-xs text-muted">{when(row.revoked_at)}{row.revoked_by ? ` by ${row.revoked_by}` : ""}</span>
                          {row.revoked_reason ? <span className="block text-xs text-muted">{row.revoked_reason}</span> : null}
                        </>
                      ) : (
                        <details>
                          <summary className="cursor-pointer font-medium"><span className="text-good">Active</span> · Revoke</summary>
                          <form action={revokeFieldKey.bind(null, row.id)} className="mt-3 space-y-2">
                            <label className="block text-xs text-muted">
                              Reason the technician will see
                              <input name="reason" list="revoke-reasons" maxLength={200} required autoComplete="off" className="input mt-1" />
                            </label>
                            <button className="btn btn-danger" type="submit">Revoke license</button>
                          </form>
                        </details>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
