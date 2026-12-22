"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { createClient } from "@/lib/supabase/server";

const STATUSES = ["open", "scheduled", "done"] as const;

function ticketPath(clientId: string, extra: Record<string, string> = {}) {
  const params = new URLSearchParams();
  if (clientId) params.set("client", clientId);
  for (const [key, value] of Object.entries(extra)) params.set(key, value);
  const query = params.toString();
  return query ? `/dashboard/tickets?${query}` : "/dashboard/tickets";
}

function clip(value: unknown, max: number): string {
  return String(value ?? "").replace(/\u0000/g, "").trim().slice(0, max);
}

function uuid(value: unknown): string | null {
  const text = String(value ?? "").trim();
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(text) ? text : null;
}

export async function createTicket(form: FormData) {
  const session = await requireDealer();
  if (session.dealer.status !== "active") redirect("/dashboard/tickets?saved=0");
  const clientId = uuid(form.get("client_id"));
  const copierId = uuid(form.get("copier_id"));
  const alertId = uuid(form.get("alert_id"));
  const problem = clip(form.get("problem"), 1000);
  if (!clientId || !problem) redirect("/dashboard/tickets?saved=0");
  const assigned = uuid(form.get("assigned_to"));
  const supabase = await createClient();
  const { data: client } = await supabase.from("clients").select("id, dealer_id").eq("id", clientId).maybeSingle();
  if (!client || client.dealer_id !== session.dealer.id) redirect("/dashboard/tickets?saved=0");

  let total: number | null = null;
  let black: number | null = null;
  let color: number | null = null;
  const alerts: string[] = [];
  if (copierId) {
    const { data: copier } = await supabase
      .from("copiers")
      .select("id, client_id, total_pages, black_pages, color_pages, monitor")
      .eq("id", copierId)
      .maybeSingle();
    if (!copier || copier.client_id !== clientId) redirect(ticketPath(clientId, { saved: "0" }));
    total = typeof copier.total_pages === "number" ? copier.total_pages : null;
    black = typeof copier.black_pages === "number" ? copier.black_pages : null;
    color = typeof copier.color_pages === "number" ? copier.color_pages : null;
    const rows = copier.monitor && typeof copier.monitor === "object" && Array.isArray((copier.monitor as { alerts?: unknown }).alerts)
      ? ((copier.monitor as { alerts: { text?: string }[] }).alerts)
      : [];
    for (const row of rows) {
      const text = clip(row?.text, 200);
      if (text && !alerts.includes(text)) alerts.push(text);
    }
  }
  if (alertId) {
    const { data: alert } = await supabase.from("alerts").select("id, client_id, title, detail").eq("id", alertId).maybeSingle();
    if (alert && alert.client_id === clientId) {
      const line = [clip(alert.title, 200), clip(alert.detail, 400)].filter(Boolean).join(", ");
      if (line && !alerts.includes(line)) alerts.unshift(line);
    }
  }

  const { error } = await supabase.from("service_tickets").insert({
    dealer_id: session.dealer.id,
    client_id: clientId,
    copier_id: copierId,
    alert_id: alertId,
    problem,
    assigned_to: assigned,
    notes: clip(form.get("notes"), 4000),
    total_pages: total,
    black_pages: black,
    color_pages: color,
    alerts_at_open: alerts.slice(0, 20),
    opened_by: session.email.slice(0, 254),
  });
  if (error) {
    console.error("ticket was not opened", error.code);
    redirect(ticketPath(clientId, { saved: "0" }));
  }
  revalidatePath("/dashboard/tickets");
  if (copierId) revalidatePath(`/dashboard/clients/${clientId}/copiers/${copierId}`);
  redirect(ticketPath(clientId, { saved: "1" }));
}

export async function updateTicket(form: FormData) {
  const session = await requireDealer();
  if (session.dealer.status !== "active") redirect("/dashboard/tickets?saved=0");
  const id = uuid(form.get("id"));
  const clientId = uuid(form.get("client_id")) ?? "";
  const status = String(form.get("status") ?? "");
  if (!id || !STATUSES.includes(status as (typeof STATUSES)[number])) redirect(ticketPath(clientId, { saved: "0" }));
  const scheduled = String(form.get("scheduled_on") ?? "");
  const scheduledOn = /^\d{4}-\d{2}-\d{2}$/.test(scheduled) ? scheduled : null;
  const supabase = await createClient();
  const { error } = await supabase
    .from("service_tickets")
    .update({
      status,
      assigned_to: uuid(form.get("assigned_to")),
      notes: clip(form.get("notes"), 4000),
      scheduled_on: status === "scheduled" ? scheduledOn : null,
    })
    .eq("id", id)
    .eq("dealer_id", session.dealer.id);
  if (error) {
    console.error("ticket was not saved", error.code);
    redirect(ticketPath(clientId, { saved: "0" }));
  }
  revalidatePath("/dashboard/tickets");
  redirect(ticketPath(clientId, { saved: "1" }));
}
