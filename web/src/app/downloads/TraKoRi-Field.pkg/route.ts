import { DOWNLOAD_FILES, fieldMacFile, fieldMacUpstream } from "@/lib/downloads";
import { fieldClosedDownloadMessage, fieldSiteOpen } from "@/lib/office-gate";
import { serveDownload } from "@/lib/serve-download";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function GET() {
  const site = await loadSitePublic();
  if (!fieldSiteOpen(site.homepage)) {
    return new Response(fieldClosedDownloadMessage("/downloads/TraKoRi-Field.pkg"), { status: 404 });
  }
  return serveDownload({
    filename: DOWNLOAD_FILES.fieldMac,
    localFile: fieldMacFile(),
    upstream: fieldMacUpstream(),
    contentType: "application/octet-stream",
    missing: "The Field Tool Mac download is not available yet.",
    app: "field",
    platform: "unix",
  });
}
