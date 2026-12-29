"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import { createAdminClient } from "@/lib/supabase/admin";

export async function deleteFieldFeedback(feedbackId: string, _form: FormData): Promise<void> {
  await requireAdmin();
  if (!feedbackId) return;
  const { error } = await createAdminClient().from("field_feedback").delete().eq("id", feedbackId);
  revalidatePath("/admin/feedback");
  revalidatePath("/admin");
  redirect(error ? "/admin/feedback?schema=0" : "/admin/feedback?deleted=1");
}
