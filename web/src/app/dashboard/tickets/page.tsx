import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { requireDealer } from "@/lib/dealer";
import { dateTime, pages } from "@/lib/format";
import { createClient } from "@/lib/supabase/server";
import { updateTicket } from "./actions";

export const metadata: Metadata = { title: "Tickets" };

type Ticket = {
  id: string;
  client_id: string;
  copier_id: string | null;
  problem: string;
  status: "open" | "scheduled" | "done";
  assigned_to: string | null;
  notes: string;
  scheduled_on: string | null;
  total_pages: number | null;
  black_pages: number | null;
  color_pages: number | null;
  alerts_at_open: string[] | null;
  opened_by: string;
  created_at: string;
  closed_at: string | null;
  clients: { business_name: string } | { business_name: string }[] | null;
  copiers: { brand: string; model: string; serial_number: string } | { brand: string; model: string; serial_number: string }[] | null;
};

const STATUS_LABEL = { open: "Open", scheduled: "Scheduled", done: "Done" } as const;

function one<T>(value: T | T[] | null): T | null {
  if (Array.isArray(value)) return value[0] ?? null;
  return value;
}

export default async function TicketsPage({
  searchParams,
}: {
  searchParams: Promise<{ client?: string; done?: string; saved?: string }>;
}) {
  const query = await searchParams;
  const { dealer } = await requireDealer();
  const supabase = await createClient();
  const [{ data, error }, { data: members }] = await Promise.all([
    supabase
      .from("service_tickets")
      .select("id, client_id, copier_id, problem, status, assigned_to, notes, scheduled_on, total_pages, black_pages, color_pages, alerts_at_open, opened_by, created_at, closed_at, clients(business_name), copiers(brand, model, serial_number)")
      .eq("dealer_id", dealer.id)
      .order("created_at", { ascending: false }),
    supabase.from("dealer_members").select("user_id, role, email").eq("dealer_id", dealer.id),
  ]);
  if (databaseNotReady(error)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Tickets</h1>
        <DatabaseSetup />
      </div>
    );
  }
  const showDone = query.done === "1";
  const tickets = ((data ?? []) as Ticket[]).filter((ticket) => showDone || ticket.status !== "done");
  const groups: { id: string; name: string; tickets: Ticket[] }[] = [];
  for (const ticket of tickets) {
    let group = groups.find((item) => item.id === ticket.client_id);
    if (!group) {
      group = { id: ticket.client_id, name: one(ticket.clients)?.business_name ?? "Client", tickets: [] };
      groups.push(group);
    }
    group.tickets.push(ticket);
  }
  const people = members ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{dealer.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Tickets</h1>
          <p className="mt-2 max-w-2xl text-muted">
            Repairs are listed by client. Open one from an alert or a copier. The page count and alerts at that moment stay on the ticket.
          </p>
        </div>
        <Link href={showDone ? "/dashboard/tickets" : "/dashboard/tickets?done=1"} className="text-sm underline-offset-4 hover:underline">
          {showDone ? "Hide done" : "Show done"}
        </Link>
      </div>
      {query.saved === "1" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Ticket saved.</p> : null}
      {query.saved === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That ticket was not saved. Try again.</p> : null}
      {groups.length === 0 ? (
        <div className="card p-10 text-center text-muted">No {showDone ? "" : "open "}tickets. Open one from an alert or a copier.</div>
      ) : (
        <div className="space-y-3">
          {groups.map((group) => (
            <ClientFold
              key={group.id}
              open={query.client === group.id || groups.length === 1}
              title={group.name}
              detail={group.tickets.map((ticket) => STATUS_LABEL[ticket.status]).filter((label, index, all) => all.indexOf(label) === index).join(" · ")}
              badge={group.tickets.length === 1 ? "1 ticket" : `${group.tickets.length} tickets`}
            >
              <ul className="divide-y divide-line">
                {group.tickets.map((ticket) => {
                  const copier = one(ticket.copiers);
                  const copierName = copier ? [copier.brand, copier.model].filter(Boolean).join(" ") || "Copier" : "Copier removed";
                  const tone = ticket.status === "done" ? "bg-good/10 text-good" : ticket.status === "scheduled" ? "bg-soft" : "bg-warn/10 text-warn";
                  return (
                    <li key={ticket.id} className="space-y-4 px-4 py-4 sm:px-5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <p className="text-sm text-muted">
                            {ticket.copier_id ? (
                              <Link href={`/dashboard/clients/${group.id}/copiers/${ticket.copier_id}`} className="underline-offset-4 hover:underline">{copierName}</Link>
                            ) : copierName}
                            {copier?.serial_number ? ` · Serial ${copier.serial_number}` : ""}
                          </p>
                          <h2 className="mt-1 whitespace-pre-line text-lg font-semibold">{ticket.problem}</h2>
                          <p className="mt-1 text-sm text-muted">
                            Opened {dateTime(ticket.created_at)}{ticket.opened_by ? ` by ${ticket.opened_by}` : ""}
                            {ticket.closed_at ? ` · Done ${dateTime(ticket.closed_at)}` : ""}
                          </p>
                        </div>
                        <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${tone}`}>{STATUS_LABEL[ticket.status]}</span>
                      </div>
                      <p className="text-sm text-muted">
                        When opened: {pages(ticket.total_pages) || "no total"} total
                        {typeof ticket.black_pages === "number" || typeof ticket.color_pages === "number"
                          ? ` · ${pages(ticket.black_pages) || "None"} black · ${pages(ticket.color_pages) || "None"} color`
                          : ""}
                        {(ticket.alerts_at_open ?? []).length ? ` · Alerts: ${(ticket.alerts_at_open ?? []).join("; ")}` : " · No alerts at open"}
                      </p>
                      <form action={updateTicket} className="grid gap-3 sm:grid-cols-2">
                        <input type="hidden" name="id" value={ticket.id} />
                        <input type="hidden" name="client_id" value={group.id} />
                        <div>
                          <label htmlFor={`status-${ticket.id}`} className="label">Status</label>
                          <select id={`status-${ticket.id}`} name="status" className="input" defaultValue={ticket.status}>
                            <option value="open">Open</option>
                            <option value="scheduled">Scheduled</option>
                            <option value="done">Done</option>
                          </select>
                        </div>
                        <div>
                          <label htmlFor={`when-${ticket.id}`} className="label">Scheduled date</label>
                          <input id={`when-${ticket.id}`} name="scheduled_on" type="date" defaultValue={ticket.scheduled_on ?? ""} className="input" />
                        </div>
                        <div>
                          <label htmlFor={`tech-${ticket.id}`} className="label">Assigned tech</label>
                          <select id={`tech-${ticket.id}`} name="assigned_to" className="input" defaultValue={ticket.assigned_to ?? ""}>
                            <option value="">Unassigned</option>
                            {people.map((member) => (
                              <option key={member.user_id} value={member.user_id}>
                                {member.email ? `${member.email} · ${member.role}` : member.role}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="sm:col-span-2">
                          <label htmlFor={`notes-${ticket.id}`} className="label">Notes</label>
                          <textarea id={`notes-${ticket.id}`} name="notes" rows={3} maxLength={4000} defaultValue={ticket.notes} className="input py-2" />
                        </div>
                        <div>
                          <button type="submit" className="btn btn-primary">Save ticket</button>
                        </div>
                      </form>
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
