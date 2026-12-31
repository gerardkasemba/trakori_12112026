"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import { cleanDownloadUrl, homepageOf } from "@/lib/site-home";
import { createAdminClient } from "@/lib/supabase/admin";

function back(query: string): never {
  redirect(`/admin/site?${query}`);
}

function refreshSite() {
  revalidatePath("/");
  revalidatePath("/field");
  revalidatePath("/admin/site");
}

export async function saveHomepage(form: FormData): Promise<void> {
  await requireAdmin();
  const homepage = homepageOf(String(form.get("homepage") ?? "office"));
  const { error } = await createAdminClient()
    .from("platform_settings")
    .update({ homepage, updated_at: new Date().toISOString() })
    .eq("id", 1);
  if (error) back("schema=0");
  refreshSite();
  back(homepage === "field" ? "home=field" : homepage === "coming" ? "home=coming" : "home=office");
}

export async function saveDownloads(form: FormData): Promise<void> {
  await requireAdmin();
  const officeWindows = cleanDownloadUrl(String(form.get("download_office_windows") ?? ""));
  const officeUnix = cleanDownloadUrl(String(form.get("download_office_unix") ?? ""));
  const fieldWindows = cleanDownloadUrl(String(form.get("download_field_windows") ?? ""));
  const fieldUnix = cleanDownloadUrl(String(form.get("download_field_unix") ?? ""));
  if (officeWindows == null || officeUnix == null || fieldWindows == null || fieldUnix == null) back("bad=1");
  const { error } = await createAdminClient()
    .from("platform_settings")
    .update({
      download_office_windows: officeWindows,
      download_office_unix: officeUnix,
      download_field_windows: fieldWindows,
      download_field_unix: fieldUnix,
      updated_at: new Date().toISOString(),
    })
    .eq("id", 1);
  if (error) back("schema=0");
  refreshSite();
  back("downloads=1");
}

export async function addFieldNotice(form: FormData): Promise<void> {
  await requireAdmin();
  const title = String(form.get("title") ?? "").trim().slice(0, 120);
  const body = String(form.get("body") ?? "").trim().slice(0, 2000);
  if (!title || !body) back("notice=bad");
  const { error } = await createAdminClient().from("field_notices").insert({ title, body, active: true });
  if (error) back("notices=0");
  refreshSite();
  back("notice=1");
}

export async function setFieldNoticeActive(noticeId: string, active: boolean, _form: FormData): Promise<void> {
  await requireAdmin();
  if (!noticeId) return;
  const { error } = await createAdminClient()
    .from("field_notices")
    .update({ active, updated_at: new Date().toISOString() })
    .eq("id", noticeId);
  if (error) back("notices=0");
  refreshSite();
  back(active ? "notice=on" : "notice=off");
}

export async function deleteFieldNotice(noticeId: string, _form: FormData): Promise<void> {
  await requireAdmin();
  if (!noticeId) return;
  const { error } = await createAdminClient().from("field_notices").delete().eq("id", noticeId);
  if (error) back("notices=0");
  refreshSite();
  back("notice=deleted");
}
