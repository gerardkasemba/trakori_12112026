import { DOWNLOAD_FILES, officeWindowsFile, officeWindowsUpstream } from "@/lib/downloads";
import { officeClosedDownloadMessage, officeSiteOpen } from "@/lib/office-gate";
import { serveDownload } from "@/lib/serve-download";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function GET() {
  const site = await loadSitePublic();
  if (!officeSiteOpen(site.homepage)) {
    return new Response(officeClosedDownloadMessage("/downloads/TraKoRi-Host-Setup.exe"), { status: 404 });
  }
  return serveDownload({
    filename: DOWNLOAD_FILES.officeWindows,
    localFile: officeWindowsFile(),
    upstream: officeWindowsUpstream(),
    contentType: "application/octet-stream",
    missing: "The office Windows download is not available yet.",
    app: "office",
    platform: "windows",
  });
}
