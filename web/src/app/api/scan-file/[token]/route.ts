import { NextResponse, type NextRequest } from "next/server";
import { readScanLink } from "@/lib/scan-send";

export const dynamic = "force-dynamic";

export async function GET(_request: NextRequest, context: { params: Promise<{ token: string }> }) {
  const { token } = await context.params;
  const file = await readScanLink(token);
  if (!file) {
    return NextResponse.json({ status: "gone", message: "That scan link has expired." }, { status: 404, headers: { "Cache-Control": "no-store" } });
  }
  return new NextResponse(new Uint8Array(file.bytes), {
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Disposition": `attachment; filename="${file.filename.replace(/"/g, "")}"`,
      "Cache-Control": "no-store",
    },
  });
}
