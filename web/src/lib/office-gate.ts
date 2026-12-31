type HomepageKind = "office" | "field";

/** Public office pages, downloads, and APIs that close when the Field homepage is active. */
const OFFICE_PREFIXES = [
  "/about",
  "/pricing",
  "/join",
  "/office",
  "/account",
  "/dashboard",
  "/downloads/TraKoRi-Host-Setup.exe",
  "/downloads/TraKoRi-Host.zip",
  "/api/plans",
  "/api/trial",
  "/api/license",
  "/api/billing",
  "/api/drivers",
  "/api/scan-file",
] as const;

export const OFFICE_PUBLIC_PATHS = ["/", "/about", "/pricing", "/join", "/office/signup", "/field"] as const;
export const FIELD_PUBLIC_PATHS = ["/", "/field"] as const;

export function officeSiteOpen(homepage: HomepageKind): boolean {
  return homepage !== "field";
}

export function publicPathsFor(homepage: HomepageKind): readonly string[] {
  return officeSiteOpen(homepage) ? OFFICE_PUBLIC_PATHS : FIELD_PUBLIC_PATHS;
}

export function isOfficeDownloadPath(path: string): boolean {
  return path === "/downloads/TraKoRi-Host-Setup.exe" || path === "/downloads/TraKoRi-Host.zip";
}

export function isOfficePublicPath(path: string): boolean {
  return OFFICE_PREFIXES.some((root) => path === root || path.startsWith(`${root}/`));
}

export function officeClosedDownloadMessage(path: string): string {
  return path.endsWith(".zip")
    ? "The office Mac and Linux download is not available."
    : "The office Windows download is not available.";
}
