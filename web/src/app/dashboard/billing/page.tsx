import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { billStanding, hasBill, PAY_LABEL, PLAN_LABEL, type TermsError } from "@/lib/billing-terms";
import { requireDealer } from "@/lib/dealer";
import { billingSheet, type BillLine } from "@/lib/billing-sheet";
import { pages } from "@/lib/format";
import { calendarDay, shiftMonth } from "@/lib/meters";
import { mailReady } from "@/lib/notify";
import { canBill } from "@/lib/roles";
import { setBillingDay } from "./actions";
import { PeriodBill } from "./period-bill";
import { TermsForm } from "./terms-form";

export const metadata: Metadata = { title: "Billing" };

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

function cell(value: number | null, waiting: boolean): string {
  if (waiting) return "";
  return pages(value) || "None";
}

function usageBadge(lines: BillLine[]): string {
  if (!lines.length) return "No copiers";
  if (lines.every((line) => line.waiting)) return "Not yet";
  if (!lines.some((line) => line.totalUsed != null)) return "No reading";
  const total = lines.reduce((sum, line) => sum + (line.totalUsed ?? 0), 0);
  return `${pages(total)} pages`;
}

const TERMS_NOTE: Record<TermsError, string> = {
  plan: "Choose how this client is billed.",
  money: "Enter amounts in dollars, such as 125.00.",
  rate: "Enter a page price in dollars, such as 0.0125.",
  pages: "Included pages must be a whole number.",
  email: "Enter a valid billing email, or leave it blank.",
  pay: "Choose how this client pays.",
  service: "Enter a service name and an amount in dollars, such as 150.00.",
};

