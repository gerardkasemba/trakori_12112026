import type { NextRequest } from "next/server";
import { brandProxy } from "@/lib/brand-proxy";

export const dynamic = "force-dynamic";
export const maxDuration = 30;

export async function POST(request: NextRequest) {
  return brandProxy(request, "/v1/start");
}
