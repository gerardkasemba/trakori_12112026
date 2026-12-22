import { after, type NextRequest } from "next/server";
import { bearerToken, hashHostToken } from "@/lib/codes";
import { CHECK_IN_SECONDS, callerIp, readJson, reply } from "@/lib/host-api";
import { syncAfterCheckIn } from "@/lib/ops";
import { createAdminClient } from "@/lib/supabase/admin";
import { checkInSchema } from "@/lib/validation";

export const dynamic = "force-dynamic";

type Answer = {
  ok: boolean;
  reason: string | null;
  client_name: string | null;
  dealer_name: string | null;
  copier_limit: number | null;
  copier_count: number | null;
};

/** A paired office PC reports its copiers. Counts and device status only, never documents. */
export async function POST(request: NextRequest) {
  const token = bearerToken(request.headers.get("authorization"));
  if (!token) {
    return reply(401, { status: "unknown_host", message: "This PC is not connected to a dealer." });
  }
  const body = checkInSchema.safeParse(await readJson(request));
  if (!body.success) {
    return reply(400, { status: "bad_request", message: "The check-in was not understood.", issues: body.error.issues.slice(0, 5) });
  }

  const { data, error } = await createAdminClient()
    .rpc("host_check_in", {
      p_token_hash: hashHostToken(token),
      p_ip: callerIp(request),
      p_host: body.data.host,
      p_copiers: body.data.copiers,
    })
    .single<Answer>();

  if (error || !data) {
    console.error("host_check_in failed", error);
    return reply(503, { status: "unavailable", message: "TraKoRi Cloud is not answering. The PC will try again." });
  }
  if (!data.ok) {
    const reason = data.reason ?? "unknown_host";
    if (reason === "rate_limited") {
      return reply(429, { status: reason, message: "This PC checked in a moment ago. TraKoRi will try again." });
    }
    const messages: Record<string, string> = {
      unknown_host: "This PC is not connected to a dealer.",
      revoked: "The dealer connection was ended. Enter a new access code to connect again.",
      dealer_suspended: "Your dealer's account is paused. TraKoRi keeps printing as usual.",
      paused: "Your dealer has paused copier monitoring for this office. TraKoRi keeps printing as usual.",
    };
    return reply(reason === "dealer_suspended" || reason === "paused" ? 403 : 401, { status: reason, message: messages[reason] ?? messages.unknown_host });
  }

  const tokenHash = hashHostToken(token);
  after(() => {
    void syncAfterCheckIn(tokenHash).catch((err) => {
      console.error("alert sync failed", err);
    });
  });

  return reply(200, {
    status: "ok",
    client_name: data.client_name,
    dealer_name: data.dealer_name,
    copier_limit: data.copier_limit,
    copier_count: data.copier_count,
    over_limit: (data.copier_count ?? 0) > (data.copier_limit ?? 0),
    check_in_seconds: CHECK_IN_SECONDS,
  });
}
