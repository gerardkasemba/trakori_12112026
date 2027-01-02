import { reply } from "@/lib/host-api";

export const dynamic = "force-dynamic";

/** Earlier Field Tools asked here for a free key. Technicians now sign in with their email. */
export async function POST() {
  return reply(403, {
    status: "refused",
    message: "Download the latest Field Tool, then sign in with your email.",
  });
}
