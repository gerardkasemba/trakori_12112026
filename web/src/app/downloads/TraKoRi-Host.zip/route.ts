import { DOWNLOAD_FILES, officeUnixFile, officeUnixUpstream } from "@/lib/downloads";
import { officeClosedDownloadMessage, officeSiteOpen } from "@/lib/office-gate";
import { serveDownload } from "@/lib/serve-download";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function GET() {
  const site = await loadSitePublic();
  if (!officeSiteOpen(site.homepage)) {
    return new Response(officeClosedDownloadMessage("/downloads/TraKoRi-Host.zip"), { status: 404 });
  }
  return serveDownload({
    filename: DOWNLOAD_FILES.officeUnix,
    localFile: officeUnixFile(),
    upstream: officeUnixUpstream(),
    contentType: "application/zip",
    missing: "The office Mac and Linux download is not available yet.",
    app: "office",
    platform: "unix",
  });
}
