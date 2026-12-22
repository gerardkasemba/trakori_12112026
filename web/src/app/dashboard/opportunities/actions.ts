"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { canEditClients } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";

export async function saveOpportunity(form: FormData) {
  const { role } = await requireDealer();
  const clientId = String(form.get("client_id") ?? "");
  const copierId = String(form.get("copier_id") ?? "");
  const back = `/dashboard/opportunities?client=${encodeURIComponent(clientId)}`;
  if (!canEditClients(role) || !copierId) redirect(`${back}&saved=0`);
  const notes = String(form.get("notes") ?? "").replace(/\u0000/g, "").trim().slice(0, 2000);
  const supabase = await createClient();
  const { error } = await supabase
    .from("copiers")
    .update({ opportunity_contacted: form.get("contacted") === "1", opportunity_notes: notes })
    .eq("id", copierId)
    .eq("client_id", clientId);
  if (error) {
    console.error("opportunity was not saved", error.code);
    redirect(`${back}&saved=0`);
  }
  revalidatePath("/dashboard/opportunities");
  redirect(`${back}&saved=1`);
}
