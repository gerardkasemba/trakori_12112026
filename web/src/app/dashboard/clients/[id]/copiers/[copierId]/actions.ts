"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { canEditClients } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";

export async function saveCopierNotes(clientId: string, copierId: string, form: FormData) {
  const { role } = await requireDealer();
  const back = `/dashboard/clients/${clientId}/copiers/${copierId}`;
  if (!canEditClients(role)) redirect(`${back}?notes=0`);
  const installed = String(form.get("installed_on") ?? "");
  const supabase = await createClient();
  const { error } = await supabase
    .from("copiers")
    .update({
      location: String(form.get("location") ?? "").replace(/\u0000/g, "").trim().slice(0, 120),
      asset_tag: String(form.get("asset_tag") ?? "").replace(/\u0000/g, "").trim().slice(0, 40),
      installed_on: /^\d{4}-\d{2}-\d{2}$/.test(installed) ? installed : null,
      dealer_notes: String(form.get("dealer_notes") ?? "").replace(/\u0000/g, "").trim().slice(0, 2000),
    })
    .eq("id", copierId)
    .eq("client_id", clientId);
  if (error) {
    console.error("copier notes were not saved", error.code);
    redirect(`${back}?notes=0`);
  }
  revalidatePath(back);
  redirect(`${back}?notes=1`);
}
