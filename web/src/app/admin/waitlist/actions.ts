"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import { createAdminClient } from "@/lib/supabase/admin";

export async function deleteWaitlistEmail(emailId: string, _form: FormData): Promise<void> {
  await requireAdmin();
  if (!emailId) return;
  const { error } = await createAdminClient().from("coming_soon_emails").delete().eq("id", emailId);
  revalidatePath("/admin/waitlist");
  revalidatePath("/admin/site");
  redirect(error ? "/admin/waitlist?schema=0" : "/admin/waitlist?deleted=1");
}
