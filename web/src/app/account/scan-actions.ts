"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { getSession } from "@/lib/dealer";
import { checkOfficeDomain, removeOfficeDomain, startOfficeDomain, tenantFromOffice } from "@/lib/scan-send";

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
