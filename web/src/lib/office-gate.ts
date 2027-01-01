type HomepageKind = "office" | "field" | "coming";

/** Public office pages, downloads, and APIs that close when the Field or Coming Soon homepage is active. */
const OFFICE_PREFIXES = [
  "/about",
  "/pricing",
  "/join",
  "/office",
  "/account",
  "/dashboard",
  "/downloads/TraKoRi-Host-Setup.exe",
  "/downloads/TraKoRi-Host.pkg",
  "/downloads/TraKoRi-Host.zip",
  "/api/plans",
  "/api/trial",
  "/api/license",
  "/api/billing",
  "/api/drivers",
  "/api/scan-file",
] as const;

const FIELD_PREFIXES = [
  "/field",
  "/downloads/TraKoRi-Field-Setup.exe",
  "/downloads/TraKoRi-Field.pkg",
  "/downloads/TraKoRi-Field.zip",
] as const;

export const OFFICE_PUBLIC_PATHS = ["/", "/about", "/pricing", "/join", "/office/signup", "/field"] as const;
export const FIELD_PUBLIC_PATHS = ["/", "/field"] as const;
export const COMING_PUBLIC_PATHS = ["/"] as const;

export function officeSiteOpen(homepage: HomepageKind): boolean {
  return homepage === "office";
}

export function fieldSiteOpen(homepage: HomepageKind): boolean {
  return homepage !== "coming";
}

export function publicPathsFor(homepage: HomepageKind): readonly string[] {
  if (homepage === "coming") return COMING_PUBLIC_PATHS;
  if (homepage === "field") return FIELD_PUBLIC_PATHS;
  return OFFICE_PUBLIC_PATHS;
}

export function isOfficeDownloadPath(path: string): boolean {
  return path === "/downloads/TraKoRi-Host-Setup.exe" || path === "/downloads/TraKoRi-Host.pkg" || path === "/downloads/TraKoRi-Host.zip";
}

export function isOfficePublicPath(path: string): boolean {
  return OFFICE_PREFIXES.some((root) => path === root || path.startsWith(`${root}/`));
}

export function isFieldDownloadPath(path: string): boolean {
  return path === "/downloads/TraKoRi-Field-Setup.exe" || path === "/downloads/TraKoRi-Field.pkg" || path === "/downloads/TraKoRi-Field.zip";
}

export function isFieldPublicPath(path: string): boolean {
  return FIELD_PREFIXES.some((root) => path === root || path.startsWith(`${root}/`));
}

export function officeClosedDownloadMessage(path: string): string {
  if (path.endsWith(".pkg")) return "The office Mac download is not available.";
  if (path.endsWith(".zip")) return "The office Linux download is not available.";
  return "The office Windows download is not available.";
}

export function fieldClosedDownloadMessage(path: string): string {
  if (path.endsWith(".pkg")) return "The Field Tool Mac download is not available.";
  if (path.endsWith(".zip")) return "The Field Tool Linux download is not available.";
  return "The Field Tool Windows download is not available.";
}
