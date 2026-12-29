import "server-only";

import { createHash, randomBytes } from "node:crypto";
import { bearerToken, hashHostToken } from "@/lib/codes";
import { siteUrl } from "@/lib/env";
import {
  asRecords,
  cleanDomain,
  cleanFromDisplay,
  cleanManagedFrom,
  createResendDomain,
  createResendSendingKey,
  managedFromTakenBy,
  officeManagedLocal,
  deleteResendDomain,
  getResendDomain,
  getResendEmail,
  listResendEmails,
  resendState,
  sendResendEmail,
  verifyResendDomain,
  type DnsRecord,
  type DomainStatus,
} from "@/lib/resend";
import { createAdminClient } from "@/lib/supabase/admin";

export const LINK_AFTER = 15 * 1024 * 1024;
export const MAX_SCAN_BYTES = 80 * 1024 * 1024;
const LINK_HOURS = 72;
const BUCKET = "scan-links";

export type TenantKind = "client" | "office" | "pc";

export type ScanTenant = {
  kind: TenantKind;
  id: string;
  displayName: string;
  replyTo: string;
};

export type SenderView = {
  sendMode: "native" | "managed";
  domain: string;
  domainStatus: DomainStatus;
  dnsRecords: DnsRecord[];
  fromAddress: string;
  fromDisplay: string;
  replyTo: string;
  pendingDomain: string;
  pendingStatus: DomainStatus;
  pendingRecords: DnsRecord[];
  managedAddress: string;
  managedFrom: string;
  managedDomain: string;
  defaultManagedFrom: string;
  ready: boolean;
};

type SenderRow = {
  id: string;
  tenant_kind: TenantKind;
  tenant_id: string;
  display_name: string;
  reply_to: string;
  send_mode: "native" | "managed";
  domain: string;
  resend_domain_id: string;
  domain_status: DomainStatus;
  dns_records: unknown;
  from_address: string;
  managed_from?: string;
  pending_domain: string;
  pending_domain_id: string;
  pending_status: DomainStatus;
  pending_records: unknown;
  smtp_key?: string;
  smtp_key_id?: string;
};

export type OfficeSmtp = {
  host: string;
  port: string;
  security: string;
  user: string;
  password: string;
  reply: string;
};

function hashToken(token: string): string {
  return createHash("sha256").update(token).digest("hex");
}

function safeName(filename: string): string {
  const cleaned = filename.replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^_+|_+$/g, "");
  return (cleaned || "scan.pdf").slice(0, 180);
}

export async function tenantFromHost(request: { headers: Headers }, body: Record<string, unknown> | null): Promise<ScanTenant | null> {
  const admin = createAdminClient();
  const token = bearerToken(request.headers.get("authorization"));
  if (token) {
    const { data: tokenRow } = await admin.from("host_tokens").select("host_id").eq("token_hash", hashHostToken(token)).maybeSingle();
    if (!tokenRow?.host_id) return null;
    const { data: host } = await admin.from("hosts").select("client_id, revoked_at").eq("id", tokenRow.host_id).maybeSingle();
    if (!host || host.revoked_at) return null;
    const { data: client } = await admin.from("clients").select("id, business_name, email").eq("id", host.client_id).maybeSingle();
    if (!client) return null;
    return { kind: "client", id: String(client.id), displayName: String(client.business_name || "Office"), replyTo: String(client.email || "") };
  }
  const licenseId = String(body?.license_id || "").trim();
  const pcHash = String(body?.pc_hash || "").trim().toLowerCase();
  if (licenseId && /^[0-9a-f]{64}$/.test(pcHash)) {
    const { data: activation } = await admin
      .from("license_activations")
      .select("license_id")
      .eq("license_id", licenseId)
      .eq("pc_hash", pcHash)
      .is("moved_away_at", null)
      .maybeSingle();
    if (!activation) return null;
    const { data: license } = await admin.from("licenses").select("office_id, company_name, status").eq("id", licenseId).maybeSingle();
    if (!license || license.status === "revoked") return null;
    const { data: office } = await admin.from("office_accounts").select("id, company_name, email").eq("id", license.office_id).maybeSingle();
    if (!office) return null;
    return { kind: "office", id: String(office.id), displayName: String(office.company_name || license.company_name || "Office"), replyTo: String(office.email || "") };
  }
  if (/^[0-9a-f]{64}$/.test(pcHash)) {
    const full = await admin.from("trials").select("pc_hash, email, company_name").eq("pc_hash", pcHash).maybeSingle();
    const trial = full.error && /company_name|column|schema cache/i.test(full.error.message)
      ? (await admin.from("trials").select("pc_hash, email").eq("pc_hash", pcHash).maybeSingle()).data
      : full.data;
    if (!trial) return null;
    const company = "company_name" in trial ? String(trial.company_name || "").trim() : "";
    return { kind: "pc", id: pcHash, displayName: company || "Office", replyTo: String(trial.email || "") };
  }
  return null;
}

