import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { CopierFilterForm } from "@/components/copier-filter-form";
import { CopierStatus } from "@/components/status";
import { copierMatches, searchTerm } from "@/lib/copier-filters";
import { requireDealer } from "@/lib/dealer";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Search" };

type ClientHit = { id: string; business_name: string };
type CopierHit = {
  id: string;
  client_id: string;
  brand: string;
  model: string;
  serial_number: string;
  ip_address: string;
  status: string;
  supplies: Record<string, number | null> | null;
  last_seen_at: string | null;
  clients: { business_name: string } | { business_name: string }[] | null;
};

export default async function SearchPage({
  searchParams,
}: {
  searchParams: Promise<{ q?: string; brand?: string; status?: string; toner?: string; offline?: string; client?: string }>;
}) {
  const query = await searchParams;
  const term = searchTerm(query.q ?? "");
  const { dealer } = await requireDealer();
  const supabase = await createClient();
  let clients: ClientHit[] = [];
  let copiers: CopierHit[] = [];
  if (term) {
    const pattern = `"%${term}%"`;
    const [clientResult, copierResult] = await Promise.all([
      supabase.from("clients").select("id, business_name").ilike("business_name", pattern).order("business_name").limit(50),
      supabase
        .from("copiers")
        .select("id, client_id, brand, model, serial_number, ip_address, status, supplies, last_seen_at, clients(business_name)")
        .or(`serial_number.ilike.${pattern},model.ilike.${pattern},brand.ilike.${pattern},ip_address.ilike.${pattern}`)
        .limit(80),
    ]);
    clients = (clientResult.data ?? []) as ClientHit[];
    copiers = (copierResult.data ?? []) as CopierHit[];
  }
  const filtered = copiers.filter((copier) => copierMatches(copier, { brand: query.brand ?? "", status: query.status ?? "", toner: query.toner === "1", offline: query.offline === "1" }));
  const brands = [...new Set(copiers.map((copier) => copier.brand).filter(Boolean))].sort();
  const statuses = [...new Set(copiers.map((copier) => copier.status).filter(Boolean))].sort();
  const groups = new Map<string, { id: string; name: string; nameHit: boolean; copiers: CopierHit[] }>();
  for (const client of clients) groups.set(client.id, { id: client.id, name: client.business_name, nameHit: true, copiers: [] });
  for (const copier of filtered) {
    const name = (Array.isArray(copier.clients) ? copier.clients[0] : copier.clients)?.business_name ?? "Client";
    const group = groups.get(copier.client_id) ?? { id: copier.client_id, name, nameHit: false, copiers: [] };
    group.copiers.push(copier);
    groups.set(copier.client_id, group);
  }
  const results = [...groups.values()];

  return (
    <div className="space-y-6">
      <div>
        <p className="eyebrow">{dealer.company_name}</p>
        <h1 className="mt-1 text-3xl font-semibold">Search</h1>
      </div>
      <form action="/dashboard/search" className="flex flex-col gap-3 sm:flex-row">
        <div className="min-w-0 flex-1">
          <label htmlFor="q" className="label">Client, serial, model, or IP</label>
          <input id="q" name="q" defaultValue={query.q ?? ""} className="input" autoComplete="off" />
        </div>
        <button type="submit" className="btn btn-primary sm:self-end">Search</button>
      </form>
      {term && copiers.length > 0 ? (
        <CopierFilterForm action="/dashboard/search" brands={brands} statuses={statuses} query={query} hidden={{ q: term }} />
      ) : null}
      {!term ? <p className="text-muted">Search finds a client by name, or a copier by serial, model, brand, or IP address.</p> : null}
      {term && results.length === 0 ? <div className="card p-10 text-center text-muted">Nothing matched “{term}”.</div> : null}
      <div className="space-y-3">
        {results.map((group) => (
          <ClientFold
            key={group.id}
            open={query.client === group.id || results.length === 1}
            title={group.name}
            detail={group.nameHit ? "Client name matches" : ""}
            badge={group.copiers.length ? `${group.copiers.length} copier${group.copiers.length === 1 ? "" : "s"}` : "Client"}
          >
            <div className="flex justify-end px-4 py-3 sm:px-5">
              <Link href={`/dashboard/clients/${group.id}`} className="text-sm font-medium text-olive underline-offset-4 hover:underline">Open client</Link>
            </div>
            {group.copiers.length === 0 ? <p className="px-4 pb-4 text-sm text-muted sm:px-5">No copier on this client matched the filters.</p> : null}
            <ul className="divide-y divide-line">
              {group.copiers.map((copier) => (
                <li key={copier.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
                  <div>
                    <Link href={`/dashboard/clients/${group.id}/copiers/${copier.id}`} className="font-medium underline-offset-4 hover:underline">
                      {[copier.brand, copier.model].filter(Boolean).join(" ") || "Copier"}
                    </Link>
                    <p className="text-sm text-muted">
                      {[copier.serial_number && `Serial ${copier.serial_number}`, copier.ip_address].filter(Boolean).join(" · ") || "No serial or address"}
                    </p>
                  </div>
                  <CopierStatus status={copier.status} />
                </li>
              ))}
            </ul>
          </ClientFold>
        ))}
      </div>
    </div>
  );
}
