import { toCsv } from "@/lib/csv";
import { requireDealer } from "@/lib/dealer";
import { monthlyUsage, type UsageReading } from "@/lib/usage";
import { createClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

type Reading = { read_at: string; total_pages: number | null; black_pages: number | null; color_pages: number | null };
type CopierRow = {
  id: string;
  client_id: string;
  brand: string;
  model: string;
  serial_number: string;
  clients: { business_name: string } | { business_name: string }[] | null;
};

export async function GET(request: Request) {
  const url = new URL(request.url);
  const now = new Date();
  const year = Number(url.searchParams.get("year")) || now.getUTCFullYear();
  const month = Math.min(12, Math.max(1, Number(url.searchParams.get("month")) || now.getUTCMonth() + 1));
  const clientId = url.searchParams.get("client") ?? "";
  const monthId = `${year}-${String(month).padStart(2, "0")}`;
  await requireDealer();
  const since = new Date(Date.UTC(year, month - 9, 1)).toISOString();
  const supabase = await createClient();
  let copierQuery = supabase.from("copiers").select("id, client_id, brand, model, serial_number, clients(business_name)");
  if (clientId) copierQuery = copierQuery.eq("client_id", clientId);
  const [{ data }, { data: readingRows }] = await Promise.all([
    copierQuery,
    supabase.from("copier_readings").select("copier_id, read_at, total_pages, black_pages, color_pages").gte("read_at", since),
  ]);
  const byCopier = new Map<string, Reading[]>();
  for (const reading of (readingRows ?? []) as (Reading & { copier_id: string })[]) {
    const list = byCopier.get(reading.copier_id) ?? [];
    list.push(reading);
    byCopier.set(reading.copier_id, list);
  }
  const rows: (string | number | null)[][] = [["Client", "Copier", "Serial", "Month", "Black pages", "Color pages", "Total pages", "Busiest"]];
  const prepared = ((data ?? []) as CopierRow[]).map((copier) => {
    const usage = monthlyUsage((byCopier.get(copier.id) ?? []).map(toReading)).find((item) => item.month === monthId);
    const client = Array.isArray(copier.clients) ? copier.clients[0] : copier.clients;
    return { copier, client: client?.business_name ?? "Client", usage };
  });
  const busiest = new Map<string, string>();
  for (const item of prepared) {
    const current = busiest.get(item.copier.client_id);
    const pages = item.usage?.total ?? -1;
    if (!current || pages > Number(current.split(":")[0])) busiest.set(item.copier.client_id, `${pages}:${item.copier.id}`);
  }
  for (const item of prepared) {
    rows.push([
      item.client,
      [item.copier.brand, item.copier.model].filter(Boolean).join(" ") || "Copier",
      item.copier.serial_number,
      monthId,
      item.usage?.black ?? "",
      item.usage?.color ?? "",
      item.usage?.total ?? "",
      busiest.get(item.copier.client_id)?.endsWith(item.copier.id) && (item.usage?.total ?? 0) > 0 ? "yes" : "",
    ]);
  }
  return new Response(toCsv(rows), {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="trakori-usage-${monthId}.csv"`,
    },
  });
}

function toReading(reading: Reading): UsageReading {
  return { readAt: reading.read_at, total: reading.total_pages, black: reading.black_pages, color: reading.color_pages };
}
