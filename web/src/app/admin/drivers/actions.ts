"use server";

import { redirect } from "next/navigation";
import { requireAdmin } from "@/lib/dealer";
import { knownBrand } from "@/lib/driver-brands";
import { BUCKET, findPoolDriver, listPoolDrivers } from "@/lib/driver-pool";
import { createAdminClient } from "@/lib/supabase/admin";

const MAX_BYTES = 1024 * 1024 * 1024;

function safeName(name: string): string {
  const base = name.split(/[/\\]/).pop() || "driver.bin";
  const cleaned = base.replace(/[^A-Za-z0-9._-]/g, "_");
  const dot = cleaned.lastIndexOf(".");
  const ext = dot > 0 ? cleaned.slice(dot).slice(0, 8) : "";
  const stem = (dot > 0 ? cleaned.slice(0, dot) : cleaned).slice(0, 80 - ext.length);
  return `${stem || "driver"}${ext}`;
}

function fail(message: string): never {
  const why = message.replace(/\s+/g, " ").trim().slice(0, 220);
  redirect(`/admin/drivers?bad=1&why=${encodeURIComponent(why)}`);
}

export async function savePoolDriver(formData: FormData) {
  await requireAdmin();
  const brand = knownBrand(String(formData.get("brand") || ""));
  const file = formData.get("file");
  const label = String(formData.get("label") || "").trim().slice(0, 120);
  if (!brand || !(file instanceof File) || file.size < 1 || file.size > MAX_BYTES) {
    fail("Use an .exe, .msi, .zip, or .inf under 1 GB.");
  }
  const filename = safeName(file.name);
  if (![".exe", ".msi", ".zip", ".inf"].some((ext) => filename.toLowerCase().endsWith(ext))) {
    fail("Use an .exe, .msi, .zip, or .inf under 1 GB.");
  }
  const admin = createAdminClient();
  let previous = "";
  try {
    previous = findPoolDriver(await listPoolDrivers(), brand)?.storage_path ?? "";
  } catch {
    redirect("/admin/drivers?bad=table");
  }
  const path = `${brand}/${Date.now()}-${filename}`;
  const uploaded = await admin.storage.from(BUCKET).upload(path, file, {
    contentType: file.type || "application/octet-stream",
    upsert: false,
  });
  if (uploaded.error) {
    const message = uploaded.error.message || "The file was not stored.";
    console.error("driver pool upload failed:", message);
    if (/maximum allowed size|payload too large|entitytoolarge/i.test(message)) {
      fail("This file is larger than Supabase allows. Open Storage, then Settings, and raise Global file size limit. The free plan stops at 50 MB, and a printer driver is usually larger than that.");
    }
    fail(message);
  }
  const saved = await admin.from("driver_pool").upsert({
    brand,
    label: label || filename,
    filename,
    storage_path: path,
    bytes: file.size,
    updated_at: new Date().toISOString(),
  });
  if (saved.error) {
    await admin.storage.from(BUCKET).remove([path]);
    console.error("driver pool save failed:", saved.error.code, saved.error.message);
    if (saved.error.code === "42501") {
      fail("In the Supabase SQL editor, run: GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.driver_pool TO service_role;");
    }
    fail(saved.error.message || "The driver could not be saved.");
  }
  if (previous && previous !== path) await admin.storage.from(BUCKET).remove([previous]);
  redirect("/admin/drivers?saved=1");
}

export async function removePoolDriver(formData: FormData) {
  await requireAdmin();
  const brand = knownBrand(String(formData.get("brand") || ""));
  if (!brand) redirect("/admin/drivers?bad=1");
  const admin = createAdminClient();
  let row;
  try {
    row = findPoolDriver(await listPoolDrivers(), brand);
  } catch {
    redirect("/admin/drivers?bad=table");
  }
  if (!row) redirect("/admin/drivers");
  const removed = await admin.from("driver_pool").delete().eq("brand", row.brand);
  if (removed.error) redirect("/admin/drivers?bad=1");
  await admin.storage.from(BUCKET).remove([row.storage_path]);
  redirect("/admin/drivers?saved=1");
}
