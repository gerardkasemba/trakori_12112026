import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { requireDealer } from "@/lib/dealer";
import { ago } from "@/lib/format";
import { refreshDealerAlerts } from "@/lib/ops";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { acknowledgeAlert, assignAlert, snoozeAlert } from "./actions";

export const metadata: Metadata = { title: "Alerts" };

const KIND: Record<string, string> = {
  down: "Down",
  jam: "Jam",
  service_code: "Service code",
  toner: "Toner",
  offline: "Office PC",
  integration_drift: "Integration",
};

type AlertRow = {
  id: string;
  client_id: string | null;
  copier_id: string | null;
  kind: string;
  title: string;
  detail: string;
  urgency: number;
  opened_at: string;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  snoozed_until: string | null;
  assigned_to: string | null;
  clients: { business_name: string } | { business_name: string }[] | null;
};

type Member = { user_id: string; role: string; email: string };

function clientName(row: AlertRow): string {
  const client = Array.isArray(row.clients) ? row.clients[0] : row.clients;
  return client?.business_name ?? (row.kind === "integration_drift" ? "Integration health" : "Client");
}

function groupsOf(rows: AlertRow[]): { id: string; name: string; rows: AlertRow[] }[] {
  const groups: { id: string; name: string; rows: AlertRow[] }[] = [];
  const byId = new Map<string, { id: string; name: string; rows: AlertRow[] }>();
  for (const row of rows) {
    const id = row.client_id || "integration";
    let group = byId.get(id);
    if (!group) {
      group = { id, name: clientName(row), rows: [] };
      byId.set(id, group);
      groups.push(group);
    }
    group.rows.push(row);
  }
  return groups;
}

function alertsHref(snoozed: boolean, client?: string): string {
  const params = new URLSearchParams();
  if (snoozed) params.set("snoozed", "1");
  if (client) params.set("client", client);
  const query = params.toString();
  return query ? `/dashboard/alerts?${query}` : "/dashboard/alerts";
}

function kindsOf(rows: AlertRow[]): string {
  const labels: string[] = [];
  for (const row of rows) {
    const label = KIND[row.kind] ?? row.kind;
    if (!labels.includes(label)) labels.push(label);
  }
  return labels.join(" · ");
}

function AlertFields({ row, snoozed }: { row: AlertRow; snoozed: boolean }) {
  return (
    <>
      <input type="hidden" name="id" value={row.id} />
      <input type="hidden" name="client_id" value={row.client_id ?? ""} />
      {snoozed ? <input type="hidden" name="snoozed" value="1" /> : null}
    </>
  );
}

