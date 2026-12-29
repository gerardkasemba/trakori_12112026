import { readFile } from "fs/promises";
import { recordDownload, type AppKind, type DownloadPlatform } from "@/lib/app-usage";

export async function serveDownload({
  filename,
  localFile,
  upstream,
  contentType,
  missing,
  app,
  platform,
}: {
  filename: string;
  localFile: string;
  upstream: string;
  contentType: string;
  missing: string;
  app: AppKind;
  platform: DownloadPlatform;
}): Promise<Response> {
  try {
    const data = await readFile(localFile);
    await recordDownload(app, platform);
    return fileResponse(data, filename, contentType);
  } catch {
    // The deployed site may not have the local build. Fetch the newest published file.
  }
  try {
    const answer = await fetch(upstream, { redirect: "follow", cache: "no-store" });
    if (!answer.ok || !answer.body) {
      return new Response(missing, { status: 404 });
    }
    await recordDownload(app, platform);
    return new Response(answer.body, {
      headers: {
        "Content-Type": contentType,
        "Content-Disposition": `attachment; filename="${filename}"`,
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return new Response(missing, { status: 404 });
  }
}

function fileResponse(data: BodyInit, filename: string, contentType: string): Response {
  return new Response(data, {
    headers: {
      "Content-Type": contentType,
      "Content-Disposition": `attachment; filename="${filename}"`,
      "Cache-Control": "no-store",
    },
  });
}
