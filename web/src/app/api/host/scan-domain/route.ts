import type { NextRequest } from "next/server";
import { callerIp, readJson, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";
import { checkManagedFrom, checkOfficeDomain, officeSmtp, removeOfficeDomain, saveFromDisplay, saveManagedFrom, senderView, startOfficeDomain, tenantFromHost } from "@/lib/scan-send";

export const dynamic = "force-dynamic";

async function tenantOf(request: NextRequest) {
  const body = (await readJson(request)) as Record<string, unknown> | null;
  if (!body) return { body: null, tenant: null };
  const tenant = await tenantFromHost(request, body);
  return { body, tenant };
}

export async function POST(request: NextRequest) {
  const { body, tenant } = await tenantOf(request);
  const action = String(body?.action || "status");
  const ip = callerIp(request);
  const limited = action === "status"
    ? tooMany(`scan-domain-status:${ip}`, 600, 60 * 60_000)
    : tooMany(`scan-domain:${ip}`, 80, 60 * 60_000);
  if (limited) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  if (!tenant) return reply(401, { status: "unknown_host", message: "This PC is not known to TraKoRi Cloud yet." });
  try {
    if (action === "start") {
      const view = await startOfficeDomain(tenant, String(body?.domain || ""));
      return reply(200, { status: "ok", sender: view });
    }
    if (action === "check") {
      const view = await checkOfficeDomain(tenant);
      return reply(200, { status: "ok", sender: view });
    }
    if (action === "remove") {
      const view = await removeOfficeDomain(tenant);
      return reply(200, { status: "ok", sender: view });
    }
    if (action === "managed-from") {
      const view = await saveManagedFrom(tenant, String(body?.local || body?.domain || ""), String(body?.display || ""));
      return reply(200, { status: "ok", sender: view });
    }
    if (action === "from-display") {
      const view = await saveFromDisplay(tenant, String(body?.display || ""));
      return reply(200, { status: "ok", sender: view });
    }
    if (action === "managed-from-check") {
      const checked = await checkManagedFrom(tenant, String(body?.local || body?.domain || ""));
      return reply(200, { status: "ok", ...checked });
    }
    if (action === "smtp") {
      const smtp = await officeSmtp(tenant);
      const view = await senderView(tenant);
      return reply(200, { status: "ok", sender: view, smtp });
    }
    const view = await senderView(tenant);
    return reply(200, { status: "ok", sender: view });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Scan sending could not be updated.";
    return reply(400, { status: "bad_request", message });
  }
}
