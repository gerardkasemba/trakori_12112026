import type { NextRequest } from "next/server";
import { bearerToken, hashHostToken } from "@/lib/codes";
import { reply } from "@/lib/host-api";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

/** The office ends the dealer connection from its own TraKoRi settings. */
export async function POST(request: NextRequest) {
  const token = bearerToken(request.headers.get("authorization"));
  if (!token) {
    return reply(200, { status: "ok" });
  }
  const { error } = await createAdminClient().rpc("host_unpair", { p_token_hash: hashHostToken(token) });
  if (error) {
    console.error("host_unpair failed", error);
    return reply(503, { status: "unavailable", message: "TraKoRi Cloud is not answering. Try again." });
  }
  return reply(200, { status: "ok" });
}
