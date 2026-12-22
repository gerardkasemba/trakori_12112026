"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { canEditClients } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";

const ROLES = ["office", "copier", "billing", "other"] as const;
const TOPICS = ["toner", "alerts", "billing", "service"] as const;

function back(clientId: string, flag: string) {
  return `/dashboard/clients/${clientId}?contacts=${flag}`;
}

function clip(value: unknown, max: number): string {
  return String(value ?? "").replace(/\u0000/g, "").trim().slice(0, max);
}

export async function addContact(clientId: string, form: FormData) {
  const { dealer, role } = await requireDealer();
  if (!canEditClients(role) || dealer.status !== "active") redirect(back(clientId, "0"));
  const name = clip(form.get("name"), 120);
  const email = clip(form.get("email"), 254).toLowerCase();
  const phone = clip(form.get("phone"), 40);
  const contactRole = String(form.get("role") ?? "copier");
  if (!name || !ROLES.includes(contactRole as (typeof ROLES)[number])) redirect(back(clientId, "0"));
  if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) redirect(back(clientId, "0"));
  const hears = TOPICS.filter((topic) => form.get(`hear_${topic}`) === "1");
  const supabase = await createClient();
  const { count } = await supabase.from("client_contacts").select("id", { count: "exact", head: true }).eq("client_id", clientId);
  if ((count ?? 0) >= 12) redirect(back(clientId, "full"));
  const { error } = await supabase.from("client_contacts").insert({
    dealer_id: dealer.id,
    client_id: clientId,
    name,
    email,
    phone,
    role: contactRole,
    hears_about: hears,
  });
  if (error) {
    console.error("contact was not saved", error.code);
    redirect(back(clientId, "0"));
  }
  revalidatePath(`/dashboard/clients/${clientId}`);
  redirect(back(clientId, "1"));
}

export async function removeContact(clientId: string, form: FormData) {
  const { role } = await requireDealer();
  if (!canEditClients(role)) redirect(back(clientId, "0"));
  const id = String(form.get("id") ?? "");
  const supabase = await createClient();
  const { error } = await supabase.from("client_contacts").delete().eq("id", id).eq("client_id", clientId);
  if (error) redirect(back(clientId, "0"));
  revalidatePath(`/dashboard/clients/${clientId}`);
  redirect(back(clientId, "1"));
}
