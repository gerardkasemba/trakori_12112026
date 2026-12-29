import type { Metadata } from "next";
import { loadAppUsage } from "@/lib/app-usage";

export const metadata: Metadata = { title: "Apps" };
export const dynamic = "force-dynamic";

export default async function AppsPage() {
  const usage = await loadAppUsage();
  const cards = [
    ["Office downloads", usage.downloads.office],
    ["Field Tool downloads", usage.downloads.field],
    ["Office running now", usage.running.office],
    ["Field Tool running now", usage.running.field],
  ] as const;
  const rows = [
    ["Office Windows", usage.downloads.officeWindows],
    ["Office Mac and Linux", usage.downloads.officeUnix],
    ["Field Tool Windows", usage.downloads.fieldWindows],
    ["Field Tool Mac and Linux", usage.downloads.fieldUnix],
  ] as const;

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Apps</h1>
        <p className="mt-2 text-muted">
          Downloads are the files taken from this website. Running now is an office PC seen in the last 45 minutes, or a Field Tool seen in the last 15 minutes.
        </p>
      </div>
      {usage.schema ? null : (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          This site still cannot count downloads or running apps. In the Supabase project this site uses, open the SQL editor and run supabase/migrations/20261229000400_app_usage.sql. Then refresh this page.
        </p>
      )}
      <dl className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        {cards.map(([label, value]) => (
          <div key={label} className="card p-5">
            <dt className="text-sm text-muted">{label}</dt>
            <dd className="mt-1 font-display text-3xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Downloads by file</h2>
        <p className="mt-2 text-sm text-muted">{usage.downloads.last7Days} downloads in the last 7 days. Opened at least once: {usage.opened.office} office PCs, {usage.opened.field} Field Tools.</p>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-muted">
              <tr>
                <th className="py-2 pr-4 font-medium">App</th>
                <th className="py-2 font-medium">Downloads</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map(([label, downloads]) => (
                <tr key={label}>
                  <td className="py-3 pr-4 font-medium">{label}</td>
                  <td className="py-3">{downloads}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
