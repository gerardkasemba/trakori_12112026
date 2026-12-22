import { formatDay, hasBill, money, payLabel, type StoredBill } from "@/lib/billing-terms";
import type { BillAccount } from "@/lib/billing-sheet";
import { dateTime } from "@/lib/format";
import { emailReceipt, markClientBillPaid, reopenClientBill, sendClientBill } from "./actions";

export function PeriodBill({
  account,
  year,
  month,
  mailOn,
  today,
}: {
  account: BillAccount;
  year: number;
  month: number;
  mailOn: boolean;
  today: string;
}) {
  const bill = account.bill;
  const locked = bill?.status === "sent" || bill?.status === "paid";
  const cents = locked ? bill?.amount_cents ?? null : account.charge.cents;
  const lines = locked && bill?.summary ? bill.summary.split("\n").filter(Boolean) : account.charge.lines;
  const ready = cents != null && (locked || account.charge.ready);
  const billed = hasBill(account.terms, year, month);
  const canEmail = Boolean(mailOn && account.terms.billToEmail);

  return (
    <section className="space-y-4 border-t border-line px-4 py-4 sm:px-5" aria-labelledby={`period-${account.id}`}>
      <div>
        <h3 id={`period-${account.id}`} className="text-base font-semibold">This period</h3>
        <p className="mt-1 text-sm text-muted">{periodNote(bill, billed)}</p>
      </div>
      <ul className="space-y-1 text-sm">
        {lines.map((line, index) => (
          <li key={`${index}-${line}`}>{line}</li>
        ))}
      </ul>
      {cents != null ? (
        <p className="text-lg font-semibold tabular-nums">
          {bill?.status === "paid" ? "Paid" : bill?.status === "sent" ? "Sent" : "Due"} {money(cents)}
        </p>
      ) : null}
      {billed ? <p className="text-sm">{statusText(bill)}</p> : null}

      {billed && bill?.status !== "paid" && ready ? (
        <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap">
          {canEmail ? (
            <form action={sendClientBill}>
              <Hidden clientId={account.id} year={year} month={month} />
              <input type="hidden" name="delivery" value="email" />
              <button type="submit" className="btn btn-primary w-full sm:w-auto">
                {bill?.status === "sent" ? "Email this bill again" : `Email bill to ${account.terms.billToEmail}`}
              </button>
            </form>
          ) : (
            <p className="text-sm text-muted">
              {account.terms.billToEmail
                ? "Email is not connected, so TraKoRi cannot send this bill."
                : "Add a billing email to send the bill from TraKoRi."}
            </p>
          )}
          {bill?.status === "sent" ? (
            <form action={reopenClientBill}>
              <Hidden clientId={account.id} year={year} month={month} />
              <button type="submit" className="btn btn-secondary w-full sm:w-auto">Reopen bill</button>
            </form>
          ) : (
            <form action={sendClientBill}>
              <Hidden clientId={account.id} year={year} month={month} />
              <input type="hidden" name="delivery" value="manual" />
              <button type="submit" className="btn btn-secondary w-full sm:w-auto">Record that I sent this</button>
            </form>
          )}
        </div>
      ) : null}
      {billed && bill?.status === "sent" ? (
        <p className="text-sm text-muted">Reopening clears the sent record. The next bill uses the current price. A paid bill cannot be reopened.</p>
      ) : null}
      {billed && bill?.status !== "sent" && bill?.status !== "paid" && ready ? (
        <p className="text-sm text-muted">Record that you sent it when you deliver the bill yourself. TraKoRi will not email anyone.</p>
      ) : null}

      {billed && bill?.status !== "paid" && ready ? (
        <form action={markClientBillPaid} className="grid gap-3 border-t border-line pt-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <h3 className="text-base font-semibold">Record a payment</h3>
            <p className="mt-1 text-sm text-muted">The client pays you directly. Recording it here marks this period paid. A receipt is emailed when email is connected and a billing address is saved.</p>
          </div>
          <Hidden clientId={account.id} year={year} month={month} />
          <div>
            <label htmlFor={`paid-on-${account.id}`} className="label">Date received</label>
            <input id={`paid-on-${account.id}`} name="paid_on" type="date" required defaultValue={today} className="input" />
          </div>
          <div>
            <label htmlFor={`paid-method-${account.id}`} className="label">How it was paid</label>
            <select id={`paid-method-${account.id}`} name="paid_method" className="input" defaultValue={account.terms.payMethod}>
              <option value="check">Check</option>
              <option value="ach">Bank transfer</option>
              <option value="card">Card</option>
              <option value="cash">In person</option>
            </select>
          </div>
          <div className="sm:col-span-2">
            <label htmlFor={`paid-ref-${account.id}`} className="label">Reference</label>
            <input id={`paid-ref-${account.id}`} name="paid_reference" className="input" maxLength={80} placeholder="Check number or confirmation" autoComplete="off" />
          </div>
          <div className="sm:col-span-2">
            <button type="submit" className="btn btn-primary">Mark paid</button>
          </div>
        </form>
      ) : null}

      {bill?.status === "paid" && !bill.receipt_at && mailOn && receiptTo(account) ? (
        <form action={emailReceipt}>
          <Hidden clientId={account.id} year={year} month={month} />
          <button type="submit" className="btn btn-secondary">Email receipt to {receiptTo(account)}</button>
        </form>
      ) : null}
    </section>
  );
}

function receiptTo(account: BillAccount): string {
  if (account.terms.billToEmail) return account.terms.billToEmail;
  return account.bill?.sent_to.includes("@") ? account.bill.sent_to : "";
}

function Hidden({ clientId, year, month }: { clientId: string; year: number; month: number }) {
  return (
    <>
      <input type="hidden" name="client_id" value={clientId} />
      <input type="hidden" name="year" value={year} />
      <input type="hidden" name="month" value={month} />
    </>
  );
}

function periodNote(bill: StoredBill | null, billed: boolean): string {
  if (bill?.status === "paid") return "The payment is recorded. The amount stays as it was when the bill was closed.";
  if (bill?.status === "sent") return "This amount was saved when the bill was sent. A later price change does not rewrite it.";
  if (!billed) return "Choose a price above when this client should be billed.";
  return "This amount updates until you send the bill or record the payment.";
}

function statusText(bill: StoredBill | null): string {
  if (!bill || bill.status === "open") return "Not sent yet.";
  if (bill.status === "sent") {
    const when = dateTime(bill.sent_at);
    if (bill.sent_via === "email") return `Emailed to ${bill.sent_to}${when ? ` on ${when}` : ""}. Waiting for payment.`;
    return `Recorded as sent${bill.sent_to ? ` to ${bill.sent_to}` : ""}${when ? ` on ${when}` : ""}. TraKoRi did not email this one.`;
  }
  const how = bill.paid_method === "cash" ? "in person" : `by ${payLabel(bill.paid_method).toLowerCase()}`;
  const when = formatDay(bill.paid_on);
  const ref = bill.paid_reference ? ` Reference ${bill.paid_reference}.` : "";
  const who = bill.recorded_email ? ` Recorded by ${bill.recorded_email}.` : "";
  const receipt = bill.receipt_at ? ` Receipt emailed ${dateTime(bill.receipt_at)}.` : " No receipt was emailed.";
  return `Paid${when ? ` on ${when}` : ""} ${how}.${ref}${who}${receipt}`;
}
