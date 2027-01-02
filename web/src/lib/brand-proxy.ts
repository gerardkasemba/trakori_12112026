import "server-only";

import type { NextRequest } from "next/server";
import { callerIp, reply } from "@/lib/host-api";
import { callBrandService, readBrandJson } from "@/lib/brand-service";
import { bearerFieldKey, licenseBody, readFieldAccess, type FieldAccess } from "@/lib/field-keys";
import { tooMany } from "@/lib/rate-limit";

/** The answer for a key that cannot be used, or null when it can. */
export function refuseField(access: FieldAccess) {
  if (access.state === "ok") return null;
  if (access.state === "missing") {
    return reply(503, { status: "bad_request", message: "Field Tool licenses are not ready on this site yet." });
  }
  if (access.state === "down") {
    return reply(503, { status: "bad_request", message: "TraKoRi could not check this license. Try again in a moment." });
  }
  if (access.state === "revoked") {
    const reason = access.reason ? ` Reason: ${access.reason}` : "";
    return reply(403, {
      status: "revoked",
      message: `This Field Tool license was revoked.${reason}`,
      license: licenseBody(access),
    });
  }
  return reply(403, { status: "refused", message: "That Field Tool key was not accepted." });
}

export async function brandProxy(request: NextRequest, path: string) {
  if (tooMany(`field-brand:${callerIp(request)}`, 600, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const refused = refuseField(await readFieldAccess(bearerFieldKey(request.headers.get("authorization"))));
  if (refused) return refused;
  const body = await readBrandJson(request);
  if (!body || typeof body !== "object") {
    return reply(400, { status: "bad_request", message: "The Field Tool request could not be read." });
  }
  try {
    const answer = await callBrandService(path, body);
    if (answer.status >= 400) {
      return reply(answer.status, {
        status: "bad_request",
        message: String(answer.payload.error || "TraKoRi could not finish that copier job."),
      });
    }
    return reply(200, answer.payload);
  } catch {
    return reply(503, {
      status: "bad_request",
      message: "The Field Tool service is not reachable. Try again in a moment.",
    });
  }
}