export async function tenantFromOffice(userId: string): Promise<ScanTenant | null> {
  const { data: office } = await createAdminClient()
    .from("office_accounts")
    .select("id, company_name, email")
    .eq("user_id", userId)
    .maybeSingle();
  if (!office) return null;
  return { kind: "office", id: String(office.id), displayName: String(office.company_name || "Office"), replyTo: String(office.email || "") };
}

function preferredDisplay(stored: string, tenantName: string): string {
  const have = String(stored || "").trim();
  const fallback = String(tenantName || "").trim() || "Office";
  if (!have || have === "Office") return fallback;
  return have;
}

async function loadSender(tenant: ScanTenant): Promise<SenderRow> {
  const admin = createAdminClient();
  const { data } = await admin
    .from("scan_senders")
    .select("*")
    .eq("tenant_kind", tenant.kind)
    .eq("tenant_id", tenant.id)
    .maybeSingle();
  let row = data as SenderRow | null;
  if (!row) {
    const inserted = await admin.from("scan_senders").insert({
      tenant_kind: tenant.kind,
      tenant_id: tenant.id,
      display_name: tenant.displayName,
      reply_to: tenant.replyTo,
      send_mode: "managed",
    }).select("*").single();
    if (inserted.error || !inserted.data) throw new Error("The office sending record could not be saved.");
    row = inserted.data as SenderRow;
  }
  const display = preferredDisplay(row.display_name, tenant.displayName);
  if (display !== row.display_name) {
    await admin.from("scan_senders").update({ display_name: display }).eq("id", row.id);
    row.display_name = display;
  }
  return row;
}

function officeManagedAddress(row: SenderRow, state: { managedFrom: string; managedDomain: string }): string {
  return `${officeManagedLocal(row, state.managedFrom, state.managedDomain)}@${state.managedDomain}`;
}

async function loadSenderRows(): Promise<SenderRow[]> {
  const admin = createAdminClient();
  const full = await admin.from("scan_senders").select("*");
  if (!full.error) return (full.data || []) as SenderRow[];
  throw new Error("That TraKoRi address could not be checked.");
}

async function managedFromTaken(tenant: ScanTenant, local: string, state: { managedFrom: string; managedDomain: string }): Promise<boolean> {
  const row = await loadSender(tenant);
  const rows = await loadSenderRows();
  return managedFromTakenBy(rows, row.id, local, state.managedFrom, state.managedDomain);
}

export async function checkManagedFrom(tenant: ScanTenant, raw: string): Promise<{ available: boolean; address: string; message: string }> {
  const state = await resendState();
  if (!state.ready) throw new Error("TraKoRi has not set up Resend yet.");
  const local = cleanManagedFrom(raw, state.managedDomain);
  if (!local) throw new Error("Enter only the name before @, using letters, numbers, dots, or hyphens, such as frontdesk.");
  const address = `${local}@${state.managedDomain}`;
  if (await managedFromTaken(tenant, local, state)) {
    return { available: false, address, message: `Another office already uses ${address}. Choose a different name.` };
  }
  return { available: true, address, message: `${address} is available.` };
}