export default async function AlertsPage({ searchParams }: { searchParams: Promise<{ snoozed?: string; saved?: string; client?: string }> }) {
  const { dealer, userId, email } = await requireDealer();
  const query = await searchParams;
  const showSnoozed = query.snoozed === "1";
  let refreshError: { code?: string; message?: string } | null = null;
  try {
    if (email) {
      await createAdminClient()
        .from("dealer_members")
        .update({ email: email.toLowerCase() })
        .eq("user_id", userId)
        .eq("dealer_id", dealer.id)
        .eq("email", "");
    }
    await refreshDealerAlerts(dealer.id);
  } catch (err) {
    refreshError = err as { code?: string; message?: string };
  }
  const supabase = await createClient();
  const now = new Date();
  const [{ data, error }, membersResult] = await Promise.all([
    supabase
      .from("alerts")
      .select("id, client_id, copier_id, kind, title, detail, urgency, opened_at, acknowledged_at, acknowledged_by, snoozed_until, assigned_to, clients(business_name)")
      .eq("dealer_id", dealer.id)
      .is("closed_at", null)
      .order("urgency")
      .order("opened_at"),
    supabase.from("dealer_members").select("user_id, role, email").eq("dealer_id", dealer.id),
  ]);

  if (databaseNotReady(error) || databaseNotReady(refreshError)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Alerts</h1>
        <DatabaseSetup />
      </div>
    );
  }
  if (refreshError) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Alerts</h1>
        <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">
          Alerts could not be refreshed from the latest reports. Reload the page.
        </p>
      </div>
    );
  }

  const members = (membersResult.error ? [] : (membersResult.data ?? [])) as Member[];
  const nameOf = new Map(members.map((member) => [member.user_id, member.email || member.role]));
  const all = (data ?? []) as AlertRow[];
  const rows = all.filter((row) => {
    if (!row.snoozed_until) return true;
    const until = new Date(row.snoozed_until).getTime();
    return showSnoozed || until <= now.getTime();
  });
  const groups = groupsOf(rows);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{dealer.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Alerts</h1>
          <p className="mt-2 max-w-2xl text-muted">
            Clients are listed on their own. Open one to acknowledge, snooze, or assign what is wrong. An alert closes
            on its own when the next check-in says it is fixed.
          </p>
        </div>
        <Link href={alertsHref(!showSnoozed, query.client)} className="text-sm underline-offset-4 hover:underline">
          {showSnoozed ? "Hide snoozed" : "Show snoozed"}
        </Link>
      </div>

      {query.saved === "0" ? (
        <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">
          That change did not save. Reload and try again.
        </p>
      ) : null}

      {rows.length === 0 ? (
        <div className="card p-10 text-center">
          <h2 className="text-xl font-semibold">Nothing needs attention</h2>
          <p className="mt-2 text-muted">
            {all.length
              ? `${all.length} alert${all.length === 1 ? " is" : "s are"} snoozed.`
              : "This list is built from the latest copier reports and office check-ins."}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {groups.map((group) => (
            <ClientFold
              key={group.id}
              open={query.client === group.id || groups.length === 1}
              title={group.name}
              detail={kindsOf(group.rows)}
              badge={group.rows.length === 1 ? "1 alert" : `${group.rows.length} alerts`}
            >
              {group.id === "integration" ? null : (
                <div className="flex justify-end px-4 py-3 sm:px-5">
                  <Link href={`/dashboard/clients/${group.id}`} className="text-sm font-medium text-olive underline-offset-4 hover:underline">
                    Open client
                  </Link>
                </div>
              )}
              <ul className="divide-y divide-line">
                {group.rows.map((row) => (
                  <li key={row.id} className="space-y-3 px-4 py-4 sm:px-5">
                    <div>
                      <p className="text-xs font-semibold uppercase tracking-wider text-muted">{KIND[row.kind] ?? row.kind}</p>
                      <h2 className="mt-1 text-lg font-semibold">{row.title}</h2>
                      <p className="mt-1 text-sm text-muted">
                        {row.detail} · Opened {ago(row.opened_at, now.getTime())}
                        {row.acknowledged_at ? ` · Acknowledged by ${nameOf.get(row.acknowledged_by ?? "") || "a teammate"}` : ""}
                        {row.assigned_to ? ` · Assigned to ${nameOf.get(row.assigned_to) || "a teammate"}` : ""}
                        {row.snoozed_until && new Date(row.snoozed_until) > now ? ` · Snoozed until ${new Date(row.snoozed_until).toLocaleString("en-US")}` : ""}
                      </p>
                    </div>
                    <div className="flex w-full flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
                      {row.client_id ? (
                        <Link
                          href={`/dashboard/tickets/new?client=${row.client_id}${row.copier_id ? `&copier=${row.copier_id}` : ""}&alert=${row.id}`}
                          className="btn btn-primary w-full sm:w-auto"
                        >
                          Open ticket
                        </Link>
                      ) : null}
                      {row.acknowledged_at ? null : (
                        <form action={acknowledgeAlert}>
                          <AlertFields row={row} snoozed={showSnoozed} />
                          <button type="submit" className="btn btn-secondary w-full sm:w-auto">Acknowledge</button>
                        </form>
                      )}
                      <form action={snoozeAlert}>
                        <AlertFields row={row} snoozed={showSnoozed} />
                        <button type="submit" className="btn btn-secondary w-full sm:w-auto">Snooze 1 day</button>
                      </form>
                      <form action={assignAlert} className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
                        <AlertFields row={row} snoozed={showSnoozed} />
                        <label className="sr-only" htmlFor={`assign-${row.id}`}>Assign to a tech</label>
                        <select id={`assign-${row.id}`} name="assigned_to" className="input w-full sm:w-56" defaultValue={row.assigned_to ?? ""}>
                          <option value="">Unassigned</option>
                          {members.map((member) => (
                            <option key={member.user_id} value={member.user_id}>
                              {member.email ? `${member.email} · ${member.role}` : member.role}
                            </option>
                          ))}
                        </select>
                        <button type="submit" className="btn btn-secondary w-full sm:w-auto">Assign</button>
                      </form>
                    </div>
                  </li>
                ))}
              </ul>
            </ClientFold>
          ))}
        </div>
      )}
    </div>
  );
}
