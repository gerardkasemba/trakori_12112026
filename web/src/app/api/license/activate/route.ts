import { normalizeLicenseCode } from "@/lib/codes";
import { callerIp, readJson, reply } from "@/lib/host-api";
import { activateLicense } from "@/lib/office-license";
import { licenseSigningKey, publicKeyFromPrivate, readLicense } from "@/lib/license-token";
import { tooMany } from "@/lib/rate-limit";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  if (tooMany(`activate:${callerIp(request as never)}`, 20, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait an hour." });
  }
  const body = (await readJson(request as never)) as { token?: string; code?: string; pc_hash?: string; computer_name?: string; move?: boolean } | null;
  if (!body?.pc_hash || (!body.token && !body.code)) return reply(400, { status: "bad_request", message: "Paste the license key from your account page." });
  const fromCode = body.code ? await licenseIdForCode(body.code) : "";
  if (body.code && !fromCode) return reply(400, { status: "rejected", message: "That key is not right." });
  let licenseId = fromCode;
  if (!licenseId) {
    let claims;
    try {
      claims = readLicense(String(body.token), publicKeyFromPrivate(licenseSigningKey()));
    } catch {
      return reply(503, { status: "unavailable", message: "License signing is not configured." });
    }
    if (!claims) return reply(400, { status: "rejected", message: "That key was changed or is not a TraKoRi license." });
    licenseId = claims.lic;
  }
  const result = await activateLicense({
    licenseId,
    pc: body.pc_hash,
    computer: String(body.computer_name ?? ""),
    move: Boolean(body.move),
  });
  if (result.status !== "ok") return reply(409, result);
  return reply(200, { status: "ok", token: result.token, valid_until: result.valid_until });
}

async function licenseIdForCode(code: string): Promise<string> {
  const raw = normalizeLicenseCode(code);
  if (!raw) return "";
  const { data, error } = await createAdminClient().from("licenses").select("id, status").eq("share_code", raw).maybeSingle();
  if (error || !data || data.status === "revoked") return "";
  return data.id;
}
