import { type NextRequest } from "next/server";
import { z } from "zod";
import { bearerToken, hashHostToken } from "@/lib/codes";
import { recordHealthChecks, type HealthCheckIn } from "@/lib/health-report";
import { callerIp, readJson, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

const schema = z.object({
  pc_hash: z.string().regex(/^[a-f0-9]{64}$/).optional(),
  checks: z
    .array(
      z.object({
        family: z.string().min(1).max(40),
        firmware: z.string().max(80),
        capability: z.enum(["address_read", "address_write", "smtp_read", "smtp_write"]),
        result: z.enum(["pass", "fail", "skip"]),
        detail: z.string().max(400).default(""),
        device_ref: z.string().max(120).default(""),
        ran_at: z.number().int().min(0).default(0),
      }),
    )
    .max(40),
});

async function knownOffice(admin: ReturnType<typeof createAdminClient>, pcHash: string): Promise<boolean> {
  const [{ data: trial }, { data: activation }] = await Promise.all([
    admin.from("trials").select("pc_hash").eq("pc_hash", pcHash).maybeSingle(),
    admin.from("license_activations").select("id").eq("pc_hash", pcHash).is("moved_away_at", null).maybeSingle(),
  ]);
  return Boolean(trial || activation);
}

/** An office PC reports whether TraKoRi can still read that brand and firmware. */
export async function POST(request: NextRequest) {
  if (tooMany(`health:${callerIp(request)}`, 30, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many integration reports. TraKoRi will try again." });
  }
  const body = schema.safeParse(await readJson(request));
  if (!body.success) return reply(400, { status: "bad_request", message: "The integration report was not understood." });

  const admin = createAdminClient();
  const token = bearerToken(request.headers.get("authorization"));
  let hostId: string | null = null;
  if (token) {
    const { data: tokenRow } = await admin.from("host_tokens").select("host_id").eq("token_hash", hashHostToken(token)).maybeSingle();
    if (tokenRow) {
      const { data: host } = await admin.from("hosts").select("id, revoked_at").eq("id", tokenRow.host_id).maybeSingle();
      if (host && !host.revoked_at) hostId = host.id;
    }
  }
  const officePc = body.data.pc_hash ?? "";
  if (!hostId && !(officePc && await knownOffice(admin, officePc))) {
    return reply(401, { status: "unknown_host", message: "This PC is not a TraKoRi office yet." });
  }

  try {
    await recordHealthChecks(admin, hostId, body.data.checks as HealthCheckIn[], officePc);
  } catch (err) {
    console.error("health report failed", err);
    return reply(503, { status: "unavailable", message: "TraKoRi Cloud could not store the integration report." });
  }
  return reply(200, { status: "ok" });
}
