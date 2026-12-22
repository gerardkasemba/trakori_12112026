import type { Metadata } from "next";
import Link from "next/link";
import { SiteHeader } from "@/components/site-header";
import { benefitLines, loadPlanCopy } from "@/lib/plan-benefits";
import { money } from "@/lib/plan-change";
import { stripeReady } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";
import { pageMetadata } from "@/lib/seo";

export const metadata: Metadata = pageMetadata({
  title: "Pricing",
  description: "Start TraKoRi with a free trial, then keep the office on the free plan or a paid office plan.",
  path: "/pricing",
});

type Plan = {
  id: string;
  name: string;
  contact_only: boolean;
  monthly_cents: number | null;
  yearly_cents: number | null;
};

export default async function PricingPage({ searchParams }: { searchParams: Promise<{ stripe?: string }> }) {
  const query = await searchParams;
  const admin = createAdminClient();
  const [{ data }, copy] = await Promise.all([
    admin.from("plans").select("id, name, contact_only, monthly_cents, yearly_cents, sort_order").eq("visible", true).order("sort_order"),
    loadPlanCopy(admin),
  ]);
  const paymentsOn = await stripeReady();
  const plan = ((data ?? []) as Plan[]).find((item) => !item.contact_only) ?? null;
  const tables = [
    { key: "free", title: "Free", price: "No charge", note: "After the trial, until you pay", lines: benefitLines(copy.free, copy.free), interval: "" },
    { key: "monthly", title: "Monthly", price: plan ? money(plan.monthly_cents) : "None", note: "Each month", lines: benefitLines(copy.monthly, copy.monthly), interval: "monthly" },
    { key: "yearly", title: "Yearly", price: plan ? money(plan.yearly_cents) : "None", note: copy.yearlyLabel, lines: benefitLines(copy.yearly, copy.yearly), interval: "yearly" },
  ];

  return (
    <>
      <SiteHeader />
      <main className="mx-auto max-w-6xl px-6 py-12">
        <p className="eyebrow">Offices</p>
        <h1 className="mt-2 text-4xl font-semibold">Plans</h1>
        <p className="mt-3 max-w-2xl text-muted">
          An office without a dealer gets {copy.trialDays} days free, then one price for the whole office.
          There is no copier limit on a paid plan. An office that uses a dealer code pays that dealer instead.
        </p>
        {query.stripe === "0" ? <p className="mt-4 rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Checkout is not available yet. The price list is still correct.</p> : null}
        {!paymentsOn ? <p className="mt-4 text-sm text-muted">Payments are not turned on yet. You can still start the free trial from the TraKoRi app.</p> : null}
        {!plan ? <p className="mt-8 rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">The plan price is not in the database yet. Run supabase/migrations/20261212000400_office_licenses.sql and 20261212000500_flat_office_plan.sql in the Supabase SQL editor, then reload.</p> : null}
        <div className="mt-8 grid gap-4 lg:grid-cols-3">
          {tables.map((table) => (
            <section key={table.key} className="card flex flex-col overflow-hidden">
              <div className="border-b border-line px-5 py-4">
                <h2 className="text-xl font-semibold">{table.title}</h2>
                <p className="mt-2 text-3xl font-semibold">{table.price}{table.key === "free" ? null : <span className="text-base font-normal text-muted"> / {table.key === "yearly" ? "year" : "month"}</span>}</p>
                <p className="mt-1 text-sm text-muted">{table.note}</p>
              </div>
              <table className="w-full text-sm">
                <caption className="sr-only">{table.title} benefits</caption>
                <tbody>
                  {table.lines.map((line) => (
                    <tr key={line} className="border-b border-line last:border-0">
                      <td className="px-5 py-3">{line}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="mt-auto p-5">
                {table.interval && plan ? (
                  <form action="/api/billing/checkout" method="post">
                    <input type="hidden" name="plan" value={plan.id} />
                    <input type="hidden" name="interval" value={table.interval} />
                    <button type="submit" className="btn btn-primary w-full">Buy {table.title.toLowerCase()}</button>
                  </form>
                ) : (
                  <Link href="/#office" className="btn btn-secondary w-full">Start the trial in the app</Link>
                )}
              </div>
            </section>
          ))}
        </div>
      </main>
    </>
  );
}
