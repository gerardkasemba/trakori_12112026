import "server-only";

import { createHmac, randomBytes, randomInt } from "node:crypto";
import { accessCodePepper } from "@/lib/env";
import { sendEmail } from "@/lib/notify";
import { createAdminClient } from "@/lib/supabase/admin";

const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const KEY_LENGTH = 16;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const REASON_LENGTH = 200;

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

/** A real email in lower case, or an empty string. */
export function cleanFieldEmail(raw: unknown): string {
  const value = String(raw ?? "").trim().toLowerCase();
  return value.length <= 120 && EMAIL.test(value) ? value : "";
}

export function cleanFieldCode(raw: unknown): string {
  const value = String(raw ?? "").replace(/[\s-]/g, "");
  return /^\d{6}$/.test(value) ? value : "";
}

export function cleanRevokeReason(raw: unknown): string {
  return String(raw ?? "").replace(/\s+/g, " ").trim().slice(0, REASON_LENGTH);
}

export function hashFieldCode(email: string, code: string): string {
  return createHmac("sha256", accessCodePepper()).update(`field-code:${email}:${code}`).digest("hex");
}

export function bearerFieldKey(header: string | null): string {
  if (!header) return "";
  const match = /^Bearer\s+(\S+)$/.exec(header.trim());
  return match?.[1] ? normalizeFieldKey(match[1]) : "";
}

function missingSchema(message: string): boolean {
  return /field_keys|field_laptops|field_codes|field_code_|schema cache|does not exist|column/i.test(message);
}

type Admin = ReturnType<typeof createAdminClient>;
type LicenseRow = { id: string; email: string; revoked_at: string | null; revoked_reason: string };

export type FieldLicense =
  | { state: "ok"; email: string }
  | { state: "revoked"; email: string; revokedAt: string; reason: string };

export type FieldAccess = FieldLicense | { state: "missing" | "refused" | "down" };

export function licenseOf(row: Omit<LicenseRow, "id">): FieldLicense {
  return row.revoked_at
    ? { state: "revoked", email: row.email, revokedAt: row.revoked_at, reason: row.revoked_reason }
    : { state: "ok", email: row.email };
}

/** What the Field Tool reads. */
export function licenseBody(license: FieldLicense): Record<string, string> {
  return license.state === "revoked"
    ? { state: "revoked", email: license.email, revoked_at: license.revokedAt, reason: license.reason }
    : { state: "ok", email: license.email };
}

const LICENSE_COLUMNS = "id, email, revoked_at, revoked_reason";

/** Read a key from an admin, or the key a laptop received when it signed in by email. */
export async function readFieldAccess(key: string): Promise<FieldAccess> {
  const normalized = normalizeFieldKey(key);
  if (!normalized) return { state: "refused" };
  try {
    const admin = createAdminClient();
    const hash = hashFieldKey(normalized);
    const now = new Date().toISOString();
    const direct = await admin.from("field_keys").select(LICENSE_COLUMNS).eq("key_hash", hash).maybeSingle();
    if (direct.error) return { state: missingSchema(direct.error.message) ? "missing" : "down" };
    let row = direct.data as LicenseRow | null;
    if (!row) {
      const laptop = await admin.from("field_laptops").select("id, key_id").eq("token_hash", hash).maybeSingle();
      if (laptop.error) return { state: missingSchema(laptop.error.message) ? "missing" : "down" };
      if (!laptop.data) return { state: "refused" };
      const parent = await admin.from("field_keys").select(LICENSE_COLUMNS).eq("id", laptop.data.key_id).maybeSingle();
      if (parent.error) return { state: "down" };
      row = parent.data as LicenseRow | null;
      if (!row) return { state: "refused" };
      if (!row.revoked_at) await admin.from("field_laptops").update({ last_used_at: now }).eq("id", laptop.data.id);
    }
    if (!row.revoked_at) await admin.from("field_keys").update({ last_used_at: now }).eq("id", row.id);
    return licenseOf(row);
  } catch {
    return { state: "down" };
  }
}

/** An admin generates a key, usually after revoking the old license. The full key is returned once. */
export async function issueFieldKey(email: string, issuedBy: string): Promise<{ key: string } | "missing" | "active" | "bad"> {
  const key = newFieldKey();
  try {
    const { error } = await createAdminClient().from("field_keys").insert({
      key_hash: hashFieldKey(key),
      key_hint: fieldKeyHint(key),
      email,
      source: "admin",
      issued_by: issuedBy.slice(0, 120),
    });
    if (!error) return { key };
    if (error.code === "23505") return "active";
    return missingSchema(error.message) ? "missing" : "bad";
  } catch {
    return "bad";
  }
}

