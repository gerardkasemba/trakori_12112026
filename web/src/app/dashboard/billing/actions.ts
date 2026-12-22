"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import {
  formatDay,
  hasBill,
  invoiceText,
  parseTerms,
  PAY_METHODS,
  payLabel,
  periodLabel,
  receiptText,
  termsFromForm,
  type PayMethod,
} from "@/lib/billing-terms";
import { billingSheet } from "@/lib/billing-sheet";
import { requireDealer } from "@/lib/dealer";
import { mailReady, sendEmail } from "@/lib/notify";
import { canBill } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";

function billingPath(form: FormData, extra: Record<string, string> = {}) {
  const params = new URLSearchParams();
  const year = Number(form.get("year"));
  const month = Number(form.get("month"));
  const clientId = String(form.get("client_id") ?? "");
  if (year >= 2000 && year <= 2100) params.set("year", String(year));
  if (month >= 1 && month <= 12) params.set("month", String(month));
  if (clientId) params.set("client", clientId);
  for (const [key, value] of Object.entries(extra)) params.set(key, value);
  return `/dashboard/billing?${params.toString()}`;
}

function periodOf(form: FormData): { year: number; month: number; clientId: string } | null {
  const year = Number(form.get("year"));
  const month = Number(form.get("month"));
  const clientId = String(form.get("client_id") ?? "");
  if (!clientId || year < 2000 || year > 2100 || month < 1 || month > 12) return null;
  return { year, month, clientId };
}

export async function setBillingDay(form: FormData) {
  const { role } = await requireDealer();
  if (!canBill(role)) redirect("/dashboard/billing");
  const clientId = String(form.get("client_id") ?? "");
  const day = Number(form.get("billing_day"));
  if (!clientId || !Number.isInteger(day) || day < 1 || day > 28) redirect(billingPath(form));
  const supabase = await createClient();
  await supabase.from("clients").update({ billing_day: day }).eq("id", clientId);
  revalidatePath("/dashboard/billing");
  revalidatePath(`/dashboard/clients/${clientId}`);
  redirect(billingPath(form));
}

export async function saveBillingTerms(form: FormData) {
  const { role } = await requireDealer();
  if (!canBill(role)) redirect("/dashboard/billing");
  const period = periodOf(form);
  if (!period) redirect("/dashboard/billing");
  const parsed = termsFromForm(form);
  if ("error" in parsed) redirect(billingPath(form, { terms: parsed.error }));
  const supabase = await createClient();
  const { data: current } = await supabase.from("clients").select("billing_terms").eq("id", period.clientId).maybeSingle();
  const kept = parseTerms(current?.billing_terms).services.filter(
    (service) => service.cadence === "once" && (service.periodYear !== period.year || service.periodMonth !== period.month),
  );
  const terms = { ...parsed.terms, services: [...parsed.terms.services, ...kept].slice(0, 40) };
  const { error } = await supabase.from("clients").update({ billing_terms: terms }).eq("id", period.clientId);
  if (error) {
    console.error("billing terms were not saved", error.code);
    redirect(billingPath(form, { bill: error.code === "42501" ? "owner" : "save" }));
  }
  revalidatePath("/dashboard/billing");
  revalidatePath(`/dashboard/clients/${period.clientId}`);
  redirect(billingPath(form, { saved: "1" }));
}

