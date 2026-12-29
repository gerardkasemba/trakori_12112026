import { DOWNLOAD_FILES, fieldUnixFile, fieldUnixUpstream } from "@/lib/downloads";
import { serveDownload } from "@/lib/serve-download";

export const dynamic = "force-dynamic";

export async function GET() {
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
