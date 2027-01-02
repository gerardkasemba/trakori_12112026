"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import { cleanFieldEmail, cleanRevokeReason, issueFieldKey, revokeFieldLicense } from "@/lib/field-keys";

export type GenerateState = { message?: string; key?: string; email?: string };

/** Give a technician a new key. It goes back to this page once and is never stored. */
export async function generateFieldKey(_prev: GenerateState, form: FormData): Promise<GenerateState> {
  const session = await requireAdmin();
  const typed = String(form.get("email") ?? "").trim().slice(0, 120);
  const email = cleanFieldEmail(typed);
  if (!email) return { message: "Enter the technician's email address.", email: typed };
  const issued = await issueFieldKey(email, session.email);
  if (issued === "active") {
    return { message: `${email} already has a working license, so they can sign in with their email. A new key is for after you revoke it.`, email };
  }
  if (issued === "missing") {
    return { message: "Run supabase/migrations/20270102000100_field_licenses.sql in the Supabase SQL editor, then try again.", email };
  }
  if (issued === "bad") return { message: "That key could not be saved. Try again.", email };
  revalidatePath("/admin/field-keys");
  return { key: issued.key, email };
}

export async function revokeFieldKey(keyId: string, form: FormData): Promise<void> {
  const session = await requireAdmin();
  const reason = cleanRevokeReason(form.get("reason"));
  if (!keyId || !reason) redirect("/admin/field-keys?reason=0");
  const result = await revokeFieldLicense(keyId, reason, session.email);
  revalidatePath("/admin/field-keys");
  if (result === "missing") redirect("/admin/field-keys?schema=0");
  redirect(result === "ok" ? "/admin/field-keys?revoked=1" : "/admin/field-keys?revoked=0");
}