export default async function BillingPage({
  searchParams,
}: {
  searchParams: Promise<{
    year?: string;
    month?: string;
    client?: string;
    saved?: string;
    sent?: string;
    paid?: string;
    receipt?: string;
    reopen?: string;
    mail?: string;
    email?: string;
    amount?: string;
    bill?: string;
    already?: string;
    terms?: string;
    date?: string;
  }>;
}) {
  const query = await searchParams;
  const now = new Date();
  const year = Number(query.year) || now.getUTCFullYear();
  const month = Math.min(12, Math.max(1, Number(query.month) || now.getUTCMonth() + 1));
  const { dealer, role } = await requireDealer();
  if (!canBill(role)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Billing</h1>
        <p className="text-muted">Billing is for the account owner.</p>
      </div>
    );
  }
  const sheet = await billingSheet(year, month);
  const prev = shiftMonth(year, month, -1);
  const next = shiftMonth(year, month, 1);
  const accounts = sheet.accounts;
  const notice = noticeOf(query);
  const schemaMissing = databaseNotReady(sheet.error);
  const mailOn = await mailReady();
  const blocked = Boolean(sheet.error) && !schemaMissing;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{dealer.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Billing</h1>
          <p className="mt-2 max-w-2xl text-muted">
            Each client has its own price, the services you charge them, the person who receives the bill, and how they pay. A period stays open until
            you email the bill or record that you sent it. It shows as paid when you record the payment. TraKoRi does
            not collect the money.
          </p>
        </div>
        <a href={`/dashboard/billing/export?year=${year}&month=${month}`} className="btn btn-secondary">
          Download CSV
        </a>
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <Link href={`/dashboard/billing?year=${prev.year}&month=${prev.month}`} className="btn btn-secondary">
          Previous
        </Link>
        <p className="font-semibold">{MONTHS[month - 1]} {year}</p>
        <Link href={`/dashboard/billing?year=${next.year}&month=${next.month}`} className="btn btn-secondary">
          Next
        </Link>
      </div>

      {notice ? (
        <p role="status" className={`rounded-lg border px-4 py-3 text-sm ${notice.good ? "border-good/30 bg-good/5 text-good" : "border-bad/30 bg-bad/5 text-bad"}`}>
          {notice.text}
        </p>
      ) : null}

      {databaseNotReady(sheet.error) ? <DatabaseSetup /> : null}

      {blocked ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Billing could not be loaded. Try again.</p> : null}

      {!blocked && accounts.length === 0 ? (
        <div className="card p-10 text-center text-muted">No clients to bill yet.</div>
      ) : null}

      {!blocked && accounts.length > 0 ? (
        <div className="space-y-3">
          {accounts.map((account) => {
            const lines = sheet.lines.filter((line) => line.clientId === account.id);
            const standing = billStanding(account.terms, account.charge, account.bill);
            const active = hasBill(account.terms, year, month);
            const detail = schemaMissing
              ? [account.contract || "No contract", `Billing day ${account.billingDay}`, lines.some((line) => line.estimated) ? "Estimated" : ""].filter(Boolean).join(" · ")
              : [
                  active && account.terms.plan === "none" ? "Services" : PLAN_LABEL[account.terms.plan],
                  active ? account.terms.billToEmail || "No recipient" : "",
                  active ? PAY_LABEL[account.terms.payMethod] : "",
                  usageBadge(lines),
                  lines.some((line) => line.estimated) ? "Estimated" : "",
                ].filter(Boolean).join(" · ");
            const badgeClass = standing.tone === "paid" ? "bg-good/10 text-good" : standing.tone === "due" ? "bg-warn/10 text-warn" : "bg-soft";
            return (
              <ClientFold
                key={account.id}
                open={query.client === account.id || accounts.length === 1}
                title={account.name}
                detail={detail}
                badge={schemaMissing ? usageBadge(lines) : standing.label}
                badgeClass={schemaMissing ? "bg-soft" : badgeClass}
              >
                <div className="flex justify-end px-4 py-3 sm:px-5">
                  <Link href={`/dashboard/clients/${account.id}`} className="text-sm font-medium text-olive underline-offset-4 hover:underline">
                    Open client
                  </Link>
                </div>
                {lines.length === 0 ? (
                  <p className="px-4 pb-4 text-sm text-muted sm:px-5">No copiers on this client yet.</p>
                ) : (
                  <>
                    <ul className="space-y-3 px-4 pb-4 md:hidden">
                      {lines.map((line) => (
                        <li key={line.copierId} className="rounded-xl border border-line p-4 text-sm">
                          <MeterLine line={line} />
                        </li>
                      ))}
                    </ul>
                    <div className="hidden overflow-x-auto md:block">
                      <table className="w-full min-w-[720px] text-left text-sm">
                        <thead className="border-b border-line text-muted">
                          <tr>
                            <th scope="col" className="px-5 py-3 font-medium">Copier</th>
                            <th scope="col" className="px-5 py-3 font-medium">Black used</th>
                            <th scope="col" className="px-5 py-3 font-medium">Color used</th>
                            <th scope="col" className="px-5 py-3 font-medium">Total used</th>
                            <th scope="col" className="px-5 py-3 font-medium">End counts</th>
                          </tr>
                        </thead>
                        <tbody>
                          {lines.map((line) => (
                            <tr key={line.copierId} className="border-b border-line last:border-0">
                              <td className="px-5 py-3">
                                <div>{line.copier}</div>
                                <div className="text-muted">{line.serial ? `Serial ${line.serial}` : "No serial"}</div>
                              </td>
                              <td className="px-5 py-3 tabular-nums">{cell(line.blackUsed, line.waiting)}</td>
                              <td className="px-5 py-3 tabular-nums">{cell(line.colorUsed, line.waiting)}</td>
                              <td className="px-5 py-3 tabular-nums font-medium">{cell(line.totalUsed, line.waiting)}</td>
                              <td className="px-5 py-3 text-muted">
                                <EndCounts line={line} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
                <form action={setBillingDay} className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-4 sm:px-5">
                  <input type="hidden" name="client_id" value={account.id} />
                  <input type="hidden" name="year" value={year} />
                  <input type="hidden" name="month" value={month} />
                  <label className="text-sm font-medium" htmlFor={`day-${account.id}`}>Billing day</label>
                  <input id={`day-${account.id}`} name="billing_day" type="number" min={1} max={28} defaultValue={account.billingDay} className="input w-24" />
                  <button type="submit" className="btn btn-secondary">Save day</button>
                  <p className="w-full text-sm text-muted">The period closes on this day. Use 1–28.</p>
                </form>
                {schemaMissing ? null : (
                  <>
                    <TermsForm
                      key={JSON.stringify(account.terms)}
                      clientId={account.id}
                      year={year}
                      month={month}
                      terms={account.terms}
                      contactName={account.contactName}
                      contactEmail={account.email}
                    />
                    <PeriodBill account={account} year={year} month={month} mailOn={mailOn} today={calendarDay()} />
                  </>
                )}
              </ClientFold>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

function noticeOf(query: {
  saved?: string;
  sent?: string;
  paid?: string;
  receipt?: string;
  reopen?: string;
  mail?: string;
  email?: string;
  amount?: string;
  bill?: string;
  already?: string;
  terms?: string;
  date?: string;
}): { good: boolean; text: string } | null {
  if (query.saved === "1") return { good: true, text: "Billing for this client was saved." };
  if (query.sent === "email") return { good: true, text: "The bill was emailed. It stays sent until you record the payment." };
  if (query.sent === "manual") return { good: true, text: "Recorded as sent. TraKoRi did not email anyone. Record the payment when it arrives." };
  if (query.reopen === "1") return { good: true, text: "This bill is open again. The next one uses the current price." };
  if (query.paid === "1" && query.receipt === "1") return { good: true, text: "Payment recorded. A receipt was emailed." };
  if (query.paid === "1" && query.receipt === "0") return { good: false, text: "Payment recorded. The receipt email did not go out, so tell the client yourself." };
  if (query.paid === "1") return { good: true, text: "Payment recorded. No receipt was emailed." };
  if (query.already === "paid") return { good: false, text: "This period is already marked paid." };
  if (query.mail === "0") return { good: false, text: "Email is not connected, so TraKoRi did not send anything. You can still record that you sent the bill yourself." };
  if (query.email === "missing") return { good: false, text: "Add the person who should receive the bill, including an email, and save." };
  if (query.email === "0") return { good: false, text: "The email did not go out. The bill was not marked sent." };
  if (query.amount === "0") return { good: false, text: "This amount is not ready to bill. Open the client and read the note under the charge." };
  if (query.date === "0") return { good: false, text: "Enter the date the payment arrived." };
  if (query.bill === "owner") return { good: false, text: "Only the account owner can change billing." };
  if (query.bill === "mailsave") return { good: false, text: "The email was sent, but the bill was not recorded. Email it again, or record that you sent it." };
  if (query.bill === "save") return { good: false, text: "That billing change was not saved. Try again." };
  if (query.terms && query.terms in TERMS_NOTE) return { good: false, text: TERMS_NOTE[query.terms as TermsError] };
  return null;
}

function MeterLine({ line }: { line: BillLine }) {
  return (
    <>
      <p className="font-medium">{line.copier}</p>
      <p className="text-muted">{line.serial ? `Serial ${line.serial}` : "No serial"}</p>
      <dl className="mt-3 grid grid-cols-3 gap-2">
        <div>
          <dt className="text-muted">Black</dt>
          <dd className="font-medium tabular-nums">{cell(line.blackUsed, line.waiting)}</dd>
        </div>
        <div>
          <dt className="text-muted">Color</dt>
          <dd className="font-medium tabular-nums">{cell(line.colorUsed, line.waiting)}</dd>
        </div>
        <div>
          <dt className="text-muted">Total</dt>
          <dd className="font-semibold tabular-nums">{cell(line.totalUsed, line.waiting)}</dd>
        </div>
      </dl>
      <p className="mt-3 text-muted">
        <EndCounts line={line} />
      </p>
    </>
  );
}

function EndCounts({ line }: { line: BillLine }) {
  return (
    <>
      {line.waiting ? "End counts not yet" : `End ${cell(line.blackEnd, false)} black · ${cell(line.colorEnd, false)} color · ${cell(line.totalEnd, false)} total`}
      {line.estimated ? <span className="mt-1 block font-semibold text-warn">Estimated</span> : null}
      {line.note && !line.estimated ? <span className="mt-1 block">{line.note}</span> : null}
    </>
  );
}
