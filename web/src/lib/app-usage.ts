import "server-only";

import { createAdminClient } from "@/lib/supabase/admin";

export type AppKind = "office" | "field";
export type DownloadPlatform = "windows" | "unix";
export type RunPlatform = "windows" | "mac" | "linux";

/** Office stays on. After 45 minutes without a report, it is not running. */
export const OFFICE_RUNNING_MS = 45 * 60_000;
/** The Field Tool is open for a visit. After 15 minutes without a report, it is not running. */
export const FIELD_RUNNING_MS = 15 * 60_000;

export type AppUsage = {
  schema: boolean;
  downloads: {
    office: number;
    field: number;
    officeWindows: number;
    officeUnix: number;
    fieldWindows: number;
    fieldUnix: number;
    last7Days: number;
  };
  running: {
    office: number;
    field: number;
  };
  opened: {
    office: number;
    field: number;
  };
};

const EMPTY: AppUsage = {
  schema: false,
  downloads: {
    office: 0,
    field: 0,
    officeWindows: 0,
    officeUnix: 0,
    fieldWindows: 0,
    fieldUnix: 0,
    last7Days: 0,
  },
  running: { office: 0, field: 0 },
  opened: { office: 0, field: 0 },
};

export function appKind(raw: unknown): AppKind | "" {
  return raw === "office" || raw === "field" ? raw : "";
}

export function downloadPlatform(raw: unknown): DownloadPlatform | "" {
  return raw === "windows" || raw === "unix" ? raw : "";
}

export function runPlatform(raw: unknown): RunPlatform | "" {
  return raw === "windows" || raw === "mac" || raw === "linux" ? raw : "";
}

/** A PC hash or a Field Tool install id. Dashes in a UUID are dropped. */
export function cleanInstallId(raw: unknown): string {
  const value = String(raw ?? "").trim().toLowerCase().replace(/-/g, "");
  return /^[a-f0-9]{32,64}$/.test(value) ? value : "";
}

export function cleanVersion(raw: unknown): string {
  return String(raw ?? "").trim().slice(0, 40);
}

function missingSchema(message: string): boolean {
  return /app_downloads|app_runs|schema cache|does not exist|column/i.test(message);
}

async function countRows(
  table: "app_downloads" | "app_runs",
  filters: Record<string, string>,
  since?: string,
): Promise<{ count: number; missing: boolean }> {
  let query = createAdminClient().from(table).select("id", { count: "exact", head: true });
  for (const [column, value] of Object.entries(filters)) query = query.eq(column, value);
  if (since) query = query.gte(table === "app_downloads" ? "downloaded_at" : "last_seen_at", since);
  const { count, error } = await query;
  if (error) return { count: 0, missing: missingSchema(error.message) };
  return { count: count ?? 0, missing: false };
}

/** Record one successful website download. A missing table must not stop the file. */
export async function recordDownload(app: AppKind, platform: DownloadPlatform): Promise<void> {
  try {
    const { error } = await createAdminClient().from("app_downloads").insert({ app, platform });
    if (error && !missingSchema(error.message)) console.error("download count", error.message);
  } catch (err) {
    console.error("download count", err);
  }
}

/** One install checking in. The same install updates its last seen time. */
export async function recordSeen(input: {
  app: AppKind;
  installId: string;
  platform: string;
  version: string;
}): Promise<"ok" | "missing" | "bad"> {
  const installId = cleanInstallId(input.installId);
  if (!installId) return "bad";
  const now = new Date().toISOString();
  const admin = createAdminClient();
  const { data, error } = await admin
    .from("app_runs")
    .select("id")
    .eq("app", input.app)
    .eq("install_id", installId)
    .maybeSingle();
  if (error) return missingSchema(error.message) ? "missing" : "bad";
  if (data?.id) {
    const updated = await admin
      .from("app_runs")
      .update({
        last_seen_at: now,
        platform: input.platform,
        version: input.version,
      })
      .eq("id", data.id);
    if (updated.error) return missingSchema(updated.error.message) ? "missing" : "bad";
    return "ok";
  }
  const inserted = await admin.from("app_runs").insert({
    app: input.app,
    install_id: installId,
    platform: input.platform,
    version: input.version,
    first_seen_at: now,
    last_seen_at: now,
  });
  if (inserted.error) return missingSchema(inserted.error.message) ? "missing" : "bad";
  return "ok";
}

export async function loadAppUsage(): Promise<AppUsage> {
  const weekAgo = new Date(Date.now() - 7 * 24 * 60 * 60_000).toISOString();
  const officeSince = new Date(Date.now() - OFFICE_RUNNING_MS).toISOString();
  const fieldSince = new Date(Date.now() - FIELD_RUNNING_MS).toISOString();
  try {
    const [
      office,
      field,
      officeWindows,
      officeUnix,
      fieldWindows,
      fieldUnix,
      last7Days,
      officeRunning,
      fieldRunning,
      officeOpened,
      fieldOpened,
    ] = await Promise.all([
      countRows("app_downloads", { app: "office" }),
      countRows("app_downloads", { app: "field" }),
      countRows("app_downloads", { app: "office", platform: "windows" }),
      countRows("app_downloads", { app: "office", platform: "unix" }),
      countRows("app_downloads", { app: "field", platform: "windows" }),
      countRows("app_downloads", { app: "field", platform: "unix" }),
      countRows("app_downloads", {}, weekAgo),
      countRows("app_runs", { app: "office" }, officeSince),
      countRows("app_runs", { app: "field" }, fieldSince),
      countRows("app_runs", { app: "office" }),
      countRows("app_runs", { app: "field" }),
    ]);
    if ([office, field, officeWindows, officeUnix, fieldWindows, fieldUnix, last7Days, officeRunning, fieldRunning, officeOpened, fieldOpened].some((row) => row.missing)) {
      return EMPTY;
    }
    return {
      schema: true,
      downloads: {
        office: office.count,
        field: field.count,
        officeWindows: officeWindows.count,
        officeUnix: officeUnix.count,
        fieldWindows: fieldWindows.count,
        fieldUnix: fieldUnix.count,
        last7Days: last7Days.count,
      },
      running: { office: officeRunning.count, field: fieldRunning.count },
      opened: { office: officeOpened.count, field: fieldOpened.count },
    };
  } catch {
    return EMPTY;
  }
}
