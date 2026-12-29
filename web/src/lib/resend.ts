import "server-only";

import { createAdminClient } from "@/lib/supabase/admin";

export type DomainStatus = "not_started" | "pending" | "verified" | "failed";

export type DnsRecord = {
  record: string;
  name: string;
  type: string;
  value: string;
  ttl: string;
  priority?: number;
  status: string;
};

export type ResendState = {
  ready: boolean;
  source: "" | "server" | "admin";
  schema: boolean;
  managedDomain: string;
  managedFrom: string;
  managedAddress: string;
  managedStatus: DomainStatus;
  managedRecords: DnsRecord[];
  managedDomainId: string;
};

type Stored = {
  api_key: string;
  managed_domain: string;
  managed_from: string;
  managed_domain_id: string;
  managed_status: DomainStatus;
  managed_records: DnsRecord[];
};

const DEFAULT_DOMAIN = "relay.trakori.com";
const DEFAULT_FROM = "scan";

function asStatus(value: unknown): DomainStatus {
  const text = String(value || "");
  if (text === "verified") return "verified";
  if (text === "failed" || text === "temporary_failure") return "failed";
  if (text === "pending" || text === "partially_verified") return "pending";
  return "not_started";
}

export function asRecords(value: unknown): DnsRecord[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => {
    const row = item && typeof item === "object" ? item as Record<string, unknown> : {};
    return {
      record: String(row.record || ""),
      name: String(row.name || ""),
      type: String(row.type || ""),
      value: String(row.value || "").replace(/^"|"$/g, ""),
      ttl: String(row.ttl || "Auto"),
      priority: typeof row.priority === "number" ? row.priority : undefined,
      status: String(row.status || ""),
    };
  }).filter((row) => row.name && row.type && row.value);
}

export function cleanDomain(raw: string): string {
  const text = raw.trim().toLowerCase().replace(/^@/, "").replace(/\.$/, "");
  if (!/^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$/.test(text)) return "";
  return text;
}

const RESERVED_FROM = new Set(["postmaster", "abuse", "noreply", "no-reply", "mailer-daemon", "hostmaster", "webmaster"]);

export function cleanFromDisplay(raw: string): string {
  const text = String(raw || "").replace(/[\r\n<>"]+/g, " ").replace(/\s+/g, " ").trim();
  if (text.length < 2 || text.length > 80) return "";
  return text;
}

export function cleanManagedFrom(raw: string, domain = ""): string {
  const text = raw.trim().toLowerCase();
  if (!text || text.includes("@")) return "";
  if (!/^[a-z0-9][a-z0-9._-]{0,62}$/.test(text)) return "";
  if (text.endsWith(".") || text.endsWith("-") || text.includes("..")) return "";
  if (RESERVED_FROM.has(text)) return "";
  return text;
}

export function officeManagedLocal(
  row: { managed_from?: string; from_address?: string },
  fallback: string,
  domain: string,
): string {
  const stored = cleanManagedFrom(String(row.managed_from || ""), "");
  if (stored) return stored;
  const address = String(row.from_address || "").trim().toLowerCase();
  if (domain && address.endsWith(`@${domain}`)) {
    const local = cleanManagedFrom(address.slice(0, address.indexOf("@")), domain);
    if (local) return local;
  }
  return fallback;
}

export function managedFromTakenBy(
  rows: { id: string; managed_from?: string; from_address?: string }[],
  currentId: string,
  local: string,
  fallback: string,
  domain: string,
): boolean {
  if (!local || local === fallback) return false;
  return rows.some((row) => row.id !== currentId && officeManagedLocal(row, fallback, domain) === local);
}

async function loadStored(): Promise<{ stored: Stored | null; schema: boolean }> {
  const { data, error } = await createAdminClient()
    .from("resend_settings")
    .select("api_key, managed_domain, managed_from, managed_domain_id, managed_status, managed_records")
    .eq("id", 1)
    .maybeSingle();
  if (error) {
    const missing = /schema cache|relation|does not exist/i.test(error.message);
    return { stored: null, schema: !missing };
  }
  return {
    schema: true,
    stored: {
      api_key: String(data?.api_key || "").trim(),
      managed_domain: cleanDomain(String(data?.managed_domain || "")) || DEFAULT_DOMAIN,
      managed_from: String(data?.managed_from || DEFAULT_FROM).trim().toLowerCase() || DEFAULT_FROM,
      managed_domain_id: String(data?.managed_domain_id || ""),
      managed_status: asStatus(data?.managed_status),
      managed_records: asRecords(data?.managed_records),
    },
  };
}

export async function resendKey(): Promise<{ key: string; source: "" | "server" | "admin"; schema: boolean }> {
  const envKey = (process.env.RESEND_API_KEY || "").trim();
  const loaded = await loadStored();
  if (envKey) return { key: envKey, source: "server", schema: loaded.schema };
  const key = loaded.stored?.api_key || "";
  return { key, source: key ? "admin" : "", schema: loaded.schema };
}

export async function resendState(): Promise<ResendState> {
  const loaded = await loadStored();
  const envKey = (process.env.RESEND_API_KEY || "").trim();
  const key = envKey || loaded.stored?.api_key || "";
  const domain = loaded.stored?.managed_domain || DEFAULT_DOMAIN;
  const local = loaded.stored?.managed_from || DEFAULT_FROM;
  return {
    ready: Boolean(key),
    source: envKey ? "server" : key ? "admin" : "",
    schema: loaded.schema,
    managedDomain: domain,
    managedFrom: local,
    managedAddress: `${local}@${domain}`,
    managedStatus: loaded.stored?.managed_status || "not_started",
    managedRecords: loaded.stored?.managed_records || [],
    managedDomainId: loaded.stored?.managed_domain_id || "",
  };
}

export class ResendError extends Error {
  constructor(message: string) {
    super(message);
  }
}

async function resendFetch(path: string, init: RequestInit = {}): Promise<Record<string, unknown>> {
  const { key } = await resendKey();
  if (!key) throw new ResendError("Resend is not set up yet.");
  const response = await fetch(`https://api.resend.com${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${key}`,
      "Content-Type": "application/json",
      ...(init.headers || {}),
    },
    cache: "no-store",
  });
  const json = await response.json().catch(() => ({})) as Record<string, unknown>;
  if (!response.ok) {
    const message = typeof json.message === "string" ? json.message : "Resend did not accept that request.";
    throw new ResendError(message);
  }
  return json;
}

