import type { Metadata } from "next";
import { dateTime } from "@/lib/format";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Price history" };

export default async function PriceHistoryPage() {
  const { data } = await createAdminClient().from("price_changes").select("id, admin_email, subject, field, old_value, new_value, created_at").order("created_at", { ascending: false }).limit(200);
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Price history</h1>
        <p className="mt-2 text-muted">Prices and settings you have saved. This list does not change what an office pays.</p>
      </div>
      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line text-muted">
            <tr>
              <th className="px-4 py-3 font-medium">When</th>
              <th className="px-4 py-3 font-medium">Who</th>
              <th className="px-4 py-3 font-medium">What</th>
              <th className="px-4 py-3 font-medium">From</th>
              <th className="px-4 py-3 font-medium">To</th>
            </tr>
          </thead>
          <tbody>
            {(data ?? []).map((row) => (
              <tr key={row.id} className="border-b border-line last:border-0">
                <td className="px-4 py-3">{dateTime(row.created_at)}</td>
                <td className="px-4 py-3">{row.admin_email || "Admin"}</td>
                <td className="px-4 py-3">{row.subject} · {row.field}</td>
                <td className="px-4 py-3">{row.old_value || "None"}</td>
                <td className="px-4 py-3">{row.new_value || "None"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {(data ?? []).length === 0 ? <p className="p-6 text-muted">No price changes yet.</p> : null}
      </div>
    </>
  );
}
