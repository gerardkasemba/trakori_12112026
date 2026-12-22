import "server-only";

import type { SupabaseClient } from "@supabase/supabase-js";
import { alertsForCopier, copierName, offlineAlert, type AlertKind, type DerivedAlert } from "@/lib/attention";
import { OFFLINE_AFTER_MS } from "@/lib/format";
import { billingDate, calendarDay, countsFrom, snapshotFrom, type Counts } from "@/lib/meters";
import { mailReady, sendEmail, sendSms, smsReady } from "@/lib/notify";
import { siteUrl } from "@/lib/env";
import type { CopierMonitor } from "@/lib/types";

type Admin = SupabaseClient;

export type FreshAlert = DerivedAlert & {
  id: string;
  clientName: string;
  dealerId: string;
};

type CopierRow = {
  id: string;
  host_id: string | null;
  brand: string;
  model: string;
  share_name: string;
  local_id: string;
  status: string;
  supplies: Record<string, number | null> | null;
  monitor: CopierMonitor | null;
  total_pages: number | null;
  black_pages: number | null;
  color_pages: number | null;
  last_seen_at: string | null;
};

function message(alert: FreshAlert): { subject: string; text: string } {
  const subject = `TraKoRi: ${alert.title}`;
  const text = `${alert.title}\n${alert.clientName}\n${alert.detail}\n\n${siteUrl()}/dashboard/alerts`;
  return { subject, text };
}

async function alreadySent(admin: Admin, alertId: string | null, fingerprint: string, channel: string, destination: string) {
  const query = admin.from("notification_sends").select("id").eq("channel", channel).eq("destination", destination);
  const { data } = alertId
    ? await query.eq("alert_id", alertId).maybeSingle()
    : await query.eq("fingerprint", fingerprint).is("alert_id", null).maybeSingle();
  return Boolean(data);
}

async function deliverOne(admin: Admin, alert: FreshAlert, channel: "email" | "sms", destination: string) {
  if (await alreadySent(admin, alert.id, alert.fingerprint, channel, destination)) return;
  const { subject, text } = message(alert);
  const ok = channel === "email" ? await sendEmail(destination, subject, text) : await sendSms(destination, `${subject}. ${alert.clientName}`);
  if (!ok) return;
  await admin.from("notification_sends").insert({
    dealer_id: alert.dealerId,
    alert_id: alert.id,
    fingerprint: alert.fingerprint,
    channel,
    destination,
  });
}

export async function deliverUnsent(admin: Admin, dealerId: string) {
  const { data: open } = await admin
    .from("alerts")
    .select("id, kind, title, detail, fingerprint, clients(business_name)")
    .eq("dealer_id", dealerId)
    .is("closed_at", null);
  const alerts: FreshAlert[] = [];
  for (const row of open ?? []) {
    const client = Array.isArray(row.clients) ? row.clients[0] : row.clients;
    alerts.push({
      id: row.id,
      kind: row.kind as AlertKind,
      fingerprint: row.fingerprint,
      title: row.title,
      detail: row.detail,
      urgency: 2,
      clientName: row.kind === "integration_drift" ? "Integration health" : (client?.business_name ?? "A client"),
      dealerId,
    });
  }
  const { data: routes } = await admin
    .from("notification_routes")
    .select("email, phone, kinds, daily_summary")
    .eq("dealer_id", dealerId);
  for (const alert of alerts) {
    for (const route of routes ?? []) {
      const kinds = (route.kinds ?? []) as AlertKind[];
      if (!kinds.includes(alert.kind)) continue;
      if (route.email && await mailReady() && !route.daily_summary) await deliverOne(admin, alert, "email", route.email);
      if (route.phone && smsReady()) await deliverOne(admin, alert, "sms", route.phone);
    }
  }
}

async function openAlerts(admin: Admin, clientId: string) {
  const { data } = await admin
    .from("alerts")
    .select("id, fingerprint, kind")
    .eq("client_id", clientId)
    .is("closed_at", null);
  return (data ?? []) as { id: string; fingerprint: string; kind: string }[];
}

