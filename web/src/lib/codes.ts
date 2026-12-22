import "server-only";

import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { accessCodePepper } from "@/lib/env";

// Crockford base32: no I, L, O or U, so a code read aloud or retyped is hard to get wrong.
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const CODE_LENGTH = 12; // 60 bits.
export const ACCESS_CODE_DAYS = 30;

/** A new access code, shown as TK-XXXX-XXXX-XXXX. */
export function newAccessCode(): string {
  const bytes = randomBytes(CODE_LENGTH);
  let raw = "";
  for (const byte of bytes) {
    raw += ALPHABET[byte & 31];
  }
  return `TK-${raw.slice(0, 4)}-${raw.slice(4, 8)}-${raw.slice(8, 12)}`;
}

/**
 * The code as typed, made comparable: upper case, separators and the TK prefix removed,
 * and the letters people confuse with digits mapped the way Crockford base32 does.
 * Returns "" when it cannot be a code.
 */
export function normalizeAccessCode(input: string): string {
  let text = input.toUpperCase().replace(/[^0-9A-Z]/g, "");
  if (text.startsWith("TK") && text.length === CODE_LENGTH + 2) {
    text = text.slice(2);
  }
  text = text.replace(/O/g, "0").replace(/[IL]/g, "1");
  if (text.length !== CODE_LENGTH) return "";
  for (const ch of text) {
    if (!ALPHABET.includes(ch)) return "";
  }
  return text;
}

/** The last four characters, shown to the dealer after the code is hidden. */
export function accessCodeHint(code: string): string {
  return normalizeAccessCode(code).slice(-4);
}

function keyedHash(kind: string, value: string): string {
  return createHmac("sha256", accessCodePepper()).update(`${kind}:${value}`).digest("hex");
}

export function hashAccessCode(code: string): string {
  return keyedHash("access-code", normalizeAccessCode(code));
}

/** A long random secret the office PC keeps after pairing. */
export function newHostToken(): string {
  return `tkh_${randomBytes(32).toString("base64url")}`;
}

export function hashHostToken(token: string): string {
  return keyedHash("host-token", token);
}

/** The bearer token from an Authorization header, or "". */
export function bearerToken(header: string | null): string {
  if (!header) return "";
  const match = /^Bearer\s+(tkh_[A-Za-z0-9_-]{40,60})$/.exec(header.trim());
  return match?.[1] ?? "";
}

const LICENSE_CODE_LENGTH = 8;

/** A short license code, stored as 8 characters and shown as LK-XXXX-XXXX. */
export function newLicenseCode(): string {
  const bytes = randomBytes(LICENSE_CODE_LENGTH);
  let raw = "";
  for (const byte of bytes) raw += ALPHABET[byte & 31];
  return raw;
}

export function formatLicenseCode(raw: string): string {
  const code = normalizeLicenseCode(raw);
  return code ? `LK-${code.slice(0, 4)}-${code.slice(4)}` : "";
}

/** Eight Crockford characters, or "" when the text is not a license code. */
export function normalizeLicenseCode(input: string): string {
  let text = input.toUpperCase().replace(/[^0-9A-Z]/g, "");
  if (text.startsWith("LK") && text.length === LICENSE_CODE_LENGTH + 2) text = text.slice(2);
  text = text.replace(/O/g, "0").replace(/[IL]/g, "1");
  if (text.length !== LICENSE_CODE_LENGTH) return "";
  for (const ch of text) {
    if (!ALPHABET.includes(ch)) return "";
  }
  return text;
}

export function sameText(a: string, b: string): boolean {
  const left = Buffer.from(a);
  const right = Buffer.from(b);
  return left.length === right.length && timingSafeEqual(left, right);
}
