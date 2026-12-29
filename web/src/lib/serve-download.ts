import { readFile } from "fs/promises";

export async function serveDownload({
  filename,
  localFile,
  upstream,
  contentType,
  missing,
}: {
  filename: string;
  localFile: string;
  upstream: string;
  contentType: string;
  missing: string;
}): Promise<Response> {
  try {
    const data = await readFile(localFile);
    return fileResponse(data, filename, contentType);
  } catch {
    // The deployed site may not have the local build. Fetch the newest published file.
  }
  try {
    const answer = await fetch(upstream, { redirect: "follow", cache: "no-store" });
    if (!answer.ok || !answer.body) {
      return new Response(missing, { status: 404 });
    }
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
