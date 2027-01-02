import "server-only";

const MAX_BODY = 4_000_000;

export function brandServiceUrl(): string {
  return (process.env.TRAKORI_BRAND_URL || "http://127.0.0.1:8094").replace(/\/+$/, "");
}

export function brandServiceToken(): string {
  return (process.env.TRAKORI_BRAND_TOKEN || "").trim();
}

export async function readBrandJson(request: Request): Promise<unknown | null> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_BODY) return null;
  const raw = await request.text();
  if (raw.length > MAX_BODY) return null;
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export async function callBrandService(path: string, body: unknown): Promise<{ status: number; payload: Record<string, unknown> }> {
  const token = brandServiceToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "application/json",
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  const answer = await fetch(`${brandServiceUrl()}${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
  });
  const payload = (await answer.json().catch(() => ({}))) as Record<string, unknown>;
  return { status: answer.status, payload };
}
