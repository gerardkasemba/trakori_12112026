import { DOWNLOAD_FILES, officeMacFile, officeMacUpstream } from "@/lib/downloads";
import { officeClosedDownloadMessage, officeSiteOpen } from "@/lib/office-gate";
import { serveDownload } from "@/lib/serve-download";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function GET() {
  const site = await loadSitePublic();
  if (!officeSiteOpen(site.homepage)) {
    return new Response(officeClosedDownloadMessage("/downloads/TraKoRi-Host.pkg"), { status: 404 });
  }
  return serveDownload({
    filename: DOWNLOAD_FILES.officeMac,
    localFile: officeMacFile(),
    upstream: officeMacUpstream(),
    contentType: "application/octet-stream",
    missing: "The office Mac download is not available yet.",
    app: "office",
    platform: "unix",
  });
}