export async function officeSmtp(tenant: ScanTenant): Promise<OfficeSmtp> {
  const [row, view, state] = await Promise.all([loadSender(tenant), senderView(tenant), resendState()]);
  if (!state.ready) throw new Error("TraKoRi has not set up Resend yet.");
  let password = String(row.smtp_key || "").trim();
  if (!password) {
    const probe = await createAdminClient().from("scan_senders").select("smtp_key").eq("id", row.id).maybeSingle();
    if (probe.error && /smtp_key|column|schema cache/i.test(probe.error.message)) {
      throw new Error("The office SMTP key could not be saved. Run the scan SMTP migration, then try again.");
    }
    password = String(probe.data?.smtp_key || "").trim();
  }
  if (!password) {
    const domainId = view.sendMode === "native" ? String(row.resend_domain_id || "") : String(state.managedDomainId || "");
    const created = await createResendSendingKey(`scan-${tenant.kind}-${tenant.id}`, domainId);
    const saved = await createAdminClient().from("scan_senders").update({
      smtp_key: created.token,
      smtp_key_id: created.id,
    }).eq("id", row.id);
    if (saved.error) {
      throw new Error(/smtp_key|column|schema cache/i.test(saved.error.message)
        ? "The office SMTP key could not be saved. Run the scan SMTP migration, then try again."
        : "The office SMTP key could not be saved.");
    }
    password = created.token;
  }
  return {
    host: "smtp.resend.com",
    port: "587",
    security: "STARTTLS",
    user: "resend",
    password,
    reply: view.fromAddress || view.managedAddress,
  };
}

export async function senderView(tenant: ScanTenant): Promise<SenderView> {
  const [row, state] = await Promise.all([loadSender(tenant), resendState()]);
  const native = row.send_mode === "native" && row.domain_status === "verified" && row.domain;
  const managedAddress = officeManagedAddress(row, state);
  return {
    sendMode: native ? "native" : "managed",
    domain: row.domain,
    domainStatus: row.domain_status,
    dnsRecords: asRecords(row.dns_records),
    fromAddress: native ? (row.from_address || `scans@${row.domain}`) : managedAddress,
    fromDisplay: preferredDisplay(row.display_name, tenant.displayName),
    replyTo: row.reply_to || tenant.replyTo,
    pendingDomain: row.pending_domain,
    pendingStatus: row.pending_status,
    pendingRecords: asRecords(row.pending_records),
    managedAddress,
    managedFrom: officeManagedLocal(row, state.managedFrom, state.managedDomain),
    managedDomain: state.managedDomain,
    defaultManagedFrom: state.managedFrom,
    ready: state.ready,
  };
}

export async function saveFromDisplay(tenant: ScanTenant, raw: string): Promise<SenderView> {
  const name = cleanFromDisplay(raw);
  if (!name) throw new Error("Enter the name recipients should see, such as the office name.");
  const row = await loadSender(tenant);
  const saved = await createAdminClient().from("scan_senders").update({
    display_name: name,
    reply_to: tenant.replyTo || row.reply_to,
    updated_at: new Date().toISOString(),
  }).eq("id", row.id);
  if (saved.error) throw new Error("That From name could not be saved.");
  return senderView(tenant);
}

