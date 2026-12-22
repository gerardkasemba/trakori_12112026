import { cronOk } from "@/lib/cron";
import { syncOfflineHosts } from "@/lib/ops";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

/** Office PCs that stopped checking in cannot report it themselves. */
export async function GET(request: Request) {
  if (!cronOk(request)) return new Response("Unauthorized", { status: 401 });
  await syncOfflineHosts(createAdminClient());
  return Response.json({ ok: true });
}
