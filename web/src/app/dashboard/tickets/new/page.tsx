import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { createClient } from "@/lib/supabase/server";
import { createTicket } from "../actions";

export const metadata: Metadata = { title: "Open ticket" };

export default async function NewTicketPage({
  searchParams,
}: {
  searchParams: Promise<{ client?: string; copier?: string; alert?: string }>;
}) {
  const query = await searchParams;
  const { dealer } = await requireDealer();
  if (!query.client) notFound();
  const supabase = await createClient();
  const [{ data: client }, { data: copier }, { data: alert }, { data: members }] = await Promise.all([
    supabase.from("clients").select("id, business_name").eq("id", query.client).maybeSingle(),
    query.copier
      ? supabase.from("copiers").select("id, brand, model, serial_number").eq("id", query.copier).eq("client_id", query.client).maybeSingle()
      : Promise.resolve({ data: null }),
    query.alert
      ? supabase.from("alerts").select("id, title, detail").eq("id", query.alert).eq("client_id", query.client).maybeSingle()
      : Promise.resolve({ data: null }),
    supabase.from("dealer_members").select("user_id, role, email").eq("dealer_id", dealer.id),
  ]);
  if (!client) notFound();
  const name = copier ? [copier.brand, copier.model].filter(Boolean).join(" ") || "Copier" : "";
  const problem = alert ? [alert.title, alert.detail].filter(Boolean).join("\n") : "";

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <Link href={`/dashboard/clients/${client.id}`} className="text-sm text-muted underline-offset-4 hover:underline">
          {client.business_name}
        </Link>
        <h1 className="mt-1 text-3xl font-semibold">Open ticket</h1>
        <p className="mt-2 text-muted">
          {name ? `${name}${copier?.serial_number ? ` · Serial ${copier.serial_number}` : ""}. ` : ""}
          The page count and the alerts at this moment are saved with the ticket.
        </p>
      </div>
      <form action={createTicket} className="card space-y-4 p-5">
        <input type="hidden" name="client_id" value={client.id} />
        {copier ? <input type="hidden" name="copier_id" value={copier.id} /> : null}
        {alert ? <input type="hidden" name="alert_id" value={alert.id} /> : null}
        <div>
          <label htmlFor="problem" className="label">Problem</label>
          <textarea id="problem" name="problem" required rows={4} maxLength={1000} defaultValue={problem} className="input py-2" />
        </div>
        <div>
          <label htmlFor="assigned_to" className="label">Assigned tech</label>
          <select id="assigned_to" name="assigned_to" className="input" defaultValue="">
            <option value="">Unassigned</option>
            {(members ?? []).map((member) => (
              <option key={member.user_id} value={member.user_id}>
                {member.email ? `${member.email} · ${member.role}` : member.role}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="notes" className="label">Notes</label>
          <textarea id="notes" name="notes" rows={3} maxLength={4000} className="input py-2" />
        </div>
        <button type="submit" className="btn btn-primary">Open ticket</button>
      </form>
    </div>
  );
}