export async function saveManagedFrom(tenant: ScanTenant, raw: string, display = ""): Promise<SenderView> {
  const state = await resendState();
  if (!state.ready) throw new Error("TraKoRi has not set up Resend yet.");
  const local = cleanManagedFrom(raw, state.managedDomain);
  if (!local) throw new Error("Enter only the name before @, using letters, numbers, dots, or hyphens, such as frontdesk.");
  const row = await loadSender(tenant);
  const chosen = local === state.managedFrom ? "" : local;
  const admin = createAdminClient();
  if (chosen && await managedFromTaken(tenant, local, state)) {
    throw new Error(`Another office already uses ${local}@${state.managedDomain}. Choose a different name.`);
  }
  const fromName = display ? cleanFromDisplay(display) : "";
  if (display && !fromName) throw new Error("Enter the name recipients should see, such as the office name.");
  const saved = await admin.from("scan_senders").update({
    managed_from: chosen,
    ...(fromName ? { display_name: fromName } : {}),
    reply_to: tenant.replyTo || row.reply_to,
    updated_at: new Date().toISOString(),
  }).eq("id", row.id);
  if (saved.error && /managed_from|column|schema cache/i.test(saved.error.message)) {
    const fallback = await admin.from("scan_senders").update({
      from_address: chosen ? `${local}@${state.managedDomain}` : "",
      ...(fromName ? { display_name: fromName } : {}),
      reply_to: tenant.replyTo || row.reply_to,
      updated_at: new Date().toISOString(),
    }).eq("id", row.id);
    if (fallback.error) throw new Error("That TraKoRi address could not be saved.");
    return senderView(tenant);
  }
  if (saved.error) {
    if (/duplicate|unique/i.test(saved.error.message)) {
      throw new Error("Another office already uses that TraKoRi address. Choose a different name.");
    }
    throw new Error("That TraKoRi address could not be saved.");
  }
  return senderView(tenant);
}

export async function startOfficeDomain(tenant: ScanTenant, rawDomain: string): Promise<SenderView> {
  const domain = cleanDomain(rawDomain);
  if (!domain) throw new Error("Enter a domain such as smithdental.com.");
  const state = await resendState();
  if (!state.ready) throw new Error("TraKoRi has not set up Resend yet.");
  if (domain === state.managedDomain) throw new Error("That domain is the TraKoRi sending domain. Enter the office domain.");
  const row = await loadSender(tenant);
  if (row.domain === domain && row.domain_status === "verified") return senderView(tenant);
  if (row.pending_domain_id && row.pending_domain !== domain) await deleteResendDomain(row.pending_domain_id);
  if (row.resend_domain_id && row.domain !== domain && row.send_mode !== "native") await deleteResendDomain(row.resend_domain_id);
  const created = row.pending_domain === domain && row.pending_domain_id
    ? await getResendDomain(row.pending_domain_id)
    : row.domain === domain && row.resend_domain_id
      ? await getResendDomain(row.resend_domain_id)
      : await createResendDomain(domain);
  const admin = createAdminClient();
  if (row.send_mode === "native" && row.domain && row.domain !== domain) {
    await admin.from("scan_senders").update({
      pending_domain: domain,
      pending_domain_id: created.id,
      pending_status: created.status === "verified" ? "verified" : "pending",
      pending_records: created.records,
      reply_to: tenant.replyTo || row.reply_to,
      updated_at: new Date().toISOString(),
    }).eq("id", row.id);
  } else {
    await admin.from("scan_senders").update({
      domain,
      resend_domain_id: created.id,
      domain_status: created.status === "verified" ? "verified" : "pending",
      dns_records: created.records,
      send_mode: created.status === "verified" ? "native" : "managed",
      from_address: created.status === "verified" ? `scans@${domain}` : "",
      verified_at: created.status === "verified" ? new Date().toISOString() : null,
      pending_domain: "",
      pending_domain_id: "",
      pending_status: "not_started",
      pending_records: [],
      reply_to: tenant.replyTo || row.reply_to,
      updated_at: new Date().toISOString(),
    }).eq("id", row.id);
  }
  if (created.status === "verified") return senderView(tenant);
  return checkOfficeDomain(tenant);
}

