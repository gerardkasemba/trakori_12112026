import { callerIp, reply } from "@/lib/host-api";
import { findPoolDriver, listPoolDrivers, signedPoolUrl } from "@/lib/driver-pool";
import { knownBrand } from "@/lib/driver-brands";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** The TraKoRi driver catalog. A brand query returns a short-lived download address. */
export async function GET(request: Request) {
  const brand = new URL(request.url).searchParams.get("brand")?.trim() ?? "";
  const ip = callerIp(request as never);
  if (tooMany(`drivers:${ip}`, brand ? 20 : 60, 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many driver requests. Wait a minute." });
  }
  try {
    const rows = await listPoolDrivers();
    if (!brand) {
      return reply(200, {
        drivers: rows.map((row) => ({
          brand: row.brand,
          label: row.label,
          filename: row.filename,
          bytes: row.bytes,
          updated: row.updated_at,
        })),
      });
    }
    if (!knownBrand(brand)) return reply(404, { status: "missing", message: "TraKoRi does not have that brand." });
    const row = findPoolDriver(rows, brand);
    if (!row) return reply(404, { status: "missing", message: "TraKoRi does not have that brand yet." });
    const url = await signedPoolUrl(row.storage_path);
    return reply(200, {
      brand: row.brand,
      label: row.label,
      filename: row.filename,
      bytes: row.bytes,
      updated: row.updated_at,
      url,
    });
  } catch (err) {
    console.error("drivers", err);
    return reply(503, { status: "unavailable", message: "The driver list could not be loaded." });
  }
}
