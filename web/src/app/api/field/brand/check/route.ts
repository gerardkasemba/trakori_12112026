import type { NextRequest } from "next/server";
import { callerIp, reply } from "@/lib/host-api";
import { acceptFieldKey, bearerFieldKey } from "@/lib/field-keys";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  if (tooMany(`field-brand:${callerIp(request)}`, 120, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const key = bearerFieldKey(request.headers.get("authorization"));
  const accepted = await acceptFieldKey(key);
  if (accepted === "missing") {
    return reply(503, { status: "bad_request", message: "Field Tool keys are not ready on this site yet." });
  }
  if (accepted !== "ok") {
    return reply(403, { status: "refused", message: "That Field Tool key was not accepted." });
  }
  return reply(200, { status: "ok" });
}
