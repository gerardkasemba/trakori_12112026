// Environment settings. Read lazily so `next build` works without secrets.

function required(name: string): string {
  const value = process.env[name];
  if (!value) {
    throw new Error(`${name} is not set. Copy web/.env.example to web/.env.local, or add it in Vercel.`);
  }
  return value;
}

export function supabaseUrl(): string {
  return required("NEXT_PUBLIC_SUPABASE_URL");
}

export function supabaseAnonKey(): string {
  return required("NEXT_PUBLIC_SUPABASE_ANON_KEY");
}

export function serviceRoleKey(): string {
  return required("SUPABASE_SERVICE_ROLE_KEY");
}

export function accessCodePepper(): string {
  const value = required("ACCESS_CODE_PEPPER");
  if (value.length < 32) {
    throw new Error("ACCESS_CODE_PEPPER must be at least 32 characters.");
  }
  return value;
}

export function siteUrl(): string {
  return (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3000").replace(/\/+$/, "");
}

export function downloadWindowsUrl(): string {
  return process.env.NEXT_PUBLIC_DOWNLOAD_WINDOWS_URL || "";
}

export function downloadUnixUrl(): string {
  return process.env.NEXT_PUBLIC_DOWNLOAD_UNIX_URL || "";
}

export function downloadFieldWindowsUrl(): string {
  return process.env.NEXT_PUBLIC_DOWNLOAD_FIELD_WINDOWS_URL || "";
}

export function downloadFieldUnixUrl(): string {
  return process.env.NEXT_PUBLIC_DOWNLOAD_FIELD_UNIX_URL || "";
}
