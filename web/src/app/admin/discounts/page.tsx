import type { Metadata } from "next";
import { addDiscount, endDiscount } from "../catalog-actions";
import { money } from "@/lib/plan-change";
import { stripeReady } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Discounts" };

export default async function DiscountsPage({ searchParams }: { searchParams: Promise<{ saved?: string; bad?: string; stripe?: string }> }) {
  const query = await searchParams;
  const { data } = await createAdminClient().from("discount_codes").select("id, code, percent_off, amount_off_cents, active, stripe_promotion_code_id").order("created_at", { ascending: false });
  const paymentsOn = await stripeReady();
  const codes = data ?? [];
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Discounts</h1>
        <p className="mt-2 text-muted">A code an office can type at checkout. Fill either the percent or the dollar amount.</p>
      </div>
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {query.bad || query.stripe === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That code was not created.</p> : null}
      {!paymentsOn ? <p className="text-sm text-muted">Stripe is not connected, so a code is saved here and is not usable at checkout yet. Connect it in Settings.</p> : null}
      <div className="grid items-start gap-6 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <form action={addDiscount} className="card grid gap-3 p-6">
          <h2 className="text-lg font-semibold">New code</h2>
          <label className="text-sm">Code<input name="code" className="input mt-1" required /></label>
          <label className="text-sm">Kind
            <select name="kind" className="input mt-1" defaultValue="percent">
              <option value="percent">Percent</option>
              <option value="amount">Amount in dollars</option>
            </select>
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm">Percent<input name="percent" type="number" min={1} max={100} className="input mt-1" /></label>
            <label className="text-sm">Dollars<input name="amount" className="input mt-1" /></label>
          </div>
          <button type="submit" className="btn btn-primary">Create code</button>
        </form>
        <ul className="card divide-y divide-line">
          {codes.map((code) => (
            <li key={code.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm">
              <span>{code.code} · {code.percent_off ? `${code.percent_off}%` : money(code.amount_off_cents)} · {code.active ? "Active" : "Ended"}{code.stripe_promotion_code_id ? "" : " · not in Stripe"}</span>
              {code.active ? (
                <form action={endDiscount.bind(null, code.id)}><button type="submit" className="btn btn-secondary">End</button></form>
              ) : null}
            </li>
          ))}
          {codes.length === 0 ? <li className="px-5 py-6 text-muted">No codes yet.</li> : null}
        </ul>
      </div>
    </>
  );
}
