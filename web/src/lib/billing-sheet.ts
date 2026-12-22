import "server-only";

import { chargeFor, pageTotals, parseBill, parseTerms, type BillingTerms, type Charge, type StoredBill } from "@/lib/billing-terms";
import { requireDealer } from "@/lib/dealer";
import { billingDate, calendarDay, pagesUsed, shiftMonth } from "@/lib/meters";
import { ensureDealerPeriod } from "@/lib/ops";
import { canBill } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";

export type BillAccount = {
  id: string;
  name: string;
  contract: string;
  billingDay: number;
  contactName: string;
  email: string;
  terms: BillingTerms;
  charge: Charge;
  bill: StoredBill | null;
};

export type BillLine = {
  copierId: string;
  clientId: string;
  client: string;
  contract: string;
  copier: string;
  serial: string;
  periodStart: string;
  periodEnd: string;
  blackStart: number | null;
  blackEnd: number | null;
  blackUsed: number | null;
  colorStart: number | null;
  colorEnd: number | null;
  colorUsed: number | null;
  totalStart: number | null;
  totalEnd: number | null;
  totalUsed: number | null;
  estimated: boolean;
  waiting: boolean;
  note: string;
};

type Snap = {
  copier_id: string;
  period_date: string;
  black_pages: number | null;
  color_pages: number | null;
  total_pages: number | null;
  estimated: boolean;
};

export async function billingSheet(year: number, month: number) {
  const session = await requireDealer();
  if (!canBill(session.role)) return { forbidden: true as const, lines: [] as BillLine[], accounts: [] as BillAccount[], error: null };
  const ready = await ensureDealerPeriod(session.dealer.id, year, month).then(
    () => null,
    (err: { code?: string; message?: string }) => err,
  );
  const supabase = await createClient();
  const full = "id, business_name, contract_number, billing_day, contact_name, email, billing_terms, copiers(id, brand, model, serial_number)";
  const basic = "id, business_name, contract_number, billing_day, contact_name, email, copiers(id, brand, model, serial_number)";
  let schemaError: { code?: string; message?: string } | null = null;
  const queried = await supabase.from("clients").select(full).order("business_name");
  const fallback = queried.error && missingSchema(queried.error) ? await supabase.from("clients").select(basic).order("business_name") : null;
  if (fallback) schemaError = queried.error;
  const clientResult = fallback ?? queried;
  if (clientResult.error || ready) return { forbidden: false as const, lines: [] as BillLine[], accounts: [] as BillAccount[], error: clientResult.error ?? ready };
  let billRows: unknown[] = [];
  if (!schemaError) {
    const bills = await supabase
      .from("client_bills")
      .select("id, client_id, amount_cents, summary, status, sent_at, sent_to, sent_via, paid_on, paid_method, paid_reference, recorded_email, receipt_at")
      .eq("period_year", year)
      .eq("period_month", month);
    if (bills.error && missingSchema(bills.error)) schemaError = bills.error;
    else if (bills.error) return { forbidden: false as const, lines: [] as BillLine[], accounts: [] as BillAccount[], error: bills.error };
    else billRows = bills.data ?? [];
  }
  const clients = (clientResult.data ?? []) as SheetClient[];
  const { data: snaps } = await supabase.from("meter_snapshots").select("copier_id, period_date, black_pages, color_pages, total_pages, estimated");
  const snapshots = (snaps ?? []) as Snap[];
  const previous = shiftMonth(year, month, -1);
  const today = calendarDay();
  const lines: BillLine[] = [];

  for (const client of clients) {
    const day = client.billing_day ?? 1;
    const periodEnd = billingDate(year, month, day);
    const periodStart = billingDate(previous.year, previous.month, day);
    const copiers = (client.copiers ?? []) as { id: string; brand: string; model: string; serial_number: string }[];
    for (const copier of copiers) {
      const end = snapshots.find((snap) => snap.copier_id === copier.id && String(snap.period_date).slice(0, 10) === periodEnd);
      const start = snapshots.find((snap) => snap.copier_id === copier.id && String(snap.period_date).slice(0, 10) === periodStart);
      const waiting = periodEnd > today;
      const splitMissing = Boolean(end && end.black_pages == null && end.color_pages == null && end.total_pages != null);
      lines.push({
        copierId: copier.id,
        clientId: client.id,
        client: client.business_name,
        contract: client.contract_number ?? "",
        copier: [copier.brand, copier.model].filter(Boolean).join(" ") || "Copier",
        serial: copier.serial_number,
        periodStart,
        periodEnd,
        blackStart: start?.black_pages ?? null,
        blackEnd: end?.black_pages ?? null,
        blackUsed: pagesUsed(start?.black_pages ?? null, end?.black_pages ?? null),
        colorStart: start?.color_pages ?? null,
        colorEnd: end?.color_pages ?? null,
        colorUsed: pagesUsed(start?.color_pages ?? null, end?.color_pages ?? null),
        totalStart: start?.total_pages ?? null,
        totalEnd: end?.total_pages ?? null,
        totalUsed: pagesUsed(start?.total_pages ?? null, end?.total_pages ?? null),
        estimated: Boolean(end?.estimated),
        waiting,
        note: waiting
          ? "Billing day has not arrived"
          : !end
            ? "No reading"
            : splitMissing
              ? "Total only. This copier has not reported separate black and color counts."
              : end.estimated
                ? "Estimated from the closest reading"
                : "",
      });
    }
  }
  const bills = new Map(billRows.map((row) => [String((row as { client_id?: string }).client_id ?? ""), parseBill(row)]));
  const accounts: BillAccount[] = clients.map((client) => {
    const terms = parseTerms(client.billing_terms);
    const own = lines.filter((line) => line.clientId === client.id);
    return {
      id: client.id,
      name: client.business_name,
      contract: client.contract_number ?? "",
      billingDay: client.billing_day ?? 1,
      contactName: client.contact_name ?? "",
      email: client.email ?? "",
      terms,
      charge: chargeFor(terms, pageTotals(own), { year, month }),
      bill: bills.get(client.id) ?? null,
    };
  });
  return { forbidden: false as const, lines, accounts, error: schemaError };
}

type SheetClient = {
  id: string;
  business_name: string;
  contract_number: string | null;
  billing_day: number | null;
  contact_name: string | null;
  email: string | null;
  billing_terms?: unknown;
  copiers: { id: string; brand: string; model: string; serial_number: string }[] | null;
};

function missingSchema(error: { code?: string; message?: string }): boolean {
  return (
    error.code === "42P01" ||
    error.code === "PGRST204" ||
    error.code === "PGRST205" ||
    /does not exist|schema cache|column/i.test(error.message ?? "")
  );
}