export async function checkOfficeDomain(tenant: ScanTenant): Promise<SenderView> {
  const row = await loadSender(tenant);
  const domainId = row.pending_domain_id || row.resend_domain_id;
  if (!domainId) return senderView(tenant);
  await verifyResendDomain(domainId);
  const latest = await getResendDomain(domainId);
  const admin = createAdminClient();
  if (row.pending_domain_id) {
    if (latest.status === "verified") {
      if (row.resend_domain_id && row.resend_domain_id !== latest.id) await deleteResendDomain(row.resend_domain_id);
      await admin.from("scan_senders").update({
        domain: row.pending_domain,
        resend_domain_id: latest.id,
        domain_status: "verified",
        dns_records: latest.records,
        send_mode: "native",
        from_address: `scans@${row.pending_domain}`,
        verified_at: new Date().toISOString(),
        pending_domain: "",
        pending_domain_id: "",
        pending_status: "not_started",
        pending_records: [],
        updated_at: new Date().toISOString(),
      }).eq("id", row.id);
    } else {
      await admin.from("scan_senders").update({
        pending_status: latest.status === "failed" ? "failed" : "pending",
        pending_records: latest.records,
        updated_at: new Date().toISOString(),
      }).eq("id", row.id);
    }
  } else if (latest.status === "verified") {
    await admin.from("scan_senders").update({
      domain_status: "verified",
      dns_records: latest.records,
      send_mode: "native",
      from_address: `scans@${row.domain}`,
      verified_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    }).eq("id", row.id);
  } else {
    await admin.from("scan_senders").update({
      domain_status: latest.status === "failed" ? "failed" : "pending",
      dns_records: latest.records,
      send_mode: "managed",
      updated_at: new Date().toISOString(),
    }).eq("id", row.id);
  }
  return senderView(tenant);
}

export async function removeOfficeDomain(tenant: ScanTenant): Promise<SenderView> {
  const row = await loadSender(tenant);
  if (row.pending_domain_id) await deleteResendDomain(row.pending_domain_id);
  if (row.resend_domain_id) await deleteResendDomain(row.resend_domain_id);
  await createAdminClient().from("scan_senders").update({
    send_mode: "managed",
    domain: "",
    resend_domain_id: "",
    domain_status: "not_started",
    dns_records: [],
    from_address: "",
    verified_at: null,
    pending_domain: "",
    pending_domain_id: "",
    pending_status: "not_started",
    pending_records: [],
    updated_at: new Date().toISOString(),
  }).eq("id", row.id);
  return senderView(tenant);
}

export async function beginScanDelivery(tenant: ScanTenant, filename: string, bytes: number, recipients: string[]): Promise<{ id: string; uploadUrl: string; token: string }> {
  if (!recipients.length) throw new Error("The scan has no recipient.");
  if (bytes < 1 || bytes > MAX_SCAN_BYTES) throw new Error("That scan is larger than 80 MB.");
  const admin = createAdminClient();
  const path = `${tenant.kind}/${tenant.id}/${crypto.randomUUID()}-${safeName(filename)}`;
  const inserted = await admin.from("scan_deliveries").insert({
    tenant_kind: tenant.kind,
    tenant_id: tenant.id,
    filename: safeName(filename),
    bytes,
    recipients: recipients.join(", "),
    storage_path: path,
    status: "pending",
  }).select("id").single();
  if (inserted.error || !inserted.data) throw new Error("The scan could not be queued.");
  const signed = await admin.storage.from(BUCKET).createSignedUploadUrl(path);
  if (signed.error || !signed.data?.signedUrl) throw new Error("The scan store is not ready. Run the Resend migration, then try again.");
  return { id: String(inserted.data.id), uploadUrl: signed.data.signedUrl, token: signed.data.token };
}

