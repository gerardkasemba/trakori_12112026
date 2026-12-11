import type { NextRequest } from "next/server";
import { hashAccessCode, hashHostToken, newHostToken, normalizeAccessCode } from "@/lib/codes";
import { CHECK_IN_SECONDS, callerIp, readJson, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";
import { createAdminClient } from "@/lib/supabase/admin";
import { pairSchema } from "@/lib/validation";

export const dynamic = "force-dynamic";

const REFUSED: Record<string, string> = {
  unknown_code: "That access code is not right. Check it with your dealer.",
  expired_code: "That access code has expired. Ask your dealer for a new one.",
  not_active: "Your dealer's account is not active for monitoring yet. Ask your dealer.",
};

/** An office PC trades a one-time access code for its own long-lived token. */
export async function POST(request: NextRequest) {
  const body = pairSchema.safeParse(await readJson(request));
  if (!body.success) {
    return reply(400, { status: "bad_request", message: "The request was not understood." });
  }
  const code = normalizeAccessCode(body.data.code);
  if (!code) {
    return reply(400, { status: "unknown_code", message: REFUSED.unknown_code });
  }
  if (tooMany(`pair:${callerIp(request)}`, 20, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait an hour, then enter the code again." });
  }

  const token = newHostToken();
  const { data, error } = await createAdminClient()
    .rpc("pair_host", {
      p_code_hash: hashAccessCode(code),
      p_token_hash: hashHostToken(token),
      p_computer_name: body.data.computer_name,
      p_host_version: body.data.version,
      p_platform: body.data.platform,
      p_ip: callerIp(request),
    })
    .single<{
      ok: boolean;
      reason: string | null;
      client_name: string | null;
      dealer_name: string | null;
      replaced_computer: string | null;
    }>();

  if (error || !data) {
    console.error("pair_host failed", error);
    return reply(503, { status: "unavailable", message: "TraKoRi Cloud could not finish this. Try again in a few minutes." });
  }
  if (!data.ok) {
    const reason = data.reason ?? "unknown_code";
    return reply(reason === "not_active" ? 403 : 400, { status: reason, message: REFUSED[reason] ?? REFUSED.unknown_code });
  }

  return reply(200, {
    status: "ok",
    token,
    client_name: data.client_name,
    dealer_name: data.dealer_name,
    replaced_computer: data.replaced_computer,
    check_in_seconds: CHECK_IN_SECONDS,
  });
}
