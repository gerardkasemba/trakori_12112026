import path from "path";
import {
  downloadFieldUnixUrl,
  downloadFieldWindowsUrl,
  downloadUnixUrl,
  downloadWindowsUrl,
} from "@/lib/env";

/** GitHub can store the published files. Customers download from this website. */
export const LATEST_RELEASE_BASE =
  "https://github.com/gerardkasemba/trakori_12112026/releases/latest/download";

export const DOWNLOAD_FILES = {
  officeWindows: "TraKoRi-Host-Setup.exe",
  officeMac: "TraKoRi-Host.pkg",
  officeUnix: "TraKoRi-Host.zip",
  fieldWindows: "TraKoRi-Field-Setup.exe",
  fieldMac: "TraKoRi-Field.pkg",
  fieldUnix: "TraKoRi-Field.zip",
} as const;

export function latestReleaseUrl(filename: string): string {
  return `${LATEST_RELEASE_BASE}/${filename}`;
}

export function websiteDownload(filename: string): string {
  return `/downloads/${filename}`;
}

function hostFile(...parts: string[]): string {
  return path.join(process.cwd(), "..", "host", ...parts);
}

function upstreamUrl(saved: string, filename: string): string {
  const value = saved.trim();
  if (value.startsWith("http://") || value.startsWith("https://")) return value;
  return latestReleaseUrl(filename);
}

/** Office installer. A technician uses the Field Tool download instead. */
export function officeWindowsDownload(): string {
  return websiteDownload(DOWNLOAD_FILES.officeWindows);
}

export function officeMacDownload(): string {
  return websiteDownload(DOWNLOAD_FILES.officeMac);
}

export function officeUnixDownload(): string {
  return websiteDownload(DOWNLOAD_FILES.officeUnix);
}

export function fieldWindowsDownload(): string {
  return websiteDownload(DOWNLOAD_FILES.fieldWindows);
}

export function fieldMacDownload(): string {
  return websiteDownload(DOWNLOAD_FILES.fieldMac);
}

export function fieldUnixDownload(): string {
  return websiteDownload(DOWNLOAD_FILES.fieldUnix);
}

export function officeWindowsFile(): string {
  return hostFile("dist", DOWNLOAD_FILES.officeWindows);
}

export function officeMacFile(): string {
  return hostFile("website", DOWNLOAD_FILES.officeMac);
}

export function officeUnixFile(): string {
  return hostFile("website", DOWNLOAD_FILES.officeUnix);
}

export function fieldWindowsFile(): string {
  return hostFile("dist", DOWNLOAD_FILES.fieldWindows);
}

export function fieldMacFile(): string {
  return hostFile("website", DOWNLOAD_FILES.fieldMac);
}

export function fieldUnixFile(): string {
  return hostFile("website", DOWNLOAD_FILES.fieldUnix);
}

export function officeWindowsUpstream(): string {
  return upstreamUrl(downloadWindowsUrl(), DOWNLOAD_FILES.officeWindows);
}

export function officeMacUpstream(): string {
  return latestReleaseUrl(DOWNLOAD_FILES.officeMac);
}

export function officeUnixUpstream(): string {
  return upstreamUrl(downloadUnixUrl(), DOWNLOAD_FILES.officeUnix);
}

export function fieldWindowsUpstream(): string {
  return upstreamUrl(downloadFieldWindowsUrl(), DOWNLOAD_FILES.fieldWindows);
}

export function fieldMacUpstream(): string {
  return latestReleaseUrl(DOWNLOAD_FILES.fieldMac);
}

export function fieldUnixUpstream(): string {
  return upstreamUrl(downloadFieldUnixUrl(), DOWNLOAD_FILES.fieldUnix);
}

/** A saved GitHub latest-release link still belongs on this website. */
export function customerDownloadUrl(saved: string, websitePath: string): string {
  const value = saved.trim();
  if (!value) return websitePath;
  if (value.includes("/releases/latest/download/")) return websitePath;
  return value;
}