export async function finishScanDelivery(tenant: ScanTenant, deliveryId: string): Promise<{ status: string; link: boolean; event: string }> {
  const admin = createAdminClient();
  const { data: delivery } = await admin.from("scan_deliveries").select("*").eq("id", deliveryId).maybeSingle();
  if (!delivery || delivery.tenant_kind !== tenant.kind || delivery.tenant_id !== tenant.id) {
    throw new Error("That scan delivery was not found.");
  }
  const downloaded = await admin.storage.from(BUCKET).download(delivery.storage_path);
  if (downloaded.error || !downloaded.data) throw new Error("The scan file did not arrive.");
  const bytes = Buffer.from(await downloaded.data.arrayBuffer());
  if (bytes.length !== delivery.bytes && delivery.bytes > 0 && Math.abs(bytes.length - delivery.bytes) > 16) {
    throw new Error("The scan file did not arrive complete.");
  }
  const view = await senderView(tenant);
  if (!view.ready) throw new Error("TraKoRi has not set up Resend yet.");
  const recipients = String(delivery.recipients).split(",").map((item) => item.trim()).filter(Boolean);
  const from = `${view.fromDisplay} <${view.fromAddress}>`;
  const useLink = bytes.length > LINK_AFTER;
  let text = `${view.fromDisplay} sent you a scan.`;
  const attachments = useLink ? undefined : [{ filename: delivery.filename, content: bytes.toString("base64") }];
  let linkPath = "";
  if (useLink) {
    const token = randomBytes(24).toString("base64url");
    const expires = new Date(Date.now() + LINK_HOURS * 60 * 60 * 1000).toISOString();
    await admin.from("scan_links").insert({
      token_hash: hashToken(token),
      storage_path: delivery.storage_path,
      filename: delivery.filename,
      expires_at: expires,
    });
    linkPath = delivery.storage_path;
    text = `${view.fromDisplay} sent you a scan. It is too large to attach. Download it here for ${LINK_HOURS} hours:\n${siteUrl()}/api/scan-file/${token}`;
  }
  const emailId = await sendResendEmail({
    from,
    to: recipients,
    subject: `Scan from ${view.fromDisplay}`,
    text,
    replyTo: view.replyTo || undefined,
    attachments,
  });
  await admin.from("scan_mail_audit").insert({
    tenant_kind: tenant.kind,
    tenant_id: tenant.id,
    recipients: recipients.join(", "),
    bytes: bytes.length,
    send_mode: view.sendMode,
    from_address: view.fromAddress,
    status: "sent",
  });
  const stored = await admin.from("scan_deliveries").update({
    status: "sent",
    error_message: "",
    resend_id: emailId,
    last_event: "sent",
  }).eq("id", deliveryId);
  if (stored.error) {
    await admin.from("scan_deliveries").update({ status: "sent", error_message: "" }).eq("id", deliveryId);
  }
  if (!useLink) await admin.storage.from(BUCKET).remove([delivery.storage_path]);
  else if (!linkPath) await admin.storage.from(BUCKET).remove([delivery.storage_path]);
  return { status: "sent", link: useLink, event: "sent" };
}

function recipientsOf(value: string): string[] {
  return value.split(",").map((item) => item.trim().toLowerCase()).filter((item) => item.includes("@"));
}

function sameRecipients(left: string, right: string): boolean {
  const a = recipientsOf(left).sort().join(",");
  const b = recipientsOf(right).sort().join(",");
  return Boolean(a) && a === b;
}

async function rememberEvent(deliveryId: string, resendId: string, event: string): Promise<void> {
  const patch: Record<string, string> = { last_event: event };
  if (resendId) patch.resend_id = resendId;
  const saved = await createAdminClient().from("scan_deliveries").update(patch).eq("id", deliveryId);
  if (saved.error && resendId) {
    await createAdminClient().from("scan_deliveries").update({ last_event: event }).eq("id", deliveryId);
  }
}

