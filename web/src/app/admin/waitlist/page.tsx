import type { Metadata } from "next";
import { loadComingSoonEmails } from "@/lib/coming-soon";
import { deleteWaitlistEmail } from "./actions";

export const metadata: Metadata = { title: "Waitlist" };
export const dynamic = "force-dynamic";

function when(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString();
}

export default async function WaitlistPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const query = await searchParams;
  const emails = await loadComingSoonEmails();
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Waitlist</h1>
        <p className="mt-2 text-muted">Emails people leave on the Coming Soon homepage.</p>
      </div>
      {emails.schema ? null : (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          This site still cannot save Coming Soon emails. In the Supabase project this site uses, open the SQL editor and run supabase/migrations/20261231000100_coming_soon.sql. Then refresh this page.
        </p>
      )}
      {query.schema === "0" ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          The waitlist table is not ready yet. Run supabase/migrations/20261231000100_coming_soon.sql, then try again.
        </p>
      ) : null}
      {query.deleted === "1" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">That email was removed.</p> : null}
      <section className="card p-6">
        {emails.rows.length === 0 ? (
          <p className="text-sm text-muted">No one has left an email yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {emails.rows.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
                <div>
                  <p className="text-sm font-medium">{row.email}</p>
                  <p className="mt-1 text-sm text-muted">{when(row.created_at)}</p>
                </div>
                <form action={deleteWaitlistEmail.bind(null, row.id)}>
                  <button type="submit" className="btn btn-secondary">Delete</button>
                </form>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
