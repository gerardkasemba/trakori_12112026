import type { Metadata } from "next";
import Link from "next/link";
import { Logo } from "@/components/logo";
import { requireAdmin } from "@/lib/dealer";
import { dateOnly } from "@/lib/format";
import { createClient } from "@/lib/supabase/server";
import type { Dealer } from "@/lib/types";
import { setDealerStatus } from "./actions";

export const metadata: Metadata = { title: "Dealers" };

const TONE: Record<string, string> = {
  pending: "bg-warn/10 text-warn",
  active: "bg-good/10 text-good",
  suspended: "bg-bad/10 text-bad",
};

export default async function AdminPage() {
  await requireAdmin();
  const supabase = await createClient();
  const { data } = await supabase.from("dealers").select("*").order("status").order("created_at", { ascending: false });
  const dealers = (data ?? []) as Dealer[];

  return (
    <div className="min-h-dvh">
      <header className="border-b border-line bg-ink">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3">
          <Logo href="/admin" light />
          <Link href="/dashboard" className="text-sm text-paper underline-offset-4 hover:underline">
            Dealer dashboard
          </Link>
        </div>
      </header>
      <main className="mx-auto max-w-7xl space-y-6 px-6 py-8">
        <h1 className="text-3xl font-semibold">Dealers</h1>
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[860px] text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th scope="col" className="px-5 py-3 font-medium">Dealer</th>
                <th scope="col" className="px-5 py-3 font-medium">Contact</th>
                <th scope="col" className="px-5 py-3 font-medium">Brands</th>
                <th scope="col" className="px-5 py-3 font-medium">Applied</th>
                <th scope="col" className="px-5 py-3 font-medium">Status</th>
                <th scope="col" className="px-5 py-3 font-medium"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {dealers.map((dealer) => (
                <tr key={dealer.id} className="border-b border-line last:border-0 align-top">
                  <td className="px-5 py-4">
                    <p className="font-semibold">{dealer.company_name}</p>
                    <p className="text-muted">{[dealer.city, dealer.region].filter(Boolean).join(", ")}</p>
                    {dealer.website ? <p className="text-muted">{dealer.website}</p> : null}
                  </td>
                  <td className="px-5 py-4">
                    <p>{dealer.contact_name}</p>
                    <p className="text-muted">{dealer.email}</p>
                    <p className="text-muted">{dealer.phone}</p>
                  </td>
                  <td className="px-5 py-4">
                    {dealer.brands.join(", ") || "Not given"}
                    {dealer.copiers_under_contract !== null ? (
                      <p className="text-muted">About {dealer.copiers_under_contract.toLocaleString("en-US")} copiers</p>
                    ) : null}
                  </td>
                  <td className="px-5 py-4">{dateOnly(dealer.created_at)}</td>
                  <td className="px-5 py-4">
                    <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${TONE[dealer.status] ?? ""}`}>{dealer.status}</span>
                  </td>
                  <td className="px-5 py-4">
                    <div className="flex flex-wrap justify-end gap-2">
                      {dealer.status !== "active" ? (
                        <form action={setDealerStatus.bind(null, dealer.id, "active")}>
                          <button type="submit" className="btn btn-primary">
                            Approve
                          </button>
                        </form>
                      ) : null}
                      {dealer.status !== "suspended" ? (
                        <form action={setDealerStatus.bind(null, dealer.id, "suspended")}>
                          <button type="submit" className="btn btn-danger">
                            Suspend
                          </button>
                        </form>
                      ) : null}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {dealers.length === 0 ? <p className="p-6 text-muted">No dealers yet.</p> : null}
        </div>
      </main>
    </div>
  );
}