async function matchListedEmail(delivery: { recipients: string; created_at: string }, displayName: string): Promise<{ id: string; event: string } | null> {
  const wanted = new Set(recipientsOf(String(delivery.recipients || "")));
  if (!wanted.size) return null;
  const subject = `Scan from ${displayName}`;
  const stamp = new Date(delivery.created_at).getTime();
  let listed: Awaited<ReturnType<typeof listResendEmails>> = [];
  try {
    listed = await listResendEmails();
  } catch {
    return null;
  }
  let best: { id: string; event: string; gap: number } | null = null;
  for (const email of listed) {
    if (email.subject !== subject) continue;
    if (!email.to.some((item) => wanted.has(item))) continue;
    const gap = Math.abs(new Date(email.createdAt).getTime() - stamp);
    if (!Number.isFinite(gap) || gap > 30 * 60 * 1000) continue;
    if (!best || gap < best.gap) best = { id: email.id, event: email.lastEvent || "sent", gap };
  }
  return best;
}

export async function readScanMailEvents(
  tenant: ScanTenant,
  items: { delivery_id?: string; filename?: string; recipients?: string }[],
): Promise<{ delivery_id: string; filename: string; event: string }[]> {
  const admin = createAdminClient();
  const view = await senderView(tenant);
  const found: { delivery_id: string; filename: string; event: string }[] = [];
  for (const item of items.slice(0, 12)) {
    const deliveryId = String(item.delivery_id || "").trim();
    const filename = safeName(String(item.filename || ""));
    const recipients = String(item.recipients || "");
    let delivery = null as Record<string, unknown> | null;
    if (deliveryId) {
      const loaded = await admin.from("scan_deliveries").select("*").eq("id", deliveryId).maybeSingle();
      delivery = loaded.data;
    }
    if (!delivery && filename) {
      const listed = await admin
        .from("scan_deliveries")
        .select("*")
        .eq("tenant_kind", tenant.kind)
        .eq("tenant_id", tenant.id)
        .eq("filename", filename)
        .order("created_at", { ascending: false })
        .limit(8);
      delivery = (listed.data || []).find((row) => !recipients || sameRecipients(String(row.recipients || ""), recipients)) || listed.data?.[0] || null;
    }
    if (!delivery || delivery.tenant_kind !== tenant.kind || delivery.tenant_id !== tenant.id) continue;
    let resendId = String(delivery.resend_id || "");
    let event = String(delivery.last_event || (delivery.status === "sent" ? "sent" : String(delivery.status || "")));
    if (!resendId) {
      const matched = await matchListedEmail(
        { recipients: String(delivery.recipients || ""), created_at: String(delivery.created_at || "") },
        view.fromDisplay,
      );
      if (matched) {
        resendId = matched.id;
        event = matched.event || event;
        await rememberEvent(String(delivery.id), resendId, event);
      }
    }
    if (resendId) {
      try {
        const email = await getResendEmail(resendId);
        if (email?.lastEvent) {
          event = email.lastEvent;
          await rememberEvent(String(delivery.id), resendId, event);
        }
      } catch {
        // Keep the last known event when Resend cannot be reached.
      }
    }
    found.push({
      delivery_id: String(delivery.id),
      filename: String(delivery.filename || filename),
      event: event || "sent",
    });
  }
  return found;
}

export async function readScanLink(token: string): Promise<{ filename: string; bytes: Buffer } | null> {
  if (!token || token.length > 80) return null;
  const admin = createAdminClient();
  const { data } = await admin.from("scan_links").select("storage_path, filename, expires_at").eq("token_hash", hashToken(token)).maybeSingle();
  if (!data) return null;
  if (new Date(data.expires_at).getTime() < Date.now()) {
    await admin.storage.from(BUCKET).remove([data.storage_path]);
    await admin.from("scan_links").delete().eq("token_hash", hashToken(token));
    return null;
  }
  const downloaded = await admin.storage.from(BUCKET).download(data.storage_path);
  if (downloaded.error || !downloaded.data) return null;
  return { filename: data.filename, bytes: Buffer.from(await downloaded.data.arrayBuffer()) };
}
