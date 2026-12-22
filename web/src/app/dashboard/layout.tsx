import type { Metadata } from "next";
import { DashboardNav, type NavGroup } from "@/components/dashboard-nav";
import { requireDealer } from "@/lib/dealer";
import { canBill, canEditClients, canManageTeam, canShip } from "@/lib/roles";
import { privateMetadata } from "@/lib/seo";
import { createClient } from "@/lib/supabase/server";

export const metadata: Metadata = privateMetadata("Dealer dashboard", "/dashboard");

export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { dealer, email, isAdmin, role } = await requireDealer();
  const supabase = await createClient();
  const { data: openRows, error } = await supabase
    .from("alerts")
    .select("snoozed_until")
    .eq("dealer_id", dealer.id)
    .is("closed_at", null);
  const now = Date.now();
  const openAlerts = error
    ? 0
    : (openRows ?? []).filter((row) => !row.snoozed_until || new Date(row.snoozed_until).getTime() <= now).length;

  const clients: NavGroup = {
    id: "clients",
    label: "Clients",
    items: [{ href: "/dashboard", label: canEditClients(role) ? "All clients" : "Clients" }],
  };

  const service: NavGroup = {
    id: "service",
    label: "Service",
    items: [
      { href: "/dashboard/alerts", label: "Alerts", badge: openAlerts || undefined },
      { href: "/dashboard/tickets", label: "Tickets" },
      { href: "/dashboard/opportunities", label: "Opportunities" },
      { href: "/dashboard/reports", label: "Reports" },
    ],
  };
  if (canShip(role)) service.items.splice(1, 0, { href: "/dashboard/supplies", label: "Toner to ship" });

  const groups: NavGroup[] = [clients, service];
  if (canBill(role)) {
    groups.push({ id: "billing", label: "Billing", items: [{ href: "/dashboard/billing", label: "Billing" }] });
  }
  if (canManageTeam(role) || isAdmin) {
    const account: NavGroup = { id: "account", label: "Account", items: [] };
    if (canManageTeam(role)) {
      account.items.push({ href: "/dashboard/team", label: "Team" }, { href: "/dashboard/notifications", label: "Notifications" });
    }
    if (isAdmin) account.items.push({ href: "/admin", label: "Platform admin" });
    groups.push(account);
  }

  return (
    <div className="min-h-dvh md:pl-64">
      <DashboardNav groups={groups} company={dealer.company_name} email={email} />
      {dealer.status !== "active" ? (
        <div className={dealer.status === "pending" ? "bg-warn/10" : "bg-bad/10"}>
          <p className="px-4 py-3 text-sm font-medium sm:px-6">
            {dealer.status === "pending"
              ? "Your dealer account is waiting for approval. You can look around; adding clients opens once it is approved."
              : "Your dealer account is suspended. Clients' TraKoRi keeps printing, but monitoring is paused. Contact TraKoRi."}
          </p>
        </div>
      ) : null}
      <form action="/dashboard/search" className="flex items-center gap-2 px-4 pt-4 sm:px-6">
        <label htmlFor="dealer-search" className="sr-only">Search clients, serials, models, or IP addresses</label>
        <input id="dealer-search" name="q" placeholder="Client, serial, model, or IP" className="input" autoComplete="off" />
        <button type="submit" className="btn btn-secondary shrink-0">Search</button>
      </form>
      <main className="min-w-0 px-4 py-6 sm:px-6 sm:py-8">{children}</main>
    </div>
  );
}