/** Revoke a license, and any other working key under the same email. */
export async function revokeFieldLicense(keyId: string, reason: string, revokedBy: string): Promise<"ok" | "missing" | "bad"> {
  try {
    const admin = createAdminClient();
    const found = await admin.from("field_keys").select("id, email").eq("id", keyId).maybeSingle();
    if (found.error) return missingSchema(found.error.message) ? "missing" : "bad";
    if (!found.data) return "bad";
    const change = admin
      .from("field_keys")
      .update({ revoked_at: new Date().toISOString(), revoked_reason: reason, revoked_by: revokedBy.slice(0, 120) })
      .is("revoked_at", null);
    const email = String(found.data.email || "");
    const { error } = await (email ? change.eq("email", email) : change.eq("id", keyId));
    if (error) return missingSchema(error.message) ? "missing" : "bad";
    return "ok";
  } catch {
    return "bad";
  }
}

/** The newest working license for an email, or the newest revoked one. */
async function licenseForEmail(admin: Admin, email: string): Promise<LicenseRow | null> {
  const { data, error } = await admin
    .from("field_keys")
    .select(LICENSE_COLUMNS)
    .eq("email", email)
    .order("created_at", { ascending: false })
    .limit(50);
  if (error) throw new Error("The Field Tool license could not be read.");
  const rows = (data ?? []) as LicenseRow[];
  return rows.find((row) => !row.revoked_at) ?? rows[0] ?? null;
}

/** A first sign-in creates the license. A revoked email keeps its revoked license until an admin generates a key. */
async function openLicense(admin: Admin, email: string): Promise<LicenseRow | null> {
  const found = await licenseForEmail(admin, email);
  if (found) return found;
  // The table needs a key for every license. Nobody receives this one. Each laptop gets its own.
  const unused = newFieldKey();
  const { error } = await admin.from("field_keys").insert({
    key_hash: hashFieldKey(unused),
    key_hint: fieldKeyHint(unused),
    email,
    source: "email",
  });
  // 23505: another laptop created it at the same moment.
  if (error && error.code !== "23505") throw new Error("The Field Tool license could not be saved.");
  return licenseForEmail(admin, email);
}

export async function fieldSignInReady(): Promise<boolean> {
  try {
    const { error } = await createAdminClient().from("field_codes").select("email").limit(1);
    return !error;
  } catch {
    return false;
  }
}

/** Email a sign-in code. */
export async function sendFieldCode(email: string): Promise<"ok" | "wait" | "bad"> {
  try {
    const code = String(randomInt(0, 1_000_000)).padStart(6, "0");
    const { data, error } = await createAdminClient().rpc("field_code_start", { p_email: email, p_hash: hashFieldCode(email, code) });
    if (error) return "bad";
    if (data !== true) return "wait";
    const sent = await sendEmail(
      email,
      "Your TraKoRi Field Tool code",
      `Your TraKoRi Field Tool code is ${code}.\n\nEnter it on the laptop you are signing in. It works once and expires in 10 minutes.\n\nIf you did not ask for this code, you can ignore this email.`,
    );
    return sent ? "ok" : "bad";
  } catch {
    return "bad";
  }
}

/** Trade a code for this laptop's own key. A revoked license still opens the dashboard, where the warning is shown. */
export async function finishFieldSignIn(email: string, code: string): Promise<{ key: string; license: FieldLicense } | "code" | "bad"> {
  try {
    const admin = createAdminClient();
    const checked = await admin.rpc("field_code_finish", { p_email: email, p_hash: hashFieldCode(email, code) });
    if (checked.error) return "bad";
    if (checked.data !== true) return "code";
    const license = await openLicense(admin, email);
    if (!license) return "bad";
    const key = newFieldKey();
    const { error } = await admin.from("field_laptops").insert({ key_id: license.id, token_hash: hashFieldKey(key) });
    if (error) return "bad";
    return { key, license: licenseOf(license) };
  } catch {
    return "bad";
  }
}

export type FieldKeyRow = {
  id: string;
  key_hint: string;
  email: string;
  source: string;
  revoked_at: string | null;
  revoked_reason: string;
  revoked_by: string;
  created_at: string;
  last_used_at: string | null;
};

export async function loadFieldKeys(): Promise<{ schema: boolean; rows: FieldKeyRow[] }> {
  try {
    const { data, error } = await createAdminClient()
      .from("field_keys")
      .select("id, key_hint, email, source, revoked_at, revoked_reason, revoked_by, created_at, last_used_at")
      .order("created_at", { ascending: false })
      .limit(200);
    if (error) return { schema: !missingSchema(error.message), rows: [] };
    return { schema: true, rows: (data ?? []) as FieldKeyRow[] };
  } catch {
    return { schema: false, rows: [] };
  }
}
