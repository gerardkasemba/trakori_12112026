import type { Metadata } from "next";
import Link from "next/link";
import { ConnectionBadge } from "@/components/status";
import { requireDealer } from "@/lib/dealer";
import { canEditClients } from "@/lib/roles";
import { ago, connectionOf, lowSupplies } from "@/lib/format";
import { createClient } from "@/lib/supabase/server";
import type { Client, Copier, Host } from "@/lib/types";

export const metadata: Metadata = { title: "Clients" };

type Row = Client & {
  hosts: Host[];
  copiers: Pick<Copier, "id" | "status" | "alert_count" | "needs_action" | "supplies">[];
};

function attentionOf(copiers: Row["copiers"]): number {
  return copiers.filter(
    (copier) =>
      copier.status.toLowerCase() === "offline" ||
      copier.alert_count > 0 ||
      copier.needs_action ||
      lowSupplies(copier.supplies).length > 0,
  ).length;
}

export default async function ClientsPage({ searchParams }: { searchParams: Promise<{ deleted?: string }> }) {
  const { dealer, role } = await requireDealer();
  const editor = canEditClients(role);
  const { deleted } = await searchParams;
  const supabase = await createClient();
  const { data } = await supabase
    .from("clients")
    .select("*, hosts(*), copiers(id, status, alert_count, needs_action, supplies)")
    .order("business_name");
  const rows = (data ?? []) as Row[];
  const now = Date.now();

  const view = rows.map((client) => {
    const host = client.hosts.find((item) => !item.revoked_at) ?? null;
    return { client, host, connection: connectionOf(host, now), attention: attentionOf(client.copiers) };
  });
  const copierTotal = rows.reduce((sum, row) => sum + row.copiers.length, 0);
  const attentionTotal = view.reduce((sum, row) => sum + row.attention, 0);
  const offlineTotal = view.filter((row) => row.connection === "offline").length;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{dealer.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Clients</h1>
        </div>
        {dealer.status === "active" && editor && rows.length > 0 ? (
          <Link href="/dashboard/clients/new" className="btn btn-primary">
            Add client
          </Link>
        ) : null}
      </div>

      {deleted ? <p className="rounded-lg border border-line bg-card px-4 py-3 text-sm">The client was deleted.</p> : null}

      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          ["Clients", rows.length],
          ["Copiers", copierTotal],
          ["Copiers needing attention", attentionTotal],
          ["Offices not checking in", offlineTotal],
        ].map(([label, value]) => (
          <div key={label} className="card p-5">
            <dt className="text-sm text-muted">{label}</dt>
            <dd className="mt-1 font-display text-3xl font-semibold">{value}</dd>
          </div>
        ))}
      </dl>

      {rows.length === 0 ? (
        <div className="card p-10 text-center">
          <h2 className="text-xl font-semibold">No clients yet</h2>
          <p className="mx-auto mt-2 max-w-md text-muted">
            Add a client to get their access code. They enter it in TraKoRi under Settings › Dealer connection, and
            their copiers appear here.
          </p>
          {dealer.status === "active" && editor ? (
            <Link href="/dashboard/clients/new" className="btn btn-primary mt-6">
              Add your first client
            </Link>
          ) : null}
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="w-full min-w-[720px] text-left text-sm">
            <thead className="border-b border-line text-muted">
              <tr>
                <th scope="col" className="px-5 py-3 font-medium">Client</th>
                <th scope="col" className="px-5 py-3 font-medium">Connection</th>
                <th scope="col" className="px-5 py-3 font-medium">Copiers</th>
                <th scope="col" className="px-5 py-3 font-medium">Needs attention</th>
                <th scope="col" className="px-5 py-3 font-medium">Last check-in</th>
              </tr>
            </thead>
            <tbody>
              {view.map(({ client, host, connection, attention }) => (
                <tr key={client.id} className="border-b border-line last:border-0 hover:bg-soft/50">
                  <td className="px-5 py-4">
                    <Link href={`/dashboard/clients/${client.id}`} className="font-semibold underline-offset-4 hover:underline">
                      {client.business_name}
                    </Link>
                    <div className="text-muted">{[client.city, client.region].filter(Boolean).join(", ")}</div>
                  </td>
                  <td className="px-5 py-4">
                    <ConnectionBadge state={connection} />
                    {client.status === "paused" ? <span className="ml-2 text-xs text-muted">Paused</span> : null}
                  </td>
                  <td className="px-5 py-4">
                    {client.copiers.length} of {client.copier_limit}
                    {host?.over_limit ? <span className="ml-2 text-xs font-semibold text-bad">Over limit</span> : null}
                  </td>
                  <td className="px-5 py-4">
                    {attention ? <span className="font-semibold text-bad">{attention}</span> : <span className="text-muted">None</span>}
                  </td>
                  <td className="px-5 py-4 text-muted">{host ? ago(host.last_seen_at, now) : "Not connected"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
