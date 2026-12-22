import type { NextRequest } from "next/server";
import { callerIp, readJson, reply } from "@/lib/host-api";
import { tooMany } from "@/lib/rate-limit";
import { beginScanDelivery, finishScanDelivery, readScanMailEvents, tenantFromHost } from "@/lib/scan-send";

export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  const body = (await readJson(request)) as Record<string, unknown> | null;
  if (!body) return reply(400, { status: "bad_request", message: "The scan was not understood." });
  const action = String(body.action || "start");
  const limitKey = action === "status" ? `scan-mail-status:${callerIp(request)}` : `scan-mail:${callerIp(request)}`;
  const limit = action === "status" ? 240 : 120;
  if (tooMany(limitKey, limit, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many scans. TraKoRi will try again." });
  }
  const tenant = await tenantFromHost(request, body);
  if (!tenant) return reply(401, { status: "unknown_host", message: "This PC is not known to TraKoRi Cloud yet." });
  try {
    if (action === "finish") {
      const result = await finishScanDelivery(tenant, String(body.delivery_id || ""));
      return reply(200, { status: "ok", sent: true, link: result.link, event: result.event });
    }
    if (action === "status") {
      const items = Array.isArray(body.items) ? body.items.filter((item) => item && typeof item === "object") as Record<string, unknown>[] : [];
      const events = await readScanMailEvents(tenant, items.map((item) => ({
        delivery_id: String(item.delivery_id || ""),
        filename: String(item.filename || ""),
        recipients: String(item.recipients || ""),
      })));
      return reply(200, { status: "ok", events });
    }
    const recipients = Array.isArray(body.recipients)
      ? body.recipients.map((item) => String(item).trim().toLowerCase()).filter((item) => item.includes("@"))
      : [];
    const started = await beginScanDelivery(tenant, String(body.filename || "scan.pdf"), Number(body.bytes || 0), recipients);
    return reply(200, { status: "ok", delivery_id: started.id, upload_url: started.uploadUrl, token: started.token });
  } catch (err) {
    const message = err instanceof Error ? err.message : "The scan could not be emailed.";
    return reply(400, { status: "bad_request", message });
  }
}
