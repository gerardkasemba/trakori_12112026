"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { issueAccessCode } from "@/lib/access-codes";
import { requireDealer } from "@/lib/dealer";
import { canEditClients } from "@/lib/roles";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { clientSchema, fieldErrors, formObject, type FieldErrors } from "@/lib/validation";

export type ClientFormState = {
  errors?: FieldErrors;
  message?: string;
  values?: Record<string, unknown>;
  created?: { id: string; name: string; code: string; expiresAt: string };
};

export type CodeState = { message?: string; code?: string; expiresAt?: string };

const NOT_ACTIVE = "Your dealer account is waiting for approval. You can add clients once it is approved.";

/** The client, if this dealer can see it. Row Level Security does the checking. */
async function ownClient(clientId: string) {
  const supabase = await createClient();
  const { data } = await supabase.from("clients").select("id, business_name, dealer_id").eq("id", clientId).maybeSingle();
  return data as { id: string; business_name: string; dealer_id: string } | null;
}

export async function createClientAction(_prev: ClientFormState, form: FormData): Promise<ClientFormState> {
  const { dealer, role } = await requireDealer();
  const values = formObject(form);
  if (!canEditClients(role)) return { message: "Technicians work alerts and service. They cannot add clients.", values };
  if (dealer.status !== "active") return { message: NOT_ACTIVE, values };

  const parsed = clientSchema.safeParse(values);
  if (!parsed.success) return { errors: fieldErrors(parsed.error), values };

  const supabase = await createClient();
  const { data, error } = await supabase
    .from("clients")
    .insert({ ...parsed.data, dealer_id: dealer.id })
    .select("id, business_name")
    .single();
  if (error || !data) {
    console.error("client insert failed", error);
    return { message: "The client was not saved. Try again.", values };
  }

  try {
    const { code, expiresAt } = await issueAccessCode(data.id);
    revalidatePath("/dashboard");
    return { created: { id: data.id, name: data.business_name, code, expiresAt } };
  } catch (err) {
    console.error(err);
    return {
      message: "The client was saved, but its access code was not. Open the client and choose New access code.",
      values,
    };
  }
}

export async function updateClientAction(clientId: string, _prev: ClientFormState, form: FormData): Promise<ClientFormState> {
  const { dealer, role } = await requireDealer();
  const values = formObject(form);
  if (!canEditClients(role)) return { message: "Technicians work alerts and service. They cannot edit clients.", values };
  if (dealer.status !== "active") return { message: NOT_ACTIVE, values };

  const parsed = clientSchema.safeParse(values);
  if (!parsed.success) return { errors: fieldErrors(parsed.error), values };

  const supabase = await createClient();
  const { data, error } = await supabase.from("clients").update(parsed.data).eq("id", clientId).select("id");
  if (error || !data?.length) {
    return { message: "The changes were not saved. Try again.", values };
  }
  revalidatePath(`/dashboard/clients/${clientId}`);
  redirect(`/dashboard/clients/${clientId}?saved=1`);
}

export async function newAccessCodeAction(clientId: string, _prev: CodeState, _form: FormData): Promise<CodeState> {
  const { dealer, role } = await requireDealer();
  if (role !== "owner") return { message: "Only the account owner can make a new access code." };
  if (dealer.status !== "active") return { message: NOT_ACTIVE };
  const client = await ownClient(clientId);
  if (!client) return { message: "That client is not in your account." };
  try {
    const { code, expiresAt } = await issueAccessCode(client.id);
    revalidatePath(`/dashboard/clients/${clientId}`);
    return { code, expiresAt };
  } catch (err) {
    console.error(err);
    return { message: "A new code could not be made. Try again." };
  }
}

export async function disconnectHostAction(clientId: string, _form: FormData): Promise<void> {
  const { dealer, role } = await requireDealer();
  if (role !== "owner") redirect(`/dashboard/clients/${clientId}?owner=1`);
  const client = await ownClient(clientId);
  if (!client || dealer.status !== "active") redirect("/dashboard");
  const { error } = await createAdminClient()
    .from("hosts")
    .update({ revoked_at: new Date().toISOString(), revoked_reason: "dealer" })
    .eq("client_id", client.id)
    .is("revoked_at", null);
  if (error) console.error("disconnect failed", error);
  revalidatePath(`/dashboard/clients/${clientId}`);
  redirect(`/dashboard/clients/${clientId}?disconnected=1`);
}

export async function deleteClientAction(clientId: string, form: FormData): Promise<void> {
  const { role } = await requireDealer();
  if (role !== "owner") redirect(`/dashboard/clients/${clientId}/edit?owner=1`);
  const client = await ownClient(clientId);
  if (!client) redirect("/dashboard");
  if (String(form.get("confirm_name") ?? "").trim() !== client.business_name) {
    redirect(`/dashboard/clients/${clientId}/edit?delete=mismatch`);
  }
  const supabase = await createClient();
  const { error } = await supabase.from("clients").delete().eq("id", client.id);
  if (error) {
    console.error("client delete failed", error);
    redirect(`/dashboard/clients/${clientId}/edit?delete=failed`);
  }
  revalidatePath("/dashboard");
  redirect("/dashboard?deleted=1");
}
