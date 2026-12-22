import "server-only";

/** Vercel Cron sends Authorization: Bearer CRON_SECRET. */
export function cronOk(request: Request): boolean {
  const secret = process.env.CRON_SECRET;
  return Boolean(secret) && request.headers.get("authorization") === `Bearer ${secret}`;
}
