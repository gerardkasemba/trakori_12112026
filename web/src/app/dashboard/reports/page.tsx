import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { requireDealer } from "@/lib/dealer";
import { pages } from "@/lib/format";
import { shiftMonth } from "@/lib/meters";
import { monthKey, monthlyUsage, type UsageReading } from "@/lib/usage";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = { title: "Reports" };

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

type Reading = { read_at: string; total_pages: number | null; black_pages: number | null; color_pages: number | null };
type CopierRow = {
  id: string;
  client_id: string;
  brand: string;
  model: string;
  serial_number: string;
  clients: { business_name: string } | { business_name: string }[] | null;
};

export default async function ReportsPage({
  searchParams,
}: {
  searchParams: Promise<{ year?: string; month?: string; client?: string }>;
}) {
  const query = await searchParams;
  const now = new Date();
  const year = Number(query.year) || now.getUTCFullYear();
  const month = Math.min(12, Math.max(1, Number(query.month) || now.getUTCMonth() + 1));
  const monthId = `${year}-${String(month).padStart(2, "0")}`;
  const { dealer } = await requireDealer();
  const since = new Date(Date.UTC(year, month - 9, 1)).toISOString();
  const supabase = await createClient();
  const [{ data }, { data: readingRows }, ticketCount, shipCount, alertCount] = await Promise.all([
    supabase.from("copiers").select("id, client_id, brand, model, serial_number, clients(business_name)"),
    supabase.from("copier_readings").select("copier_id, read_at, total_pages, black_pages, color_pages").gte("read_at", since),
    countSince(supabase, "service_tickets", dealer.id, monthStart(year, month), monthEnd(year, month), "created_at"),
    countSince(supabase, "supply_shipments", dealer.id, monthStart(year, month), monthEnd(year, month), "shipped_at"),
    countSince(supabase, "alerts", dealer.id, monthStart(year, month), monthEnd(year, month), "opened_at"),
  ]);
  const byCopier = new Map<string, Reading[]>();
  for (const reading of (readingRows ?? []) as (Reading & { copier_id: string })[]) {
    const list = byCopier.get(reading.copier_id) ?? [];
    list.push(reading);
    byCopier.set(reading.copier_id, list);
  }
  const prev = shiftMonth(year, month, -1);
  const next = shiftMonth(year, month, 1);
  const groups = new Map<string, { id: string; name: string; copiers: { id: string; name: string; serial: string; usage: ReturnType<typeof monthlyUsage>; readings: number }[] }>();
  for (const copier of (data ?? []) as CopierRow[]) {
    const client = Array.isArray(copier.clients) ? copier.clients[0] : copier.clients;
    const readings = (byCopier.get(copier.id) ?? []).map(toReading);
    const usage = monthlyUsage(readings);
    let group = groups.get(copier.client_id);
    if (!group) {
      group = { id: copier.client_id, name: client?.business_name ?? "Client", copiers: [] };
      groups.set(copier.client_id, group);
    }
    group.copiers.push({
      id: copier.id,
      name: [copier.brand, copier.model].filter(Boolean).join(" ") || "Copier",
      serial: copier.serial_number,
      usage,
      readings: readings.filter((reading) => monthKey(reading.readAt) === monthId).length,
    });
  }
  const clients = [...groups.values()].map((group) => {
    const ranked = [...group.copiers].sort((a, b) => (usageOf(b, monthId) ?? -1) - (usageOf(a, monthId) ?? -1));
    return { ...group, copiers: ranked, pages: ranked.reduce((sum, copier) => sum + (usageOf(copier, monthId) ?? 0), 0) };
  }).sort((a, b) => b.pages - a.pages);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{dealer.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Reports</h1>
          <p className="mt-2 max-w-2xl text-muted">
            Pages come from the readings the office PCs already send. Each client is on its own, with color and black shown apart from the total.
          </p>
        </div>
        <a href={`/dashboard/reports/export?year=${year}&month=${month}`} className="btn btn-secondary">Download CSV</a>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Link href={`/dashboard/reports?year=${prev.year}&month=${prev.month}`} className="btn btn-secondary">Previous</Link>
        <p className="font-semibold">{MONTHS[month - 1]} {year}</p>
        <Link href={`/dashboard/reports?year=${next.year}&month=${next.month}`} className="btn btn-secondary">Next</Link>
      </div>
      <section className="card p-5">
        <h2 className="text-lg font-semibold">What {dealer.company_name} covered</h2>
        <p className="mt-2 text-sm text-muted">
          {clients.reduce((sum, group) => sum + group.copiers.reduce((inner, copier) => inner + copier.readings, 0), 0)} meter readings this month.
          {alertCount != null ? ` ${alertCount} alerts opened.` : ""}
          {ticketCount != null ? ` ${ticketCount} repair tickets opened.` : ""}
          {shipCount != null ? ` ${shipCount} toner shipments recorded.` : ""}
          {" "}The office did not have to call in the page counts.
        </p>
      </section>
      {clients.length === 0 ? <div className="card p-10 text-center text-muted">No copiers have reported yet.</div> : null}
      <div className="space-y-3">
        {clients.map((group) => (
          <ClientFold
            key={group.id}
            open={query.client === group.id || clients.length === 1}
            title={group.name}
            detail={`${pages(group.pages) || "0"} pages this month`}
            badge={group.copiers.length === 1 ? "1 copier" : `${group.copiers.length} copiers`}
          >
            <div className="flex justify-end px-4 py-3 sm:px-5">
              <a href={`/dashboard/reports/export?year=${year}&month=${month}&client=${group.id}`} className="text-sm font-medium text-olive underline-offset-4 hover:underline">
                Download this client
              </a>
            </div>
            <ul className="space-y-6 px-4 pb-5 sm:px-5">
              {group.copiers.map((copier, index) => {
                const current = copier.usage.find((item) => item.month === monthId);
                const recent = copier.usage.filter((item) => item.total != null).slice(-6);
                const max = Math.max(1, ...recent.map((item) => item.total ?? 0));
                return (
                  <li key={copier.id}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <Link href={`/dashboard/clients/${group.id}/copiers/${copier.id}`} className="font-semibold underline-offset-4 hover:underline">
                        {copier.name}
                      </Link>
                      <p className="text-sm text-muted">{copier.serial ? `Serial ${copier.serial}` : "No serial"}{index === 0 && (current?.total ?? 0) > 0 ? " · Busiest" : ""}</p>
                    </div>
                    <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
                      <Count label="Black" value={current?.black ?? null} />
                      <Count label="Color" value={current?.color ?? null} />
                      <Count label="Total" value={current?.total ?? null} />
                    </dl>
                    {recent.length ? (
                      <ul className="mt-4 space-y-2">
                        {recent.map((item) => (
                          <li key={item.month}>
                            <div className="flex justify-between text-xs text-muted">
                              <span>{item.month}</span>
                              <span className="tabular-nums">{pages(item.total)}</span>
                            </div>
                            <div className="mt-1 h-2 rounded-full bg-soft">
                              <div className="h-full rounded-full bg-olive" style={{ width: `${Math.round(((item.total ?? 0) / max) * 100)}%` }} />
                            </div>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-3 text-sm text-muted">One more month of readings is needed before this copier’s use can be compared.</p>
                    )}
                  </li>
                );
              })}
            </ul>
          </ClientFold>
        ))}
      </div>
    </div>
  );
}

function Count({ label, value }: { label: string; value: number | null }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="font-semibold tabular-nums">{value == null ? "None" : pages(value)}</dd>
    </div>
  );
}

function toReading(reading: Reading): UsageReading {
  return { readAt: reading.read_at, total: reading.total_pages, black: reading.black_pages, color: reading.color_pages };
}

function usageOf(copier: { usage: { month: string; total: number | null }[] }, month: string): number | null {
  return copier.usage.find((item) => item.month === month)?.total ?? null;
}

function monthStart(year: number, month: number): string {
  return new Date(Date.UTC(year, month - 1, 1)).toISOString();
}

function monthEnd(year: number, month: number): string {
  return new Date(Date.UTC(year, month, 1)).toISOString();
}

async function countSince(
  supabase: Awaited<ReturnType<typeof createClient>>,
  table: "service_tickets" | "supply_shipments" | "alerts",
  dealerId: string,
  start: string,
  end: string,
  column: "created_at" | "shipped_at" | "opened_at",
): Promise<number | null> {
  const { count, error } = await supabase.from(table).select("id", { count: "exact", head: true }).eq("dealer_id", dealerId).gte(column, start).lt(column, end);
  if (error) return null;
  return count ?? 0;
}
