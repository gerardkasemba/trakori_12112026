import { cronOk } from "@/lib/cron";
import { sendDailySummaries } from "@/lib/ops";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  if (!cronOk(request)) return new Response("Unauthorized", { status: 401 });
  await sendDailySummaries(createAdminClient());
  return Response.json({ ok: true });
}
