import type { NextRequest } from "next/server";
import { appKind, cleanInstallId, cleanVersion, recordSeen, runPlatform } from "@/lib/app-usage";
import { callerIp, readJson, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** An office PC or Field Tool saying it is open. No address book, copier, or password. */
export async function POST(request: NextRequest) {
  if (tooMany(`app-seen:${callerIp(request)}`, 120, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const body = (await readJson(request)) as {
    app?: string;
    install_id?: string;
    platform?: string;
    version?: string;
  } | null;
  const app = appKind(body?.app);
  const installId = cleanInstallId(body?.install_id);
  const platform = runPlatform(body?.platform);
  if (!app || !installId || !platform) {
    return reply(400, { status: "bad_request", message: "The running report was not understood." });
  }
  const saved = await recordSeen({
    app,
    installId,
    platform,
    version: cleanVersion(body?.version),
  });
  if (saved === "missing") {
    return reply(503, { status: "unavailable", message: "Running counts are not set up yet." });
  }
  if (saved !== "ok") {
    return reply(503, { status: "unavailable", message: "The running report could not be saved." });
  }
  return reply(200, { status: "ok" });
}
