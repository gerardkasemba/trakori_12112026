import "server-only";

import { NextResponse, type NextRequest } from "next/server";
import { clientAddress } from "@/lib/rate-limit";

/** How often an office PC checks in. The PC also reads this from each answer. */
export const CHECK_IN_SECONDS = 900;
const MAX_BODY_BYTES = 1_000_000;

export function reply(status: number, body: Record<string, unknown>) {
  return NextResponse.json(body, {
    status,
    headers: { "Cache-Control": "no-store" },
  });
}

/** The caller's public address. Prefer the platform's own header over a client-supplied list. */
export function callerIp(request: NextRequest): string {
  return clientAddress(request.headers);
}

/** The JSON body, or null when it is missing, too large or not JSON. */
export async function readJson(request: NextRequest): Promise<unknown | null> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY_BYTES) return null;
  const raw = await request.text();
  if (raw.length > MAX_BODY_BYTES) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}