export async function sendClientBill(form: FormData) {
  const session = await requireDealer();
  if (!canBill(session.role)) redirect("/dashboard/billing");
  const period = periodOf(form);
  if (!period) redirect("/dashboard/billing");
  const loaded = await loadAccount(period.year, period.month, period.clientId);
  if (!loaded) redirect(billingPath(form, { bill: "save" }));
  const { account } = loaded;
  if (account.bill?.status === "paid") redirect(billingPath(form, { already: "paid" }));
  if (!hasBill(account.terms, period.year, period.month)) redirect(billingPath(form, { terms: "plan" }));

  const frozen = account.bill?.status === "sent";
  const cents = frozen ? account.bill?.amount_cents : account.charge.cents;
  const summary = frozen && account.bill?.summary ? account.bill.summary : account.charge.lines.join("\n");
  if (cents == null || (!frozen && !account.charge.ready)) redirect(billingPath(form, { amount: "0" }));

  const delivery = String(form.get("delivery") ?? "");
  const to = account.terms.billToEmail;
  let via: "email" | "manual" = "manual";
  let sentTo = to || account.terms.billToName || "Delivered outside TraKoRi";
  if (delivery === "email") {
    if (!to) redirect(billingPath(form, { email: "missing" }));
    if (!(await mailReady())) redirect(billingPath(form, { mail: "0" }));
    const sent = await sendEmail(
      to,
      oneLine(`Bill from ${session.dealer.company_name} for ${periodLabel(period.year, period.month)}`),
      invoiceText({
        company: session.dealer.company_name,
        client: account.name,
        period: periodLabel(period.year, period.month),
        lines: summary.split("\n").filter(Boolean),
        cents,
        payLabel: payLabel(account.terms.payMethod),
        billToName: account.terms.billToName,
        instructions: account.terms.instructions,
        meters: frozen ? [] : meterLines(loaded.lines),
      }),
    );
    if (!sent) redirect(billingPath(form, { email: "0" }));
    via = "email";
    sentTo = to;
  } else if (delivery !== "manual") {
    redirect(billingPath(form, { bill: "save" }));
  }

  const supabase = await createClient();
  const { error } = await supabase.from("client_bills").upsert(
    {
      dealer_id: session.dealer.id,
      client_id: account.id,
      period_year: period.year,
      period_month: period.month,
      amount_cents: cents,
      summary,
      status: "sent",
      sent_at: new Date().toISOString(),
      sent_to: sentTo,
      sent_via: via,
    },
    { onConflict: "client_id,period_year,period_month" },
  );
  if (error) {
    console.error("bill was not recorded", error.code);
    redirect(billingPath(form, { bill: error.code === "42501" ? "owner" : via === "email" ? "mailsave" : "save" }));
  }
  revalidatePath("/dashboard/billing");
  redirect(billingPath(form, { sent: via }));
}

export async function markClientBillPaid(form: FormData) {
  const session = await requireDealer();
  if (!canBill(session.role)) redirect("/dashboard/billing");
  const period = periodOf(form);
  if (!period) redirect("/dashboard/billing");
  const loaded = await loadAccount(period.year, period.month, period.clientId);
  if (!loaded) redirect(billingPath(form, { bill: "save" }));
  const { account } = loaded;
  if (account.bill?.status === "paid") redirect(billingPath(form, { already: "paid" }));
  if (!hasBill(account.terms, period.year, period.month)) redirect(billingPath(form, { terms: "plan" }));

  const frozen = account.bill?.status === "sent";
  const cents = frozen ? account.bill?.amount_cents : account.charge.cents;
  const summary = frozen && account.bill?.summary ? account.bill.summary : account.charge.lines.join("\n");
  if (cents == null || (!frozen && !account.charge.ready)) redirect(billingPath(form, { amount: "0" }));

  const method = String(form.get("paid_method") ?? "");
  if (!PAY_METHODS.includes(method as PayMethod)) redirect(billingPath(form, { terms: "pay" }));
  const paidOn = String(form.get("paid_on") ?? "");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(paidOn)) redirect(billingPath(form, { date: "0" }));
  const reference = String(form.get("paid_reference") ?? "").replace(/\s+/g, " ").trim().slice(0, 80);
  const recipient = account.terms.billToEmail || (account.bill?.sent_to.includes("@") ? account.bill.sent_to : "");

  const supabase = await createClient();
  const { error } = await supabase.from("client_bills").upsert(
    {
      dealer_id: session.dealer.id,
      client_id: account.id,
      period_year: period.year,
      period_month: period.month,
      amount_cents: cents,
      summary,
      status: "paid",
      paid_on: paidOn,
      paid_method: method,
      paid_reference: reference,
      recorded_email: session.email.slice(0, 254),
    },
    { onConflict: "client_id,period_year,period_month" },
  );
  if (error) {
    console.error("payment was not recorded", error.code);
    redirect(billingPath(form, { bill: error.code === "42501" ? "owner" : "save" }));
  }

  let receipt: "1" | "0" | "skip" = "skip";
  if (recipient && await mailReady()) {
    const sent = await sendEmail(
      recipient,
      oneLine(`Payment received, ${session.dealer.company_name}`),
      receiptText({
        company: session.dealer.company_name,
        client: account.name,
        period: periodLabel(period.year, period.month),
        cents,
        payLabel: payLabel(method),
        reference,
        paidOn: formatDay(paidOn),
        billToName: account.terms.billToName,
      }),
    );
    receipt = sent ? "1" : "0";
    if (sent) {
      await supabase
        .from("client_bills")
        .update({ receipt_at: new Date().toISOString() })
        .eq("client_id", account.id)
        .eq("period_year", period.year)
        .eq("period_month", period.month);
    }
  }
  revalidatePath("/dashboard/billing");
  redirect(billingPath(form, { paid: "1", receipt }));
}

