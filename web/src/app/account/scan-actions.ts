"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getSession } from "@/lib/dealer";
import { checkManagedFrom, checkOfficeDomain, removeOfficeDomain, saveFromDisplay, saveManagedFrom, startOfficeDomain, tenantFromOffice } from "@/lib/scan-send";

async function officeTenant() {
  const session = await getSession();
  if (!session) redirect("/office/login?next=/account");
  const tenant = await tenantFromOffice(session.userId);
  if (!tenant) redirect("/account?scan=0");
  return tenant;
}

export async function startScanDomain(form: FormData): Promise<void> {
  const tenant = await officeTenant();
  try {
    await startOfficeDomain(tenant, String(form.get("domain") ?? ""));
  } catch {
    redirect("/account?scan=0");
  }
  revalidatePath("/account");
  redirect("/account?scan=saved");
}

export async function checkScanDomain(): Promise<void> {
  const tenant = await officeTenant();
  try {
    await checkOfficeDomain(tenant);
  } catch {
    redirect("/account?scan=0");
  }
  revalidatePath("/account");
  redirect("/account?scan=checked");
}

export async function removeScanDomain(): Promise<void> {
  const tenant = await officeTenant();
  try {
    await removeOfficeDomain(tenant);
  } catch {
    redirect("/account?scan=0");
  }
  revalidatePath("/account");
  redirect("/account?scan=removed");
}

function scanFormQuery(form: FormData): string {
  const name = encodeURIComponent(String(form.get("managed_from") ?? ""));
  const display = encodeURIComponent(String(form.get("from_display") ?? ""));
  return `&name=${name}&display=${display}`;
}

export async function saveScanFrom(form: FormData): Promise<void> {
  const tenant = await officeTenant();
  try {
    const display = String(form.get("from_display") ?? "").trim();
    if (display) await saveFromDisplay(tenant, display);
    await saveManagedFrom(tenant, String(form.get("managed_from") ?? ""), display);
  } catch {
    redirect(`/account?scan=from0${scanFormQuery(form)}`);
  }
  revalidatePath("/account");
  redirect("/account?scan=from");
}

export async function saveScanName(form: FormData): Promise<void> {
  const tenant = await officeTenant();
  try {
    await saveFromDisplay(tenant, String(form.get("from_display") ?? ""));
  } catch {
    redirect("/account?scan=from0");
  }
  revalidatePath("/account");
  redirect("/account?scan=from");
}

export async function checkScanFrom(form: FormData): Promise<void> {
  const tenant = await officeTenant();
  let checked: { available: boolean; address: string };
  try {
    checked = await checkManagedFrom(tenant, String(form.get("managed_from") ?? ""));
  } catch {
    redirect(`/account?scan=from0${scanFormQuery(form)}`);
  }
  revalidatePath("/account");
  redirect(`/account?scan=${checked.available ? "free" : "taken"}&address=${encodeURIComponent(checked.address)}${scanFormQuery(form)}`);
}
