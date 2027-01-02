import type { Metadata } from "next";
import { DashboardNav, type NavGroup } from "@/components/dashboard-nav";
import { requireAdmin } from "@/lib/dealer";
import { privateMetadata } from "@/lib/seo";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";
export const metadata: Metadata = privateMetadata("Admin", "/admin");

export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  const session = await requireAdmin();
  const { count } = await createAdminClient()
    .from("dealers")
    .select("id", { count: "exact", head: true })
    .eq("status", "pending");

  const work: NavGroup = {
    id: "work",
    label: "TraKoRi",
    items: [
      { href: "/admin", label: "Overview" },
      { href: "/admin/apps", label: "Apps" },
      { href: "/admin/feedback", label: "Feedback" },
      { href: "/admin/field-keys", label: "Field keys" },
      { href: "/admin/waitlist", label: "Waitlist" },
      { href: "/admin/health", label: "Integration health" },
      { href: "/admin/dealers", label: "Dealers", badge: count || undefined },
    ],
  };
  const offices: NavGroup = {
    id: "offices",
    label: "Offices",
    items: [
      { href: "/admin/offices", label: "Offices" },
      { href: "/admin/paying", label: "Paying" },
      { href: "/admin/licenses", label: "Licenses" },
      { href: "/admin/trials", label: "Trials" },
    ],
  };
  const catalog: NavGroup = {
    id: "catalog",
    label: "Catalog",
    items: [
      { href: "/admin/plans", label: "Plans" },
      { href: "/admin/drivers", label: "Drivers" },
      { href: "/admin/settings", label: "Settings" },
      { href: "/admin/site", label: "Site" },
      { href: "/admin/resend", label: "Resend" },
      { href: "/admin/discounts", label: "Discounts" },
      { href: "/admin/prices/history", label: "Price history" },
    ],
  };
  const groups = [work, offices, catalog];
  if (session.dealer) {
    groups.push({ id: "dealer", label: "Dealer", items: [{ href: "/dashboard", label: "Dealer dashboard" }] });
  }

  return (
    <div className="min-h-dvh md:pl-64">
      <DashboardNav groups={groups} company="TraKoRi" email={session.email} home="/admin" />
      <main className="min-w-0 space-y-6 px-4 py-6 sm:px-6 sm:py-8">{children}</main>
    </div>
  );
}
