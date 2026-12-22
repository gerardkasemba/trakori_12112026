import { createPrivateKey, createPublicKey, sign, verify, type KeyObject } from "node:crypto";

/** A license key is a signed message. Only the server has the private key. */

export type LicenseClaims = {
  v: 1;
  lic: string;
  company: string;
  plan: string;
  limit: number | null;
  billing: "monthly" | "yearly";
  until: string;
  pc: string;
  iat: string;
  grace?: number;
};

const DAY = /^\d{4}-\d{2}-\d{2}$/;

export type TrialClaims = { v: 1; pc: string; start: string; end: string; grace?: number };

function graceOk(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 90;
}

export function signTrial(claims: TrialClaims, privateKey: KeyObject): string {
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  const sig = sign(null, Buffer.from(payload), privateKey).toString("base64url");
  return `TT1.${payload}.${sig}`;
}

/** Null when the trial receipt was edited. The office PC cannot sign a new one. */
export function readTrial(token: string, publicKey: KeyObject): TrialClaims | null {
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== "TT1" || !parts[1] || !parts[2]) return null;
  const ok = verify(null, Buffer.from(parts[1]), publicKey, Buffer.from(parts[2], "base64url"));
  if (!ok) return null;
  try {
    const value = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8")) as Partial<TrialClaims>;
    if (value.v !== 1 || typeof value.pc !== "string" || !value.pc || value.pc.length > 64) return null;
    if (typeof value.start !== "string" || !DAY.test(value.start)) return null;
    if (typeof value.end !== "string" || !DAY.test(value.end)) return null;
    if (value.grace != null && !graceOk(value.grace)) return null;
    return { v: 1, pc: value.pc, start: value.start, end: value.end, ...(value.grace == null ? {} : { grace: value.grace }) };
  } catch {
    return null;
  }
}

export function signLicense(claims: LicenseClaims, privateKey: KeyObject): string {
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  const sig = sign(null, Buffer.from(payload), privateKey).toString("base64url");
  return `TK1.${payload}.${sig}`;
}

/** Null when the signature, shape, or a date has been changed. */
export function readLicense(token: string, publicKey: KeyObject): LicenseClaims | null {
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== "TK1" || !parts[1] || !parts[2]) return null;
  const ok = verify(null, Buffer.from(parts[1]), publicKey, Buffer.from(parts[2], "base64url"));
  if (!ok) return null;
  try {
    const value = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8")) as Partial<LicenseClaims>;
    if (value.v !== 1) return null;
    if (typeof value.lic !== "string" || typeof value.company !== "string" || typeof value.plan !== "string") return null;
    if (value.billing !== "monthly" && value.billing !== "yearly") return null;
    if (typeof value.until !== "string" || !DAY.test(value.until)) return null;
    if (typeof value.iat !== "string" || !DAY.test(value.iat)) return null;
    if (typeof value.pc !== "string" || value.pc.length > 64) return null;
    if (value.limit !== null && (typeof value.limit !== "number" || value.limit < 1)) return null;
    if (value.grace != null && !graceOk(value.grace)) return null;
    return {
      v: 1,
      lic: value.lic,
      company: value.company,
      plan: value.plan,
      limit: value.limit,
      billing: value.billing,
      until: value.until,
      pc: value.pc,
      iat: value.iat,
      ...(value.grace == null ? {} : { grace: value.grace }),
    };
  } catch {
    return null;
  }
}

export function signingKeyFrom(raw: string): KeyObject {
  const text = raw.trim();
  if (!text) throw new Error("LICENSE_SIGNING_KEY is not set.");
  if (text.includes("BEGIN")) return createPrivateKey(text.replace(/\\n/g, "\n"));
  return createPrivateKey({ key: Buffer.from(text, "base64"), format: "der", type: "pkcs8" });
}

export function publicKeyFromPrivate(privateKey: KeyObject): KeyObject {
  return createPublicKey(privateKey);
}

export function licenseSigningKey(): KeyObject {
  return signingKeyFrom(process.env.LICENSE_SIGNING_KEY ?? "");
}
