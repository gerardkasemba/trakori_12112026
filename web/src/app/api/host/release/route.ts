import { siteUrl } from "@/lib/env";
import { reply } from "@/lib/host-api";
import { officeSiteOpen } from "@/lib/office-gate";
import { loadSitePublic } from "@/lib/site-home";
import { createAdminClient } from "@/lib/supabase/admin";

function absoluteDownload(url: string): string {
  if (url.startsWith("/")) return `${siteUrl()}${url}`;
  return url;
}

export const dynamic = "force-dynamic";

/** The installer version office PCs should download. No secrets. */
export async function GET() {
  const [{ data, error }, site] = await Promise.all([
    createAdminClient().from("platform_settings").select("host_version").eq("id", 1).maybeSingle(),
    loadSitePublic(),
  ]);
  const version = !error && data?.host_version ? String(data.host_version) : "";
  const officeOpen = officeSiteOpen(site.homepage);
  return reply(200, {
    version,
    windows: officeOpen ? absoluteDownload(site.downloads.officeWindows) : "",
    mac: officeOpen ? absoluteDownload(site.downloads.officeUnix) : "",
  });
}
