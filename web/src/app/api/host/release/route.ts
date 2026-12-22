import { downloadUnixUrl, downloadWindowsUrl } from "@/lib/env";
import { reply } from "@/lib/host-api";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";

/** The installer version office PCs should download. No secrets. */
export async function GET() {
  const { data, error } = await createAdminClient().from("platform_settings").select("host_version").eq("id", 1).maybeSingle();
  const version = !error && data?.host_version ? String(data.host_version) : "";
  return reply(200, {
    version,
    windows: downloadWindowsUrl(),
    mac: downloadUnixUrl(),
  });
}