export async function emailReceipt(form: FormData) {
  const session = await requireDealer();
  if (!canBill(session.role)) redirect("/dashboard/billing");
  const period = periodOf(form);
  if (!period) redirect("/dashboard/billing");
  const loaded = await loadAccount(period.year, period.month, period.clientId);
  if (!loaded || loaded.account.bill?.status !== "paid" || loaded.account.bill?.amount_cents == null) {
    redirect(billingPath(form, { bill: "save" }));
  }
  const { account } = loaded;
  const bill = account.bill;
  if (!bill || bill.receipt_at) redirect(billingPath(form, { paid: "1", receipt: "1" }));
  const recipient = account.terms.billToEmail || (bill.sent_to.includes("@") ? bill.sent_to : "");
  if (!recipient) redirect(billingPath(form, { email: "missing" }));
  if (!(await mailReady())) redirect(billingPath(form, { mail: "0" }));
  const sent = await sendEmail(
    recipient,
    oneLine(`Payment received, ${session.dealer.company_name}`),
    receiptText({
      company: session.dealer.company_name,
      client: account.name,
      period: periodLabel(period.year, period.month),
      cents: bill.amount_cents ?? 0,
      payLabel: payLabel(bill.paid_method),
      reference: bill.paid_reference,
      paidOn: formatDay(bill.paid_on),
      billToName: account.terms.billToName,
    }),
  );
  if (!sent) redirect(billingPath(form, { paid: "1", receipt: "0" }));
  const supabase = await createClient();
  await supabase
    .from("client_bills")
    .update({ receipt_at: new Date().toISOString() })
    .eq("client_id", account.id)
    .eq("period_year", period.year)
    .eq("period_month", period.month);
  revalidatePath("/dashboard/billing");
  redirect(billingPath(form, { paid: "1", receipt: "1" }));
}

export async function reopenClientBill(form: FormData) {
  const { role } = await requireDealer();
  if (!canBill(role)) redirect("/dashboard/billing");
  const period = periodOf(form);
  if (!period) redirect("/dashboard/billing");
  const loaded = await loadAccount(period.year, period.month, period.clientId);
  if (!loaded?.account.bill) redirect(billingPath(form));
  if (loaded.account.bill.status === "paid") redirect(billingPath(form, { already: "paid" }));
  if (loaded.account.bill.status !== "sent") redirect(billingPath(form));
  const supabase = await createClient();
  const { error } = await supabase
    .from("client_bills")
    .update({ status: "open", sent_at: null, sent_to: "", sent_via: "", amount_cents: null, summary: "" })
    .eq("client_id", period.clientId)
    .eq("period_year", period.year)
    .eq("period_month", period.month);
  if (error) {
    console.error("bill was not reopened", error.code);
    redirect(billingPath(form, { bill: "save" }));
  }
  revalidatePath("/dashboard/billing");
  redirect(billingPath(form, { reopen: "1" }));
}

async function loadAccount(year: number, month: number, clientId: string) {
  const sheet = await billingSheet(year, month);
  if (sheet.forbidden || sheet.error) return null;
  const account = sheet.accounts.find((item) => item.id === clientId);
  if (!account) return null;
  return { account, lines: sheet.lines.filter((line) => line.clientId === clientId) };
}

function meterLines(lines: { copier: string; blackUsed: number | null; colorUsed: number | null; totalUsed: number | null }[]): string[] {
  return lines.map((line) => {
    const parts = [
      line.blackUsed == null ? "" : `${line.blackUsed.toLocaleString("en-US")} black`,
      line.colorUsed == null ? "" : `${line.colorUsed.toLocaleString("en-US")} color`,
      line.totalUsed == null ? "" : `${line.totalUsed.toLocaleString("en-US")} total`,
    ].filter(Boolean);
    return parts.length ? `${line.copier}: ${parts.join(" · ")}` : "";
  }).filter(Boolean);
}

function oneLine(text: string): string {
  return text.replace(/\s+/g, " ").trim().slice(0, 160);
}