export async function createResendSendingKey(name: string, domainId = ""): Promise<{ id: string; token: string }> {
  const body: Record<string, string> = {
    name: name.slice(0, 50),
    permission: "sending_access",
  };
  if (domainId) body.domain_id = domainId;
  const json = await resendFetch("/api-keys", { method: "POST", body: JSON.stringify(body) });
  const token = String(json.token || "").trim();
  const id = String(json.id || "").trim();
  if (!token) throw new ResendError("Resend did not create a sending key.");
  return { id, token };
}

export async function resendAcceptsKey(key: string): Promise<void> {
  const response = await fetch("https://api.resend.com/domains", {
    headers: { Authorization: `Bearer ${key}` },
    cache: "no-store",
  });
  if (!response.ok) throw new ResendError("Resend did not accept that API key.");
}

export async function createResendDomain(name: string): Promise<{ id: string; status: DomainStatus; records: DnsRecord[] }> {
  const json = await resendFetch("/domains", { method: "POST", body: JSON.stringify({ name }) });
  return {
    id: String(json.id || ""),
    status: asStatus(json.status),
    records: asRecords(json.records),
  };
}

export async function getResendDomain(id: string): Promise<{ id: string; name: string; status: DomainStatus; records: DnsRecord[] }> {
  const json = await resendFetch(`/domains/${encodeURIComponent(id)}`);
  return {
    id: String(json.id || id),
    name: String(json.name || ""),
    status: asStatus(json.status),
    records: asRecords(json.records),
  };
}

export async function verifyResendDomain(id: string): Promise<void> {
  await resendFetch(`/domains/${encodeURIComponent(id)}/verify`, { method: "POST", body: "{}" });
}

export async function deleteResendDomain(id: string): Promise<void> {
  if (!id) return;
  try {
    await resendFetch(`/domains/${encodeURIComponent(id)}`, { method: "DELETE" });
  } catch (err) {
    if (err instanceof ResendError && /not found|could not be found/i.test(err.message)) return;
    throw err;
  }
}

export async function sendResendEmail(input: {
  from: string;
  to: string[];
  subject: string;
  text: string;
  replyTo?: string;
  attachments?: { filename: string; content: string }[];
}): Promise<string> {
  const body: Record<string, unknown> = {
    from: input.from,
    to: input.to,
    subject: input.subject,
    text: input.text,
  };
  if (input.replyTo) body.reply_to = input.replyTo;
  if (input.attachments?.length) body.attachments = input.attachments;
  const json = await resendFetch("/emails", { method: "POST", body: JSON.stringify(body) });
  return String(json.id || "");
}

export type ResendEmail = {
  id: string;
  to: string[];
  subject: string;
  createdAt: string;
  lastEvent: string;
};

function asEmail(value: unknown): ResendEmail | null {
  const row = value && typeof value === "object" ? value as Record<string, unknown> : null;
  if (!row) return null;
  const id = String(row.id || "");
  if (!id) return null;
  const to = Array.isArray(row.to) ? row.to.map((item) => String(item).trim().toLowerCase()).filter(Boolean) : [];
  return {
    id,
    to,
    subject: String(row.subject || ""),
    createdAt: String(row.created_at || ""),
    lastEvent: String(row.last_event || ""),
  };
}

export async function getResendEmail(id: string): Promise<ResendEmail | null> {
  if (!id) return null;
  const json = await resendFetch(`/emails/${encodeURIComponent(id)}`);
  return asEmail(json);
}

export async function listResendEmails(): Promise<ResendEmail[]> {
  const json = await resendFetch("/emails");
  const rows = Array.isArray(json.data) ? json.data : [];
  return rows.map(asEmail).filter((row): row is ResendEmail => Boolean(row));
}
