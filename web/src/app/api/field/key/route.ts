import type { NextRequest } from "next/server";
import { callerIp, reply } from "@/lib/host-api";
import { cleanFieldEmail, issueFieldKey } from "@/lib/field-keys";
import { readBrandJson } from "@/lib/brand-service";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** Issue one free Field Tool key. The raw key is returned once and is not stored. */
export async function POST(request: NextRequest) {
  if (tooMany(`field-key:${callerIp(request)}`, 8, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const body = (await readBrandJson(request)) as { email?: string } | null;
  const email = cleanFieldEmail(body?.email);
  if (email == null) {
    return reply(400, { status: "bad_request", message: "Enter an email address, or leave it blank." });
  }
  const issued = await issueFieldKey(email);
  if (issued === "missing") {
    return reply(503, { status: "bad_request", message: "Field Tool keys are not ready on this site yet." });
  }
  if (issued === "bad") {
    return reply(500, { status: "bad_request", message: "The Field Tool key could not be saved. Try again." });
  }
  return reply(200, { status: "ok", key: issued.key });
}
