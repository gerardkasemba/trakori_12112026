import type { NextRequest } from "next/server";
import { cleanComingSoonEmail, saveComingSoonEmail } from "@/lib/coming-soon";
import { callerIp, readJson, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** A visitor asking to be told when TraKoRi is ready. Only the email is stored. */
export async function POST(request: NextRequest) {
  if (tooMany(`coming-soon:${callerIp(request)}`, 8, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const body = (await readJson(request)) as { email?: string } | null;
  const email = cleanComingSoonEmail(body?.email);
  if (!email) {
    return reply(400, { status: "bad_request", message: "Enter an email address." });
  }
  const saved = await saveComingSoonEmail(email);
  if (saved === "missing") {
    return reply(503, { status: "unavailable", message: "The notify list is not set up yet." });
  }
  if (saved !== "ok") {
    return reply(503, { status: "unavailable", message: "The email could not be saved." });
  }
  return reply(200, { status: "ok" });
}
