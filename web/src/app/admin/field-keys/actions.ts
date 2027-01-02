"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import { createAdminClient } from "@/lib/supabase/admin";

export async function revokeFieldKey(keyId: string, _form: FormData): Promise<void> {
  await requireAdmin();
  if (!keyId) return;
  const { error } = await createAdminClient()
    .from("field_keys")
    .update({ revoked_at: new Date().toISOString() })
    .eq("id", keyId)
    .is("revoked_at", null);
  revalidatePath("/admin/field-keys");
  redirect(error ? "/admin/field-keys?schema=0" : "/admin/field-keys?revoked=1");
}
