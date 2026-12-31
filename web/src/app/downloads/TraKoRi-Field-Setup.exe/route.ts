import { DOWNLOAD_FILES, fieldWindowsFile, fieldWindowsUpstream } from "@/lib/downloads";
import { fieldClosedDownloadMessage, fieldSiteOpen } from "@/lib/office-gate";
import { serveDownload } from "@/lib/serve-download";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function GET() {
  const site = await loadSitePublic();
  if (!fieldSiteOpen(site.homepage)) {
    return new Response(fieldClosedDownloadMessage("/downloads/TraKoRi-Field-Setup.exe"), { status: 404 });
  }
  return serveDownload({
    filename: DOWNLOAD_FILES.fieldWindows,
    localFile: fieldWindowsFile(),
    upstream: fieldWindowsUpstream(),
    contentType: "application/octet-stream",
    missing: "The Field Tool Windows download is not available yet.",
    app: "field",
    platform: "windows",
  });
}
