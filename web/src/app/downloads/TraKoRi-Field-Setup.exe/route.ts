import { DOWNLOAD_FILES, fieldWindowsFile, fieldWindowsUpstream } from "@/lib/downloads";
import { serveDownload } from "@/lib/serve-download";

export const dynamic = "force-dynamic";

export async function GET() {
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
