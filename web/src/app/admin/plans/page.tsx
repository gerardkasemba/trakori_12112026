import type { Metadata } from "next";
import { addPlan, moveSubscribers, savePlan } from "../catalog-actions";
import { money } from "@/lib/plan-change";
import { stripeReady } from "@/lib/stripe-rest";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Plans" };

type Plan = {
  id: string;
  slug: string;
  name: string;
  copier_limit: number | null;
  contact_only: boolean;
  monthly_cents: number | null;
  yearly_cents: number | null;
  visible: boolean;
  sort_order: number;
  stripe_monthly_price_id: string;
  stripe_yearly_price_id: string;
};

type OldPrice = { plan_id: string; interval: string; cents: number; stripe_price_id: string; archived_at: string | null };

export default async function PlansPage({ searchParams }: { searchParams: Promise<{ saved?: string; bad?: string; stripe?: string; confirm?: string; moved?: string }> }) {
  const query = await searchParams;
  const admin = createAdminClient();
  const [{ data }, { data: oldPrices }] = await Promise.all([
    admin.from("plans").select("*").order("sort_order"),
    admin.from("plan_prices").select("plan_id, interval, cents, stripe_price_id, archived_at").order("created_at", { ascending: false }),
  ]);
  const plans = (data ?? []) as Plan[];
  const { data: subs } = await admin.from("subscriptions").select("plan_id, stripe_price_id, status").in("status", ["active", "past_due", "trialing"]);
  const onPrice = (priceId: string) => (subs ?? []).filter((row) => row.stripe_price_id === priceId).length;
  const paymentsOn = await stripeReady();
  const showing = plans.filter((plan) => plan.visible && !plan.contact_only);
  const rest = plans.filter((plan) => !showing.includes(plan));

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Plans</h1>
        <p className="mt-2 text-muted">This is the price on the pricing page. It is one flat rate for an office that has no dealer. The words on that page are in Settings.</p>
      </div>
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {query.moved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Offices were emailed. Each price changes at the next renewal that is at least 30 days away.</p> : null}
      {query.bad ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Check the name and the prices. Use dollars, such as 19 or 19.00.</p> : null}
      {query.stripe === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Stripe did not accept that price. Nothing was switched.</p> : null}
      {!paymentsOn ? <p className="text-sm text-muted">Stripe is not connected. A price is saved here and is not charged yet. Connect it in Settings.</p> : null}
      <div className="space-y-6">
        {showing.map((plan) => (
          <PlanPrice key={plan.id} plan={plan} confirm={query.confirm === plan.id} paying={onPrice(plan.stripe_monthly_price_id) + onPrice(plan.stripe_yearly_price_id)} archived={(oldPrices ?? []).filter((price) => price.plan_id === plan.id && price.archived_at)} onPrice={onPrice} />
        ))}
        {showing.length === 0 ? <p className="card p-6 text-muted">No plan is on the pricing page. Open the other plans below and turn one on.</p> : null}
      </div>
      <details className="card p-6">
        <summary className="cursor-pointer text-lg font-semibold">Other plans</summary>
        <p className="mt-2 text-sm text-muted">Hidden plans are not on the pricing page. A contact-us plan has no price.</p>
        <div className="mt-4 space-y-6">
          {rest.map((plan) => (
            <FullPlan key={plan.id} plan={plan} confirm={query.confirm === plan.id} oldPrices={(oldPrices ?? []).filter((price) => price.plan_id === plan.id && price.archived_at)} onPrice={onPrice} />
          ))}
          <form action={addPlan} className="flex flex-wrap items-end gap-3 border-t border-line pt-4">
            <label className="min-w-0 flex-1 text-sm">New plan name<input name="name" className="input mt-1" required /></label>
            <button type="submit" className="btn btn-secondary">Add a hidden plan</button>
          </form>
        </div>
      </details>
    </>
  );
}

