import { DOWNLOAD_FILES, officeWindowsFile, officeWindowsUpstream } from "@/lib/downloads";
import { serveDownload } from "@/lib/serve-download";

export const dynamic = "force-dynamic";

export async function GET() {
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
