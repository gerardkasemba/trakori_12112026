import "server-only";

import type { SupabaseClient } from "@supabase/supabase-js";
import {
  driftFingerprint,
  driftTitle,
  familyOf,
  firmwareKey,
  type Capability,
} from "@/lib/integration-health";
import { deliverUnsent } from "@/lib/ops";

type Admin = SupabaseClient;

export type HealthCheckIn = {
  family: string;
  firmware: string;
  capability: string;
  result: "pass" | "fail" | "skip";
  detail: string;
  device_ref: string;
  ran_at: number;
};

const CAPABILITIES = new Set(["address_read", "address_write", "smtp_read", "smtp_write"]);

async function profileId(admin: Admin, family: string, firmware: string): Promise<string | null> {
  const { data: existing } = await admin
    .from("firmware_profiles")
    .select("id")
    .eq("family", family)
    .eq("firmware_version", firmware)
    .maybeSingle();
  if (existing?.id) return existing.id as string;
  const { data, error } = await admin
    .from("firmware_profiles")
    .insert({ family, firmware_version: firmware, status: "good" })
    .select("id")
    .single();
  if (error?.code === "23505") {
    const { data: again } = await admin
      .from("firmware_profiles")
      .select("id")
      .eq("family", family)
      .eq("firmware_version", firmware)
      .maybeSingle();
    return (again?.id as string | undefined) ?? null;
  }
  if (error || !data) {
    console.error("firmware profile failed", error);
    return null;
  }
  return data.id as string;
}

async function dealersFor(admin: Admin, family: string, firmware: string): Promise<string[]> {
  const { data } = await admin.from("copiers").select("brand, model, monitor, client_id");
  const clientIds = new Set<string>();
  for (const row of data ?? []) {
    const monitor = row.monitor && typeof row.monitor === "object" ? (row.monitor as { firmware?: string }) : {};
    if (familyOf(String(row.brand ?? ""), String(row.model ?? "")) !== family) continue;
    if (firmwareKey(String(monitor.firmware ?? "")) !== firmware) continue;
    if (row.client_id) clientIds.add(String(row.client_id));
  }
  if (!clientIds.size) return [];
  const { data: clients } = await admin.from("clients").select("id, dealer_id, status").in("id", [...clientIds]);
  return [...new Set((clients ?? []).filter((client) => client.status === "active").map((client) => String(client.dealer_id)))];
}

async function openDriftAlert(admin: Admin, dealerId: string, family: string, firmware: string, capability: string, detail: string) {
  const fingerprint = driftFingerprint(dealerId, family, firmware, capability);
  const { data: open } = await admin.from("alerts").select("id").eq("fingerprint", fingerprint).is("closed_at", null).maybeSingle();
  if (open) return;
  const { error } = await admin.from("alerts").insert({
    dealer_id: dealerId,
    client_id: null,
    kind: "integration_drift",
    fingerprint,
    title: driftTitle(family, firmware, capability),
    detail: detail.slice(0, 400),
    urgency: 1,
  });
  if (error && error.code !== "23505") console.error("drift alert failed", error);
}

async function closeDriftAlert(admin: Admin, dealerId: string, family: string, firmware: string, capability: string) {
  await admin
    .from("alerts")
    .update({ closed_at: new Date().toISOString() })
    .eq("fingerprint", driftFingerprint(dealerId, family, firmware, capability))
    .is("closed_at", null);
}

async function refreshProfile(admin: Admin, profile: string) {
  const { data: open } = await admin.from("drift_incidents").select("id").eq("profile_id", profile).neq("state", "resolved").limit(1);
  await admin
    .from("firmware_profiles")
    .update({ status: open?.length ? "drifting" : "good", updated_at: new Date().toISOString() })
    .eq("id", profile);
}

export async function recordHealthChecks(admin: Admin, hostId: string | null, checks: HealthCheckIn[], officePc = "") {
  const dealers = new Set<string>();
  for (const check of checks) {
    const family = check.family.trim().toLowerCase().slice(0, 40);
    const firmware = firmwareKey(check.firmware);
    const capability = check.capability.trim();
    if (!family || !CAPABILITIES.has(capability)) continue;
    if (check.result !== "pass" && check.result !== "fail" && check.result !== "skip") continue;
    const profile = await profileId(admin, family, firmware);
    if (!profile) continue;
    const ranAt = check.ran_at > 1_262_304_000 ? new Date(check.ran_at * 1000).toISOString() : new Date().toISOString();
    const { error } = await admin.from("health_checks").insert({
      profile_id: profile,
      capability,
      host_id: hostId,
      office_pc: officePc.slice(0, 64),
      device_ref: check.device_ref.slice(0, 120),
      result: check.result,
      detail: check.detail.slice(0, 400),
      ran_at: ranAt,
    });
    if (error) {
      console.error("health check failed", error);
      continue;
    }
    if (check.result === "skip") continue;
    const affected = await dealersFor(admin, family, firmware);
    if (check.result === "fail") {
      const { data: incident } = await admin
        .from("drift_incidents")
        .select("id")
        .eq("profile_id", profile)
        .eq("capability", capability)
        .neq("state", "resolved")
        .maybeSingle();
      if (!incident) {
        await admin.from("drift_incidents").insert({
          profile_id: profile,
          capability,
          state: "open",
          detail: check.detail.slice(0, 400),
        });
      }
      for (const dealerId of affected) {
        await openDriftAlert(admin, dealerId, family, firmware, capability, check.detail);
        dealers.add(dealerId);
      }
    } else {
      await admin
        .from("drift_incidents")
        .update({ state: "resolved" })
        .eq("profile_id", profile)
        .eq("capability", capability)
        .neq("state", "resolved");
      for (const dealerId of affected) {
        await closeDriftAlert(admin, dealerId, family, firmware, capability);
      }
    }
    await refreshProfile(admin, profile);
  }
  for (const dealerId of dealers) await deliverUnsent(admin, dealerId);
}

export type { Capability };