/** Replace copier alerts with what this check-in still reports. Returns the newly opened ones. */
export async function syncCopierAlerts(
  admin: Admin,
  client: { id: string; dealer_id: string; business_name: string },
  copiers: CopierRow[],
): Promise<FreshAlert[]> {
  const wanted = new Map<string, DerivedAlert & { copierId: string; hostId: string | null }>();
  for (const copier of copiers) {
    const derived = alertsForCopier({
      id: copier.id,
      name: copierName(copier),
      status: copier.status,
      supplies: copier.supplies,
      alerts: copier.monitor?.alerts ?? [],
      codes: copier.monitor?.codes ?? [],
    });
    for (const alert of derived) {
      wanted.set(alert.fingerprint, { ...alert, copierId: copier.id, hostId: copier.host_id });
    }
  }

  const open = await openAlerts(admin, client.id);
  const openByFingerprint = new Map(open.map((row) => [row.fingerprint, row]));
  const stale = open.filter((row) => row.kind !== "offline" && row.kind !== "integration_drift" && !wanted.has(row.fingerprint)).map((row) => row.id);
  if (stale.length) {
    await admin.from("alerts").update({ closed_at: new Date().toISOString() }).in("id", stale);
  }

  const fresh: FreshAlert[] = [];
  const pending = [...wanted.values()].filter((alert) => !openByFingerprint.has(alert.fingerprint));
  if (pending.length) {
    const { data, error } = await admin
      .from("alerts")
      .insert(pending.map((alert) => ({
        dealer_id: client.dealer_id,
        client_id: client.id,
        copier_id: alert.copierId,
        host_id: alert.hostId,
        kind: alert.kind,
        fingerprint: alert.fingerprint,
        title: alert.title,
        detail: alert.detail,
        urgency: alert.urgency,
      })))
      .select("id, fingerprint");
    if (!error && data) {
      const byPrint = new Map(pending.map((alert) => [alert.fingerprint, alert]));
      for (const row of data) {
        const alert = byPrint.get(row.fingerprint);
        if (alert) fresh.push({ ...alert, id: row.id, clientName: client.business_name, dealerId: client.dealer_id });
      }
    } else if (error?.code === "23505") {
      for (const alert of pending) {
        const { data: one, error: oneError } = await admin
          .from("alerts")
          .insert({
            dealer_id: client.dealer_id,
            client_id: client.id,
            copier_id: alert.copierId,
            host_id: alert.hostId,
            kind: alert.kind,
            fingerprint: alert.fingerprint,
            title: alert.title,
            detail: alert.detail,
            urgency: alert.urgency,
          })
          .select("id")
          .single();
        if (oneError || !one) {
          if (oneError?.code !== "23505") console.error("alert insert failed", oneError);
          continue;
        }
        fresh.push({ ...alert, id: one.id, clientName: client.business_name, dealerId: client.dealer_id });
      }
    } else if (error) {
      console.error("alert insert failed", error);
    }
  }
  return fresh;
}

export async function syncAfterCheckIn(tokenHash: string) {
  const { createAdminClient } = await import("@/lib/supabase/admin");
  const admin = createAdminClient();
  const { data: tokenRow } = await admin.from("host_tokens").select("host_id").eq("token_hash", tokenHash).maybeSingle();
  if (!tokenRow) return;
  const { data: host } = await admin.from("hosts").select("id, client_id").eq("id", tokenRow.host_id).maybeSingle();
  if (!host) return;
  const { data: client } = await admin
    .from("clients")
    .select("id, dealer_id, business_name, status, billing_day")
    .eq("id", host.client_id)
    .maybeSingle();
  if (!client || client.status !== "active") return;
  const { data: copiers, error } = await admin
    .from("copiers")
    .select("id, host_id, brand, model, share_name, local_id, status, supplies, monitor, total_pages, black_pages, color_pages, last_seen_at")
    .eq("client_id", client.id);
  if (error) throw error;
  const rows = (copiers ?? []) as CopierRow[];
  await syncCopierAlerts(admin, client, rows);
  await deliverUnsent(admin, client.dealer_id);
  const today = calendarDay();
  if (Number(today.slice(8, 10)) === client.billing_day) {
    for (const copier of rows) await saveOneSnapshot(admin, client, copier, today);
  }
}

