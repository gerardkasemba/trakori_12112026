import "server-only";

import {
  customerDownloadUrl,
  fieldMacDownload,
  fieldUnixDownload,
  fieldWindowsDownload,
  officeMacDownload,
  officeUnixDownload,
  officeWindowsDownload,
} from "@/lib/downloads";
import { createAdminClient } from "@/lib/supabase/admin";

export type HomepageKind = "office" | "field" | "coming";

export type SiteDownloads = {
  officeWindows: string;
  officeMac: string;
  officeUnix: string;
  fieldWindows: string;
  fieldMac: string;
  fieldUnix: string;
};

export type FieldNotice = {
  id: string;
  title: string;
  body: string;
  active: boolean;
  created_at: string;
};

export type SitePublic = {
  homepage: HomepageKind;
  downloads: SiteDownloads;
  schema: boolean;
};

const DOWNLOAD_COLUMNS =
  "homepage, download_office_windows, download_office_unix, download_field_windows, download_field_unix";

/** A download button may point at this site or at an http(s) file. Empty keeps the fallback. */
export function cleanDownloadUrl(raw: string): string | null {
  const value = raw.trim();
  if (!value) return "";
  if (value.length > 500) return null;
  if (value.startsWith("/") && !value.startsWith("//") && !value.includes("\\") && !value.includes(" ")) {
    return value;
  }
  try {
    const url = new URL(value);
    if (url.protocol === "http:" || url.protocol === "https:") return url.toString();
  } catch {
    return null;
  }
  return null;
}

export function homepageOf(raw: unknown): HomepageKind {
  if (raw === "field") return "field";
  if (raw === "coming") return "coming";
  return "office";
}

function fallbackDownloads(): SiteDownloads {
  return {
    officeWindows: officeWindowsDownload(),
    officeMac: officeMacDownload(),
    officeUnix: officeUnixDownload(),
    fieldWindows: fieldWindowsDownload(),
    fieldMac: fieldMacDownload(),
    fieldUnix: fieldUnixDownload(),
  };
}

function pickUrl(saved: unknown, fallback: string): string {
  const cleaned = cleanDownloadUrl(String(saved ?? ""));
  if (!cleaned) return fallback;
  return customerDownloadUrl(cleaned, fallback);
}

export async function loadSitePublic(): Promise<SitePublic> {
  const fallback = fallbackDownloads();
  try {
    const { data, error } = await createAdminClient()
      .from("platform_settings")
      .select(DOWNLOAD_COLUMNS)
      .eq("id", 1)
      .maybeSingle();
    if (error || !data) {
      const missing = Boolean(error && /homepage|download_|column|schema cache/i.test(error.message));
      return { homepage: "office", downloads: fallback, schema: !missing };
    }
    return {
      homepage: homepageOf(data.homepage),
      downloads: {
        officeWindows: pickUrl(data.download_office_windows, fallback.officeWindows),
        officeMac: fallback.officeMac,
        officeUnix: pickUrl(data.download_office_unix, fallback.officeUnix),
        fieldWindows: pickUrl(data.download_field_windows, fallback.fieldWindows),
        fieldMac: fallback.fieldMac,
        fieldUnix: pickUrl(data.download_field_unix, fallback.fieldUnix),
      },
      schema: true,
    };
  } catch {
    return { homepage: "office", downloads: fallback, schema: false };
  }
}

export async function loadFieldNotices(activeOnly = true): Promise<{ notices: FieldNotice[]; schema: boolean }> {
  try {
    let query = createAdminClient()
      .from("field_notices")
      .select("id, title, body, active, created_at")
      .order("created_at", { ascending: false })
      .limit(40);
    if (activeOnly) query = query.eq("active", true);
    const { data, error } = await query;
    if (error) return { notices: [], schema: !/field_notices|schema cache|does not exist/i.test(error.message) };
    return {
      notices: (data ?? []).map((row) => ({
        id: String(row.id),
        title: String(row.title ?? ""),
        body: String(row.body ?? ""),
        active: Boolean(row.active),
        created_at: String(row.created_at ?? ""),
      })),
      schema: true,
    };
  } catch {
    return { notices: [], schema: false };
  }
}

export function savedDownloadUrls(row: Record<string, unknown> | null): SiteDownloads {
  return {
    officeWindows: String(row?.download_office_windows ?? ""),
    officeMac: "",
    officeUnix: String(row?.download_office_unix ?? ""),
    fieldWindows: String(row?.download_field_windows ?? ""),
    fieldMac: "",
    fieldUnix: String(row?.download_field_unix ?? ""),
  };
}

export function envDownloadHints(): SiteDownloads {
  return fallbackDownloads();
}
