"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import {
  cleanDomain,
  createResendDomain,
  getResendDomain,
  resendAcceptsKey,
  resendKey,
  resendState,
  ResendError,
  verifyResendDomain,
} from "@/lib/resend";
import { createAdminClient } from "@/lib/supabase/admin";

function back(query: string): never {
  redirect(`/admin/resend?${query}`);
}

export async function connectResend(form: FormData): Promise<void> {
  await requireAdmin();
  if ((process.env.RESEND_API_KEY || "").trim()) back("resend=server");
  const pasted = String(form.get("api_key") ?? "").trim();
  const admin = createAdminClient();
  const { data: current, error } = await admin.from("resend_settings").select("api_key").eq("id", 1).maybeSingle();
  if (error) back("schema=0");
  const key = pasted || String(current?.api_key || "");
  if (!key.startsWith("re_")) back("resend=0");
  try {
    await resendAcceptsKey(key);
  } catch (err) {
    if (err instanceof ResendError) back("resend=0");
    throw err;
  }
  const { error: writeError } = current
    ? await admin.from("resend_settings").update({ api_key: key, updated_at: new Date().toISOString() }).eq("id", 1)
    : await admin.from("resend_settings").insert({ id: 1, api_key: key });
  if (writeError) back("schema=0");
  revalidatePath("/admin/resend");
  revalidatePath("/admin/settings");
  back("saved=1");
}

export async function disconnectResend(): Promise<void> {
  await requireAdmin();
  if ((process.env.RESEND_API_KEY || "").trim()) back("resend=server");
  const admin = createAdminClient();
  const { error } = await admin.from("resend_settings").update({
    api_key: "",
    updated_at: new Date().toISOString(),
  }).eq("id", 1);
  if (error) back("schema=0");
  revalidatePath("/admin/resend");
  back("off=1");
}

export async function saveManagedDomain(form: FormData): Promise<void> {
  await requireAdmin();
  const domain = cleanDomain(String(form.get("managed_domain") ?? ""));
  const local = String(form.get("managed_from") ?? "").trim().toLowerCase();
  if (!domain || !/^[a-z0-9][a-z0-9._-]{0,62}$/.test(local)) back("domain=0");
  const { key, schema } = await resendKey();
  if (!schema) back("schema=0");
  if (!key) back("resend=missing");
  const admin = createAdminClient();
  const state = await resendState();
  let domainId = state.managedDomainId;
  let status = state.managedStatus;
  let records = state.managedRecords;
  try {
    if (!domainId || state.managedDomain !== domain) {
      const created = await createResendDomain(domain);
      domainId = created.id;
      status = created.status === "verified" ? "verified" : "pending";
      records = created.records;
    }
  } catch (err) {
    if (err instanceof ResendError) back("domain=resend");
    throw err;
  }
  const { error } = await admin.from("resend_settings").update({
    managed_domain: domain,
    managed_from: local,
    managed_domain_id: domainId,
    managed_status: status,
    managed_records: records,
    updated_at: new Date().toISOString(),
  }).eq("id", 1);
  if (error) back("schema=0");
  revalidatePath("/admin/resend");
  back("domain_saved=1");
}

export async function checkManagedDomain(): Promise<void> {
  await requireAdmin();
  const state = await resendState();
  if (!state.managedDomainId) back("domain=0");
  try {
    await verifyResendDomain(state.managedDomainId);
    const latest = await getResendDomain(state.managedDomainId);
    const { error } = await createAdminClient().from("resend_settings").update({
      managed_status: latest.status,
      managed_records: latest.records,
      updated_at: new Date().toISOString(),
    }).eq("id", 1);
    if (error) back("schema=0");
    revalidatePath("/admin/resend");
    back(latest.status === "verified" ? "verified=1" : "checked=1");
  } catch (err) {
    if (err instanceof ResendError) back("domain=resend");
    throw err;
  }
}
