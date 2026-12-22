import { cronOk } from "@/lib/cron";
import { calendarDay } from "@/lib/meters";
import { applyDuePriceMoves } from "@/lib/office-billing";
import { saveBillingDay } from "@/lib/ops";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

/** Saves meter counts for every client whose billing day is today. */
export async function GET(request: Request) {
  if (!cronOk(request)) return new Response("Unauthorized", { status: 401 });
  const today = calendarDay();
  await saveBillingDay(createAdminClient(), today);
  const moved = await applyDuePriceMoves().catch((err) => {
    console.error("price move", err);
    return 0;
  });
  return Response.json({ ok: true, moved });
}
