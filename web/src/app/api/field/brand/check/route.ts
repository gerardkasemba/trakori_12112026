import type { NextRequest } from "next/server";
import { refuseField } from "@/lib/brand-proxy";
import { bearerFieldKey, readFieldAccess } from "@/lib/field-keys";
import { callerIp, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** The Field Tool asks this when it opens, and while it stays open, so a revoked license shows its warning. */
export async function POST(request: NextRequest) {
  if (tooMany(`field-check:${callerIp(request)}`, 300, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const access = await readFieldAccess(bearerFieldKey(request.headers.get("authorization")));
  return refuseField(access) ?? reply(200, { status: "ok", email: access.state === "ok" ? access.email : "" });
}
