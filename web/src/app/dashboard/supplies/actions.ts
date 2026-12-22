"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { canShip } from "@/lib/roles";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";

export async function setShipDays(form: FormData) {
  const { dealer, role } = await requireDealer();
  if (!canShip(role)) redirect("/dashboard/supplies");
  const days = Number(form.get("days"));
  if (!Number.isInteger(days) || days < 1 || days > 90) redirect("/dashboard/supplies?bad=1");
  await createAdminClient().from("dealers").update({ supply_ship_days: days }).eq("id", dealer.id);
  revalidatePath("/dashboard/supplies");
  redirect("/dashboard/supplies?saved=1");
}

export async function markShipped(form: FormData) {
  const { dealer, role, userId } = await requireDealer();
  if (!canShip(role)) redirect("/dashboard/supplies");
  const copierId = String(form.get("copier_id") ?? "");
  const clientId = String(form.get("client_id") ?? "");
  const supplyKey = String(form.get("supply_key") ?? "");
  const color = String(form.get("color") ?? "");
  const level = form.get("level");
  const supabase = await createClient();
  const { error } = await supabase.from("supply_shipments").insert({
    dealer_id: dealer.id,
    client_id: clientId,
    copier_id: copierId,
    supply_key: supplyKey,
    color_label: color,
    level_at_ship: level === "" || level == null ? null : Number(level),
    shipped_by: userId,
  });
  if (error) console.error("shipment insert failed", error);
  revalidatePath("/dashboard/supplies");
  redirect(clientId ? `/dashboard/supplies?client=${encodeURIComponent(clientId)}` : "/dashboard/supplies");
}