export async function syncOfflineHosts(admin: Admin) {
  const cutoff = Date.now() - OFFLINE_AFTER_MS;
  const { data: hosts } = await admin
    .from("hosts")
    .select("id, client_id, computer_name, last_seen_at")
    .is("revoked_at", null);
  const hostRows = hosts ?? [];
  if (!hostRows.length) return;
  const clientIds = [...new Set(hostRows.map((host) => host.client_id))];
  const { data: clients } = await admin.from("clients").select("id, dealer_id, business_name, status").in("id", clientIds);
  const clientById = new Map((clients ?? []).map((client) => [client.id, client]));
  const dealerIds = [...new Set((clients ?? []).map((client) => client.dealer_id))];
  const { data: dealers } = await admin.from("dealers").select("id, status").in("id", dealerIds);
  const activeDealers = new Set((dealers ?? []).filter((dealer) => dealer.status === "active").map((dealer) => dealer.id));

  const notifyDealers = new Set<string>();
  for (const host of hostRows) {
    const client = clientById.get(host.client_id);
    if (!client || client.status !== "active" || !activeDealers.has(client.dealer_id)) continue;
    const seen = host.last_seen_at ? Date.parse(host.last_seen_at) : 0;
    const offline = !seen || seen < cutoff;
    const fingerprint = `host:${host.id}:offline`;
    const { data: open } = await admin
      .from("alerts")
      .select("id")
      .eq("fingerprint", fingerprint)
      .is("closed_at", null)
      .maybeSingle();
    if (!offline) {
      if (open) await admin.from("alerts").update({ closed_at: new Date().toISOString() }).eq("id", open.id);
      continue;
    }
    notifyDealers.add(client.dealer_id);
    if (open) continue;
    const derived = offlineAlert(host.id, host.computer_name, host.last_seen_at);
    const { error } = await admin.from("alerts").insert({
      dealer_id: client.dealer_id,
      client_id: client.id,
      host_id: host.id,
      kind: derived.kind,
      fingerprint: derived.fingerprint,
      title: derived.title,
      detail: derived.detail,
      urgency: derived.urgency,
    });
    if (error && error.code !== "23505") console.error("offline alert failed", error);
  }
  for (const dealerId of notifyDealers) {
    await deliverUnsent(admin, dealerId);
  }
}

export async function sendDailySummaries(admin: Admin) {
  const today = calendarDay();
  const { data: routes } = await admin
    .from("notification_routes")
    .select("dealer_id, email, kinds")
    .eq("daily_summary", true)
    .neq("email", "");
  for (const route of routes ?? []) {
    if (!route.email || !(await mailReady())) continue;
    const fingerprint = `summary:${today}:${route.email.toLowerCase()}`;
    if (await alreadySent(admin, null, fingerprint, "email", route.email)) continue;
    const { data: alerts } = await admin
      .from("alerts")
      .select("title, kind")
      .eq("dealer_id", route.dealer_id)
      .is("closed_at", null)
      .in("kind", route.kinds ?? []);
    const lines = (alerts ?? []).map((alert) => `• ${alert.title}`);
    const text = lines.length
      ? `Open alerts:\n${lines.join("\n")}\n\n${siteUrl()}/dashboard/alerts`
      : `Nothing needs attention.\n\n${siteUrl()}/dashboard/alerts`;
    const ok = await sendEmail(route.email, "TraKoRi daily summary", text);
    if (!ok) continue;
    await admin.from("notification_sends").insert({
      dealer_id: route.dealer_id,
      fingerprint,
      channel: "email",
      destination: route.email,
    });
  }
}

function countsOf(copier: CopierRow): Counts & { last_seen_at: string | null } {
  const split = countsFrom({
    total_pages: copier.total_pages,
    black_pages: copier.black_pages,
    color_pages: copier.color_pages,
    meters: copier.monitor?.meters,
  });
  return { ...split, last_seen_at: copier.last_seen_at };
}

async function saveOneSnapshot(
  admin: Admin,
  client: { id: string; dealer_id: string },
  copier: CopierRow,
  periodDate: string,
) {
  const { data: existing } = await admin
    .from("meter_snapshots")
    .select("id, estimated")
    .eq("copier_id", copier.id)
    .eq("period_date", periodDate)
    .maybeSingle();
  if (existing && !existing.estimated) return;
  const { data: readings } = await admin
    .from("copier_readings")
    .select("read_at, total_pages, black_pages, color_pages, meters")
    .eq("copier_id", copier.id);
  const chosen = snapshotFrom(countsOf(copier), readings ?? [], periodDate);
  if (!chosen) return;
  const row = {
    dealer_id: client.dealer_id,
    client_id: client.id,
    copier_id: copier.id,
    period_date: periodDate,
    black_pages: chosen.counts.black,
    color_pages: chosen.counts.color,
    total_pages: chosen.counts.total,
    read_at: chosen.readAt,
    estimated: chosen.estimated,
  };
  if (existing) await admin.from("meter_snapshots").update(row).eq("id", existing.id);
  else await admin.from("meter_snapshots").insert(row);
}

