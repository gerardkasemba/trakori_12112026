import type { Metadata } from "next";
import { loadFieldFeedback } from "@/lib/field-feedback";
import { deleteFieldFeedback } from "./actions";

export const metadata: Metadata = { title: "Feedback" };
export const dynamic = "force-dynamic";

function when(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString();
}

export default async function FeedbackPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const query = await searchParams;
  const feedback = await loadFieldFeedback();
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Feedback</h1>
        <p className="mt-2 text-muted">Notes technicians leave on the Field Tool dashboard.</p>
      </div>
      {feedback.schema ? null : (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          This site still cannot save Field Tool feedback. In the Supabase project this site uses, open the SQL editor and run supabase/migrations/20261229000500_field_feedback.sql. Then refresh this page.
        </p>
      )}
      {query.schema === "0" ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          The feedback table is not ready yet. Run supabase/migrations/20261229000500_field_feedback.sql, then try again.
        </p>
      ) : null}
      {query.deleted === "1" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">That feedback was removed.</p> : null}
      <section className="card p-6">
        {feedback.rows.length === 0 ? (
          <p className="text-sm text-muted">No technician has left feedback yet.</p>
        ) : (
          <ul className="divide-y divide-line">
            {feedback.rows.map((row) => (
              <li key={row.id} className="py-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium">{row.name || "A technician"}</p>
                    <p className="mt-1 text-sm text-muted">
                      {[row.email, row.platform, row.version, when(row.created_at)].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  <form action={deleteFieldFeedback.bind(null, row.id)}>
                    <button type="submit" className="btn btn-secondary">Delete</button>
                  </form>
                </div>
                <p className="mt-3 whitespace-pre-wrap text-sm leading-relaxed">{row.message}</p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
