"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { createClient } from "@/lib/supabase/server";

function destination(form: FormData, failed: boolean): never {
  const params = new URLSearchParams();
  const clientId = String(form.get("client_id") ?? "");
  if (clientId) params.set("client", clientId);
  if (String(form.get("snoozed") ?? "") === "1") params.set("snoozed", "1");
  if (failed) params.set("saved", "0");
  const query = params.toString();
  redirect(query ? `/dashboard/alerts?${query}` : "/dashboard/alerts");
}

async function touch(form: FormData, patch: Record<string, string | null>) {
  const id = String(form.get("id") ?? "");
  if (!id) destination(form, true);
  const { dealer } = await requireDealer();
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("alerts")
    .update(patch)
    .eq("id", id)
    .eq("dealer_id", dealer.id)
    .is("closed_at", null)
    .select("id");
  if (error || !data?.length) {
    console.error("alert update failed", error);
    destination(form, true);
  }
  revalidatePath("/dashboard/alerts");
  destination(form, false);
}

export async function acknowledgeAlert(form: FormData) {
  await touch(form, { acknowledged_at: new Date().toISOString() });
}

export async function snoozeAlert(form: FormData) {
  await touch(form, { snoozed_until: new Date(Date.now() + 24 * 60 * 60_000).toISOString() });
}

export async function assignAlert(form: FormData) {
  const assigned = String(form.get("assigned_to") ?? "");
  await touch(form, { assigned_to: assigned || null });
}
