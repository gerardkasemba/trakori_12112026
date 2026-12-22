import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { requireDealer } from "@/lib/dealer";
import { calendarDay } from "@/lib/meters";
import { opportunityReasons, type OpportunityReason } from "@/lib/opportunities";
import { canEditClients } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";
import type { CopierPrediction } from "@/lib/types";
import { saveOpportunity } from "./actions";

export const metadata: Metadata = { title: "Opportunities" };

type Row = {
  id: string;
  client_id: string;
  brand: string;
  model: string;
  serial_number: string;
  lease_end: string;
  prediction: CopierPrediction | null;
  opportunity_contacted: boolean | null;
  opportunity_notes: string | null;
  clients: { business_name: string } | { business_name: string }[] | null;
};

export default async function OpportunitiesPage({
  searchParams,
}: {
  searchParams: Promise<{ client?: string; saved?: string }>;
}) {
  const query = await searchParams;
  const { dealer, role } = await requireDealer();
  const editor = canEditClients(role) && dealer.status === "active";
  const supabase = await createClient();
  const { data } = await supabase
    .from("copiers")
    .select("id, client_id, brand, model, serial_number, lease_end, prediction, opportunity_contacted, opportunity_notes, clients(business_name)")
    .order("brand");
  const today = calendarDay();
  const flagged = ((data ?? []) as Row[]).flatMap((copier) => {
    const reasons = opportunityReasons(
      {
        leaseEnd: copier.lease_end ?? "",
        lifeAct: Boolean(copier.prediction?.life?.act),
        lifeText: copier.prediction?.life?.text ?? "",
        sizeAct: Boolean(copier.prediction?.size?.act),
        sizeText: copier.prediction?.size?.text ?? "",
      },
      today,
    );
    return reasons.length ? [{ copier, reasons }] : [];
  });
  const groups: { id: string; name: string; items: { copier: Row; reasons: OpportunityReason[] }[] }[] = [];
  for (const item of flagged) {
    const name = (Array.isArray(item.copier.clients) ? item.copier.clients[0] : item.copier.clients)?.business_name ?? "Client";
    let group = groups.find((entry) => entry.id === item.copier.client_id);
    if (!group) {
      group = { id: item.copier.client_id, name, items: [] };
      groups.push(group);
    }
    group.items.push(item);
  }

  return (
    <div className="space-y-6">
      <div>
        <p className="eyebrow">{dealer.company_name}</p>
        <h1 className="mt-1 text-3xl font-semibold">Opportunities</h1>
        <p className="mt-2 max-w-2xl text-muted">
          Clients with a copier whose lease ends within 90 days, whose forecast says it is nearing the end of its rated life, or whose volume is far from what the model is built for.
        </p>
      </div>
      {query.saved === "1" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {query.saved === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That note was not saved. If this is the first time, run the latest migration in the Supabase SQL editor.</p> : null}
      {groups.length === 0 ? (
        <div className="card p-10 text-center text-muted">No copiers are due for a conversation right now.</div>
      ) : (
        <div className="space-y-3">
          {groups.map((group) => (
            <ClientFold
              key={group.id}
              open={query.client === group.id || groups.length === 1}
              title={group.name}
              detail={group.items.map((item) => item.reasons.map((reason) => reason.kind).join(", ")).join(" · ")}
              badge={group.items.length === 1 ? "1 copier" : `${group.items.length} copiers`}
            >
              <ul className="divide-y divide-line">
                {group.items.map(({ copier, reasons }) => {
                  const title = [copier.brand, copier.model].filter(Boolean).join(" ") || "Copier";
                  return (
                    <li key={copier.id} className="space-y-3 px-4 py-4 sm:px-5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <Link href={`/dashboard/clients/${group.id}/copiers/${copier.id}`} className="font-semibold underline-offset-4 hover:underline">
                            {title}
                          </Link>
                          <p className="text-sm text-muted">{copier.serial_number ? `Serial ${copier.serial_number}` : "No serial"}</p>
                        </div>
                        {copier.opportunity_contacted ? <span className="rounded-full bg-good/10 px-2.5 py-1 text-xs font-semibold text-good">Contacted</span> : null}
                      </div>
                      <ul className="space-y-2 text-sm">
                        {reasons.map((reason) => (
                          <li key={reason.kind} className="rounded-lg bg-soft px-3 py-2">{reason.text}</li>
                        ))}
                      </ul>
                      {editor ? (
                        <form action={saveOpportunity} className="space-y-3">
                          <input type="hidden" name="client_id" value={group.id} />
                          <input type="hidden" name="copier_id" value={copier.id} />
                          <label className="flex items-center gap-2 text-sm font-medium">
                            <input type="checkbox" name="contacted" value="1" defaultChecked={Boolean(copier.opportunity_contacted)} className="size-4" />
                            Contacted
                          </label>
                          <div>
                            <label htmlFor={`notes-${copier.id}`} className="label">Notes</label>
                            <textarea id={`notes-${copier.id}`} name="notes" rows={3} maxLength={2000} defaultValue={copier.opportunity_notes ?? ""} className="input py-2" />
                          </div>
                          <button type="submit" className="btn btn-secondary">Save</button>
                        </form>
                      ) : copier.opportunity_notes ? (
                        <p className="whitespace-pre-line text-sm">{copier.opportunity_notes}</p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            </ClientFold>
          ))}
        </div>
      )}
    </div>
  );
}
