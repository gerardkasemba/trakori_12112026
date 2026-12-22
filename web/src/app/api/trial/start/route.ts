import { callerIp, readJson, reply } from "@/lib/host-api";
import { startTrial } from "@/lib/office-license";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  if (tooMany(`trial:${callerIp(request as never)}`, 30, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many trial starts. Wait an hour." });
  }
  const body = (await readJson(request as never)) as { pc_hash?: string; started?: string; email?: string; computer_name?: string; company_name?: string } | null;
  if (!body?.pc_hash) return reply(400, { status: "bad_request", message: "The trial request was not understood." });
  const result = await startTrial(
    String(body.pc_hash),
    String(body.started ?? ""),
    String(body.email ?? "").slice(0, 254),
    String(body.computer_name ?? "").slice(0, 120),
    String(body.company_name ?? "").slice(0, 160),
  );
  if ("error" in result) return reply(400, { status: "bad_request", message: result.error });
  return reply(200, { status: "ok", started: result.started, ends: result.ends, already: result.already, grace_days: result.graceDays, token: result.token });
}
