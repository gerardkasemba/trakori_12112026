import type { Metadata } from "next";
import { loadFieldKeys } from "@/lib/field-keys";
import { revokeFieldKey } from "./actions";

export const metadata: Metadata = { title: "Field keys" };
export const dynamic = "force-dynamic";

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
        <p className="mt-2 text-muted">Keys technicians use so the Field Tool can reach the brand service. The full key is never stored.</p>
      </div>
      {keys.schema ? null : (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          This site still cannot save Field Tool keys. In the Supabase project this site uses, open the SQL editor and run supabase/migrations/20270101000100_field_keys.sql. Then refresh this page.
        </p>
      )}
      {query.schema === "0" ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          The Field key table is not ready yet. Run supabase/migrations/20270101000100_field_keys.sql, then try again.
        </p>
      ) : null}
      {query.revoked === "1" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">That Field Tool key was revoked.</p> : null}
      <section className="card p-6">
        {keys.rows.length === 0 ? (
          <p className="text-sm text-muted">No Field Tool key has been issued yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-line text-muted">
                  <th className="py-2 pr-4 font-medium">Hint</th>
                  <th className="py-2 pr-4 font-medium">Email</th>
                  <th className="py-2 pr-4 font-medium">Issued</th>
                  <th className="py-2 pr-4 font-medium">Last used</th>
                  <th className="py-2 font-medium"> </th>
                </tr>
              </thead>
              <tbody>
                {keys.rows.map((row) => (
                  <tr key={row.id} className="border-b border-line/70">
                    <td className="py-3 pr-4">…{row.key_hint}</td>
                    <td className="py-3 pr-4">{row.email || "No email"}</td>
                    <td className="py-3 pr-4">{when(row.created_at)}</td>
                    <td className="py-3 pr-4">{row.revoked_at ? "Revoked" : when(row.last_used_at) || "Not used yet"}</td>
                    <td className="py-3">
                      {row.revoked_at ? null : (
                        <form action={revokeFieldKey.bind(null, row.id)}>
                          <button className="text-sm font-medium text-olive underline" type="submit">Revoke</button>
                        </form>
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
