import { DOWNLOAD_FILES, officeUnixFile, officeUnixUpstream } from "@/lib/downloads";
import { serveDownload } from "@/lib/serve-download";

export const dynamic = "force-dynamic";

export async function GET() {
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
