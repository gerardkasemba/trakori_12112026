import { billStanding, hasBill, PAY_LABEL, PLAN_LABEL } from "@/lib/billing-terms";
import { billingSheet, type BillAccount } from "@/lib/billing-sheet";
import { toCsv } from "@/lib/csv";

export const dynamic = "force-dynamic";

const METER_HEADERS = ["Client", "Contract", "Copier", "Serial", "Period start", "Period end", "Black start", "Black end", "Black pages", "Color start", "Color end", "Color pages", "Total start", "Total end", "Total pages", "Estimated", "Note"];
const BILL_HEADERS = ["Plan", "Amount", "Status", "Sent to", "Paid on", "Pay method", "Bill to", "Recorded by"];

export async function GET(request: Request) {
  const url = new URL(request.url);
  const now = new Date();
  const year = Number(url.searchParams.get("year")) || now.getUTCFullYear();
  const month = Math.min(12, Math.max(1, Number(url.searchParams.get("month")) || now.getUTCMonth() + 1));
  const sheet = await billingSheet(year, month);
  if (sheet.forbidden) return new Response("Billing is for the account owner.", { status: 403 });
  const accounts = new Map(sheet.accounts.map((account) => [account.id, account]));
  const billed = new Set(sheet.lines.map((line) => line.clientId));
  const rows = [
    [...METER_HEADERS, ...BILL_HEADERS],
    ...sheet.lines.map((line) => [
      line.client,
      line.contract,
      line.copier,
      line.serial,
      line.periodStart,
      line.periodEnd,
      line.blackStart,
      line.blackEnd,
      line.blackUsed,
      line.colorStart,
      line.colorEnd,
      line.colorUsed,
      line.totalStart,
      line.totalEnd,
      line.totalUsed,
      line.estimated ? "yes" : line.waiting ? "" : "no",
      line.note,
      ...billingCells(accounts.get(line.clientId), year, month),
    ]),
    ...sheet.accounts.filter((account) => !billed.has(account.id)).map((account) => [
      account.name,
      account.contract,
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      "",
      ...billingCells(account, year, month),
    ]),
  ];
  return new Response(toCsv(rows), {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": `attachment; filename="trakori-meters-${year}-${String(month).padStart(2, "0")}.csv"`,
    },
  });
}

function billingCells(account: BillAccount | undefined, year: number, month: number): (string | number)[] {
  if (!account) return ["", "", "", "", "", "", "", ""];
  const standing = billStanding(account.terms, account.charge, account.bill);
  const active = hasBill(account.terms, year, month);
  return [
    active && account.terms.plan === "none" ? "Services" : PLAN_LABEL[account.terms.plan],
    standing.cents == null ? "" : (standing.cents / 100).toFixed(2),
    standing.label,
    account.bill?.sent_to ?? "",
    account.bill?.paid_on ?? "",
    active ? PAY_LABEL[account.terms.payMethod] : "",
    active ? account.terms.billToEmail : "",
    account.bill?.recorded_email ?? "",
  ];
}
