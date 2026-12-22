"use server";

import { revalidatePath } from "next/cache";
import { requireAdmin } from "@/lib/dealer";
import { createAdminClient } from "@/lib/supabase/admin";

const ALLOWED = new Set(["active", "suspended", "pending"]);

export async function setDealerStatus(dealerId: string, status: string, _form: FormData): Promise<void> {
  await requireAdmin();
  if (!ALLOWED.has(status)) return;
  const { error } = await createAdminClient()
    .from("dealers")
    .update({ status, approved_at: status === "active" ? new Date().toISOString() : null })
    .eq("id", dealerId);
  if (error) console.error("dealer status change failed", error);
  revalidatePath("/admin");
  revalidatePath("/admin/dealers");
}
