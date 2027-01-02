import "server-only";

import { createHmac, randomBytes } from "node:crypto";
import { accessCodePepper } from "@/lib/env";
import { createAdminClient } from "@/lib/supabase/admin";

const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const KEY_LENGTH = 16;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function newFieldKey(): string {
  const bytes = randomBytes(KEY_LENGTH);
  let raw = "";
  for (const byte of bytes) raw += ALPHABET[byte & 31];
  return `TF-${raw.slice(0, 4)}-${raw.slice(4, 8)}-${raw.slice(8, 12)}-${raw.slice(12)}`;
}

export function normalizeFieldKey(input: string): string {
  let text = String(input || "").toUpperCase().replace(/[^0-9A-Z]/g, "");
  if (text.startsWith("TF") && text.length === KEY_LENGTH + 2) text = text.slice(2);
  text = text.replace(/O/g, "0").replace(/[IL]/g, "1");
  if (text.length !== KEY_LENGTH) return "";
  for (const ch of text) {
    if (!ALPHABET.includes(ch)) return "";
  }
  return `TF-${text.slice(0, 4)}-${text.slice(4, 8)}-${text.slice(8, 12)}-${text.slice(12)}`;
}

export function hashFieldKey(key: string): string {
  const normalized = normalizeFieldKey(key);
  return createHmac("sha256", accessCodePepper()).update(`field-key:${normalized}`).digest("hex");
}

export function fieldKeyHint(key: string): string {
  return normalizeFieldKey(key).slice(-4);
}

export function cleanFieldEmail(raw: unknown): string | null {
  const value = String(raw ?? "").trim().slice(0, 120);
  if (!value) return "";
  return EMAIL.test(value) ? value : null;
}

export function bearerFieldKey(header: string | null): string {
  if (!header) return "";
  const match = /^Bearer\s+(\S+)$/.exec(header.trim());
  return match?.[1] ? normalizeFieldKey(match[1]) : "";
}

function missingSchema(message: string): boolean {
  return /field_keys|schema cache|does not exist|column/i.test(message);
}

export async function issueFieldKey(email: string): Promise<{ key: string } | "missing" | "bad"> {
  const key = newFieldKey();
  try {
    const { error } = await createAdminClient().from("field_keys").insert({
      key_hash: hashFieldKey(key),
      key_hint: fieldKeyHint(key),
      email,
    });
    if (error) return missingSchema(error.message) ? "missing" : "bad";
    return { key };
  } catch {
    return "bad";
  }
}

export async function acceptFieldKey(key: string): Promise<"ok" | "missing" | "refused"> {
  const normalized = normalizeFieldKey(key);
  if (!normalized) return "refused";
  try {
    const admin = createAdminClient();
    const { data, error } = await admin
      .from("field_keys")
      .select("id, revoked_at")
      .eq("key_hash", hashFieldKey(normalized))
      .maybeSingle();
    if (error) return missingSchema(error.message) ? "missing" : "refused";
    if (!data || data.revoked_at) return "refused";
    await admin.from("field_keys").update({ last_used_at: new Date().toISOString() }).eq("id", data.id);
    return "ok";
  } catch {
    return "refused";
  }
}

export type FieldKeyRow = {
  id: string;
  key_hint: string;
  email: string;
  revoked_at: string | null;
  created_at: string;
  last_used_at: string | null;
};

export async function loadFieldKeys(): Promise<{ schema: boolean; rows: FieldKeyRow[] }> {
  try {
    const { data, error } = await createAdminClient()
      .from("field_keys")
      .select("id, key_hint, email, revoked_at, created_at, last_used_at")
      .order("created_at", { ascending: false })
      .limit(200);
    if (error) return { schema: !missingSchema(error.message), rows: [] };
    return { schema: true, rows: (data ?? []) as FieldKeyRow[] };
  } catch {
    return { schema: false, rows: [] };
  }
}
