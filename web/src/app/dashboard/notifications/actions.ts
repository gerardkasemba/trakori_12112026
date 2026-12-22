"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { ALERT_KINDS, type AlertKind } from "@/lib/attention";
import { requireDealer } from "@/lib/dealer";
import { canManageTeam } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";

const KINDS = new Set<string>(ALERT_KINDS);

export async function addRoute(form: FormData) {
  const { dealer, role } = await requireDealer();
  if (!canManageTeam(role)) redirect("/dashboard/notifications");
  const email = String(form.get("email") ?? "").trim().toLowerCase();
  const phone = String(form.get("phone") ?? "").trim();
  const kinds = form.getAll("kinds").map(String).filter((kind) => KINDS.has(kind)) as AlertKind[];
  const daily = form.get("daily_summary") === "on";
  if (!email && !phone) redirect("/dashboard/notifications?bad=dest");
  if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) redirect("/dashboard/notifications?bad=email");
  if (!kinds.length) redirect("/dashboard/notifications?bad=kind");
  const supabase = await createClient();
  const { error } = await supabase.from("notification_routes").insert({
    dealer_id: dealer.id,
    email,
    phone,
    kinds,
    daily_summary: daily,
  });
  if (error) {
    console.error("notification route failed", error);
    redirect("/dashboard/notifications?bad=save");
  }
  revalidatePath("/dashboard/notifications");
  redirect("/dashboard/notifications?saved=1");
}

export async function removeRoute(form: FormData) {
  const { dealer, role } = await requireDealer();
  if (!canManageTeam(role)) redirect("/dashboard/notifications");
  const id = String(form.get("id") ?? "");
  const supabase = await createClient();
  await supabase.from("notification_routes").delete().eq("id", id).eq("dealer_id", dealer.id);
  revalidatePath("/dashboard/notifications");
}
