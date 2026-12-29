import type { Metadata } from "next";
import Link from "next/link";
import { dateOnly, trialDaysLabel, trialDaysLeft } from "@/lib/format";
import { activeLicensePcs } from "@/lib/office-license";
import { listInUse, listPayers } from "@/lib/paying";
import { createAdminClient } from "@/lib/supabase/admin";
import type { Dealer } from "@/lib/types";
import { loadAppUsage } from "@/lib/app-usage";
import { countFieldFeedback } from "@/lib/field-feedback";
import { stripeReady } from "@/lib/stripe-rest";
import { deleteFreeLicense, revokeFreeLicense } from "./catalog-actions";
import { setDealerStatus } from "./actions";

export const metadata: Metadata = { title: "Admin" };

function localDay(offset = 0): string {
  const now = new Date();
  now.setDate(now.getDate() + offset);
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

export default async function AdminHome() {
  const admin = createAdminClient();
  const today = localDay();
  const soon = localDay(7);
  const [{ data: dealerRows }, { count: officeCount }, { data: licenses }, trialResult, { count: planCount }, payers, inUse, licensed, usage, feedback] = await Promise.all([
    admin.from("dealers").select("id, company_name, email, status, created_at").order("created_at", { ascending: false }),
    admin.from("office_accounts").select("id", { count: "exact", head: true }),
    admin.from("licenses").select("id, status"),
    admin.from("trials").select("pc_hash, company_name, ends_on").order("ends_on"),
    admin.from("plans").select("id", { count: "exact", head: true }).eq("visible", true),
    listPayers(),
    listInUse(),
    activeLicensePcs(),
    loadAppUsage(),
    countFieldFeedback(),
  ]);
  const trials = (trialResult.error && /company_name|column|schema cache/i.test(trialResult.error.message)
    ? (await admin.from("trials").select("pc_hash, ends_on").order("ends_on")).data
    : trialResult.data) as { pc_hash: string; company_name?: string | null; ends_on: string }[] | null;
  const dealers = (dealerRows ?? []) as Pick<Dealer, "id" | "company_name" | "email" | "status" | "created_at">[];
  const waiting = dealers.filter((dealer) => dealer.status === "pending");
  const activeLicenses = (licenses ?? []).filter((license) => license.status === "active").length;
  const openTrials = (trials ?? []).filter((trial) => String(trial.ends_on) >= today && !licensed.has(trial.pc_hash));
  const ending = openTrials.filter((trial) => String(trial.ends_on) <= soon);
  const paymentsOn = await stripeReady();

  const cards = [
    ["Dealers waiting", waiting.length, "/admin/dealers"],
    ["Offices", officeCount ?? 0, "/admin/offices"],
    ["Paying", payers.length, "/admin/paying"],
    ["Active licenses", activeLicenses, "/admin/licenses"],
    ["Trials still running", openTrials.length, "/admin/trials"],
    ["Plans on the pricing page", planCount ?? 0, "/admin/plans"],
  ] as const;

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Overview</h1>
        <p className="mt-2 text-muted">Dealers apply to watch their clients. Offices without a dealer pay TraKoRi directly.</p>
      </div>
      {paymentsOn ? null : <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">Stripe is not connected, so an office cannot pay on the pricing page. <Link href="/admin/settings" className="underline">Connect Stripe in Settings.</Link></p>}
      <dl className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        {cards.map(([label, value, href]) => (
          <Link key={label} href={href} className="card p-5 hover:bg-soft">
            <dt className="text-sm text-muted">{label}</dt>
            <dd className="mt-1 font-display text-3xl font-semibold">{value}</dd>
          </Link>
        ))}
      </dl>
      <section className="card p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <h2 className="text-lg font-semibold">Apps</h2>
          <Link href="/admin/apps" className="text-sm underline underline-offset-4">See downloads and running apps</Link>
        </div>
        {usage.schema ? (
          <dl className="mt-4 grid grid-cols-2 gap-4 md:grid-cols-4">
            <div>
              <dt className="text-sm text-muted">Office downloads</dt>
              <dd className="mt-1 font-display text-2xl font-semibold">{usage.downloads.office}</dd>
            </div>
            <div>
              <dt className="text-sm text-muted">Field Tool downloads</dt>
              <dd className="mt-1 font-display text-2xl font-semibold">{usage.downloads.field}</dd>
            </div>
            <div>
              <dt className="text-sm text-muted">Office running now</dt>
              <dd className="mt-1 font-display text-2xl font-semibold">{usage.running.office}</dd>
            </div>
            <div>
              <dt className="text-sm text-muted">Field Tool running now</dt>
              <dd className="mt-1 font-display text-2xl font-semibold">{usage.running.field}</dd>
            </div>
          </dl>
        ) : (
          <p className="mt-3 text-sm text-muted">Run supabase/migrations/20261229000400_app_usage.sql in the Supabase SQL editor to start counting downloads and running apps.</p>
        )}
      </section>
      <section className="card p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <h2 className="text-lg font-semibold">Field Tool feedback</h2>
          <Link href="/admin/feedback" className="text-sm underline underline-offset-4">Read technician feedback</Link>
        </div>
        {feedback.schema ? (
          <p className="mt-3 text-sm text-muted">{feedback.count} {feedback.count === 1 ? "note" : "notes"} from the Field Tool dashboard.</p>
        ) : (
          <p className="mt-3 text-sm text-muted">Run supabase/migrations/20261229000500_field_feedback.sql in the Supabase SQL editor to start receiving Field Tool feedback.</p>
        )}
      </section>
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Keys in use</h2>
        {inUse.length === 0 ? <p className="mt-3 text-sm text-muted">No key has been entered on a PC yet.</p> : (
          <ul className="mt-4 divide-y divide-line text-sm">
            {inUse.map((row) => (
              <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span className="font-medium">{row.officeId ? <Link href={`/admin/offices/${row.officeId}`} className="underline-offset-4 hover:underline">{row.company}</Link> : row.company}</span>
                <span className="flex flex-wrap items-center gap-3">
                  <span className="font-mono tracking-wide">{row.key || "Code not ready"}</span>
                  {row.free ? (
                    <>
                      <form action={revokeFreeLicense.bind(null, row.id)}><button type="submit" className="btn btn-secondary">Revoke</button></form>
                      <form action={deleteFreeLicense.bind(null, row.id)}><button type="submit" className="btn btn-danger">Delete</button></form>
                    </>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <div className="grid items-start gap-6 lg:grid-cols-2">
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Dealers waiting</h2>
        {waiting.length === 0 ? <p className="mt-3 text-sm text-muted">No one is waiting.</p> : (
          <ul className="mt-4 divide-y divide-line">
            {waiting.map((dealer) => (
              <li key={dealer.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                <span>
                  <span className="font-medium">{dealer.company_name}</span>
                  <span className="ml-2 text-muted">{dealer.email}</span>
                  <span className="ml-2 text-muted">{dateOnly(dealer.created_at)}</span>
                </span>
                <span className="flex gap-2">
                  <form action={setDealerStatus.bind(null, dealer.id, "active")}><button type="submit" className="btn btn-primary">Approve</button></form>
                  <form action={setDealerStatus.bind(null, dealer.id, "suspended")}><button type="submit" className="btn btn-danger">Suspend</button></form>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="card p-6">
        <h2 className="text-lg font-semibold">Trials ending within 7 days</h2>
        {ending.length === 0 ? <p className="mt-3 text-sm text-muted">None ending this week.</p> : (
          <ul className="mt-4 divide-y divide-line text-sm">
            {ending.map((trial) => (
              <li key={trial.pc_hash} className="flex items-baseline justify-between gap-3 py-3">
                <span className="font-medium">{trial.company_name?.trim() || "Company not set"}</span>
                <span className="text-muted">{trialDaysLabel(trialDaysLeft(String(trial.ends_on)))}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      </div>
    </>
  );
}
