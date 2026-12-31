import { DOWNLOAD_FILES, fieldUnixFile, fieldUnixUpstream } from "@/lib/downloads";
import { fieldClosedDownloadMessage, fieldSiteOpen } from "@/lib/office-gate";
import { serveDownload } from "@/lib/serve-download";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function GET() {
  const site = await loadSitePublic();
  if (!fieldSiteOpen(site.homepage)) {
    return new Response(fieldClosedDownloadMessage("/downloads/TraKoRi-Field.zip"), { status: 404 });
  }
  return serveDownload({
    filename: DOWNLOAD_FILES.fieldUnix,
    localFile: fieldUnixFile(),
    upstream: fieldUnixUpstream(),
    contentType: "application/zip",
    missing: "The Field Tool Mac and Linux download is not available yet.",
    app: "field",
    platform: "unix",
  });
}