function PlanPrice({ plan, confirm, paying, archived, onPrice }: { plan: Plan; confirm: boolean; paying: number; archived: OldPrice[]; onPrice: (id: string) => number }) {
  return (
    <form action={savePlan.bind(null, plan.id)} className="card space-y-4 p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-lg font-semibold">{plan.name}</h2>
        <p className="text-sm text-muted">On the pricing page</p>
      </div>
      <input type="hidden" name="copier_limit" value={plan.copier_limit ?? ""} />
      <input type="hidden" name="sort_order" value={plan.sort_order} />
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="text-sm">Name<input name="name" defaultValue={plan.name} className="input mt-1" required /></label>
        <label className="text-sm">Monthly, USD<input name="monthly" defaultValue={plan.monthly_cents == null ? "" : (plan.monthly_cents / 100).toFixed(2)} className="input mt-1" /></label>
        <label className="text-sm">Yearly, USD<input name="yearly" defaultValue={plan.yearly_cents == null ? "" : (plan.yearly_cents / 100).toFixed(2)} className="input mt-1" /></label>
      </div>
      <p className="text-sm text-muted">
        Now {money(plan.monthly_cents)} a month and {money(plan.yearly_cents)} a year. No copier cap. {paying === 0 ? "No office is paying this price yet." : `${paying} offices are paying a current price.`}
      </p>
      {archived.length > 0 ? (
        <ul className="text-sm text-muted">
          {archived.map((price) => (
            <li key={price.stripe_price_id}>{price.interval} {money(price.cents)} · {onPrice(price.stripe_price_id)} still on this older price</li>
          ))}
        </ul>
      ) : null}
      {confirm ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">This replaces {money(plan.monthly_cents)} / {money(plan.yearly_cents)}. Tick the box, then save again. Offices already paying stay on the old price.</p> : null}
      {confirm ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="confirm" value="yes" />
          I confirm this price change
        </label>
      ) : null}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" name="visible" value="1" defaultChecked />
        Show on the pricing page
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn btn-primary">Save price</button>
        {paying > 0 ? <button type="submit" formAction={moveSubscribers.bind(null, plan.id)} className="btn btn-secondary">Move offices already paying</button> : null}
      </div>
    </form>
  );
}

function FullPlan({ plan, confirm, oldPrices, onPrice }: { plan: Plan; confirm: boolean; oldPrices: OldPrice[]; onPrice: (id: string) => number }) {
  const paying = onPrice(plan.stripe_monthly_price_id) + onPrice(plan.stripe_yearly_price_id);
  return (
    <form action={savePlan.bind(null, plan.id)} className="space-y-4 border-t border-line pt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="font-semibold">{plan.name}</h3>
        <p className="text-sm text-muted">{plan.slug}{plan.visible ? "" : " · hidden"}</p>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-sm">Name<input name="name" defaultValue={plan.name} className="input mt-1" required /></label>
        <label className="text-sm">Copier cap, blank for none<input name="copier_limit" defaultValue={plan.copier_limit ?? ""} className="input mt-1" inputMode="numeric" /></label>
        <label className="text-sm">Monthly, USD<input name="monthly" defaultValue={plan.monthly_cents == null ? "" : (plan.monthly_cents / 100).toFixed(2)} className="input mt-1" /></label>
        <label className="text-sm">Yearly, USD<input name="yearly" defaultValue={plan.yearly_cents == null ? "" : (plan.yearly_cents / 100).toFixed(2)} className="input mt-1" /></label>
      </div>
      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" name="contact_only" value="1" defaultChecked={plan.contact_only} /> Contact us, no price</label>
        <label className="flex items-center gap-2"><input type="checkbox" name="visible" value="1" defaultChecked={plan.visible} /> Show on the pricing page</label>
        <label className="flex items-center gap-2">Order <input name="sort_order" defaultValue={plan.sort_order} className="input ml-2 w-20" /></label>
      </div>
      {oldPrices.length > 0 ? (
        <ul className="text-sm text-muted">
          {oldPrices.map((price) => (
            <li key={price.stripe_price_id}>{price.interval} {money(price.cents)} · {onPrice(price.stripe_price_id)} still on this older price</li>
          ))}
        </ul>
      ) : null}
      {confirm ? (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="confirm" value="yes" />
          I confirm this price change
        </label>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <button type="submit" className="btn btn-primary">Save</button>
        {paying > 0 ? <button type="submit" formAction={moveSubscribers.bind(null, plan.id)} className="btn btn-secondary">Move offices already paying</button> : null}
      </div>
    </form>
  );
}
