import { readJson, reply } from "@/lib/host-api";
import { refreshLicense } from "@/lib/office-license";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const body = (await readJson(request as never)) as { license_id?: string; pc_hash?: string } | null;
  if (!body?.license_id || !body.pc_hash) return reply(400, { status: "bad_request", message: "The refresh was not understood." });
  try {
    const result = await refreshLicense(body.license_id, body.pc_hash);
    if (result.status !== "ok") return reply(409, result);
    return reply(200, result);
  } catch (err) {
    console.error("license refresh", err);
    return reply(503, { status: "unavailable", message: "The license could not be refreshed." });
  }
}
