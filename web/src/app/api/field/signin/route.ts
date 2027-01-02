import type { NextRequest } from "next/server";
import { readBrandJson } from "@/lib/brand-service";
import { cleanFieldEmail, fieldSignInReady, sendFieldCode } from "@/lib/field-keys";
import { callerIp, reply } from "@/lib/host-api";
import { mailReady } from "@/lib/notify";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** Email a sign-in code. Any technician can sign in with their own email. */
export async function POST(request: NextRequest) {
  if (tooMany(`field-signin:${callerIp(request)}`, 20, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const body = (await readBrandJson(request)) as { email?: unknown } | null;
  const email = cleanFieldEmail(body?.email);
  if (!email) return reply(400, { status: "bad_request", message: "Enter your email address." });
  if (!(await fieldSignInReady())) {
    return reply(503, { status: "bad_request", message: "Field Tool sign-in is not ready on this site yet." });
  }
  if (!(await mailReady())) {
    return reply(503, { status: "bad_request", message: "TraKoRi cannot send email right now. Try again later." });
  }
  const sent = await sendFieldCode(email);
  if (sent === "wait") {
    return reply(429, { status: "rate_limited", message: "A code was sent to this email a short time ago. Wait a minute, then try again." });
  }
  if (sent === "bad") {
    return reply(503, { status: "bad_request", message: "The code could not be sent. Check the email address, then try again." });
  }
  return reply(200, { status: "ok", message: `We sent a 6-digit code to ${email}. If it does not arrive, check spam.` });
}
