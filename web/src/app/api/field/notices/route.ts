import type { NextRequest } from "next/server";
import { callerIp, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";
import { loadFieldNotices } from "@/lib/site-home";

export const dynamic = "force-dynamic";

/** Active Field Tool update notices. No secrets. */
export async function GET(request: NextRequest) {
  if (tooMany(`field-notices:${callerIp(request)}`, 240, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again.", notices: [] });
  }
  const { notices } = await loadFieldNotices(true);
  return reply(200, {
    status: "ok",
    notices: notices.map((notice) => ({
      id: notice.id,
      title: notice.title,
      body: notice.body,
      created_at: notice.created_at,
    })),
  });
}