export async function ensureDealerPeriod(dealerId: string, year: number, month: number) {
  const { createAdminClient } = await import("@/lib/supabase/admin");
  const admin = createAdminClient();
  const today = calendarDay();
  const { data: clients } = await admin
    .from("clients")
    .select("id, dealer_id, billing_day, status")
    .eq("dealer_id", dealerId)
    .eq("status", "active");
  for (const client of clients ?? []) {
    const periodDate = billingDate(year, month, client.billing_day ?? 1);
    if (periodDate > today) continue;
    const { data: copiers } = await admin
      .from("copiers")
      .select("id, host_id, brand, model, share_name, local_id, status, supplies, monitor, total_pages, black_pages, color_pages, last_seen_at")
      .eq("client_id", client.id);
    for (const copier of (copiers ?? []) as CopierRow[]) {
      await saveOneSnapshot(admin, client, copier, periodDate);
    }
  }
}

export async function saveBillingDay(admin: Admin, periodDate: string) {
  const day = Number(periodDate.slice(8, 10));
  const { data: clients } = await admin
    .from("clients")
    .select("id, dealer_id, billing_day, status")
    .eq("status", "active")
    .eq("billing_day", day);
  for (const client of clients ?? []) {
    const { data: dealer } = await admin.from("dealers").select("status").eq("id", client.dealer_id).maybeSingle();
    if (dealer?.status !== "active") continue;
    const { data: copiers } = await admin
      .from("copiers")
      .select("id, host_id, brand, model, share_name, local_id, status, supplies, monitor, total_pages, black_pages, color_pages, last_seen_at, client_id")
      .eq("client_id", client.id);
    for (const copier of (copiers ?? []) as (CopierRow & { client_id: string })[]) {
      await saveOneSnapshot(admin, client, copier, periodDate);
    }
  }
}

const COPIER_FIELDS = "id, host_id, brand, model, share_name, local_id, status, supplies, monitor, total_pages, black_pages, color_pages, last_seen_at";

/** Rebuild open alerts from the copiers and office PCs already stored. Does not send mail. */
export async function refreshDealerAlerts(dealerId: string) {
  const { createAdminClient } = await import("@/lib/supabase/admin");
  const admin = createAdminClient();
  const { data: clients, error } = await admin
    .from("clients")
    .select("id, dealer_id, business_name, status")
    .eq("dealer_id", dealerId)
    .eq("status", "active");
  if (error) throw error;
  const clientIds = (clients ?? []).map((client) => client.id);
  if (!clientIds.length) return;
  const { data: copiers, error: copierError } = await admin
    .from("copiers")
    .select(`${COPIER_FIELDS}, client_id`)
    .in("client_id", clientIds);
  if (copierError) throw copierError;
  const copiersByClient = new Map<string, CopierRow[]>();
  for (const copier of (copiers ?? []) as (CopierRow & { client_id: string })[]) {
    const list = copiersByClient.get(copier.client_id) ?? [];
    list.push(copier);
    copiersByClient.set(copier.client_id, list);
  }
  for (const client of clients ?? []) {
    await syncCopierAlerts(admin, client, copiersByClient.get(client.id) ?? []);
  }
  const cutoff = Date.now() - OFFLINE_AFTER_MS;
  const { data: hosts, error: hostError } = await admin
    .from("hosts")
    .select("id, client_id, computer_name, last_seen_at")
    .in("client_id", clientIds)
    .is("revoked_at", null);
  if (hostError) throw hostError;
  const clientById = new Map((clients ?? []).map((client) => [client.id, client]));
  const fingerprints = (hosts ?? []).map((host) => `host:${host.id}:offline`);
  const openByPrint = new Map<string, string>();
  if (fingerprints.length) {
    const { data: openRows, error: openError } = await admin
      .from("alerts")
      .select("id, fingerprint")
      .in("fingerprint", fingerprints)
      .is("closed_at", null);
    if (openError) throw openError;
    for (const row of openRows ?? []) openByPrint.set(row.fingerprint, row.id);
  }
  for (const host of hosts ?? []) {
    const client = clientById.get(host.client_id);
    if (!client) continue;
    const seen = host.last_seen_at ? Date.parse(host.last_seen_at) : 0;
    const offline = !seen || seen < cutoff;
    const fingerprint = `host:${host.id}:offline`;
    const openId = openByPrint.get(fingerprint);
    if (!offline) {
      if (openId) await admin.from("alerts").update({ closed_at: new Date().toISOString() }).eq("id", openId);
      continue;
    }
    if (openId) continue;
    const derived = offlineAlert(host.id, host.computer_name, host.last_seen_at);
    const { error: insertError } = await admin.from("alerts").insert({
      dealer_id: client.dealer_id,
      client_id: client.id,
      host_id: host.id,
      kind: derived.kind,
      fingerprint: derived.fingerprint,
      title: derived.title,
      detail: derived.detail,
      urgency: derived.urgency,
    });
    if (insertError && insertError.code !== "23505") throw insertError;
  }
}
