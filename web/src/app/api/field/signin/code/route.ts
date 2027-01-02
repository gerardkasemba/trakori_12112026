import type { NextRequest } from "next/server";
import { readBrandJson } from "@/lib/brand-service";
import { cleanFieldCode, cleanFieldEmail, finishFieldSignIn, licenseBody } from "@/lib/field-keys";
import { callerIp, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** Trade the emailed code for this laptop's own key. */
export async function POST(request: NextRequest) {
  if (tooMany(`field-code:${callerIp(request)}`, 40, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const body = (await readBrandJson(request)) as { email?: unknown; code?: unknown } | null;
  const email = cleanFieldEmail(body?.email);
  const code = cleanFieldCode(body?.code);
  if (!email || !code) return reply(400, { status: "bad_request", message: "Enter the 6-digit code from the email." });
  const signed = await finishFieldSignIn(email, code);
  if (signed === "code") {
    return reply(403, { status: "bad_request", message: "That code did not work. Check it, or send a new one." });
  }
  if (signed === "bad") {
    return reply(503, { status: "bad_request", message: "TraKoRi could not finish signing in. Try again in a moment." });
  }
  return reply(200, { status: "ok", key: signed.key, license: licenseBody(signed.license) });
}
