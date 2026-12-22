import { readJson, reply } from "@/lib/host-api";
import { deactivateLicense } from "@/lib/office-license";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  const body = (await readJson(request as never)) as { license_id?: string; pc_hash?: string } | null;
  if (!body?.license_id || !body.pc_hash) return reply(400, { status: "bad_request", message: "The request was not understood." });
  await deactivateLicense(body.license_id, body.pc_hash);
  return reply(200, { status: "ok" });
}
