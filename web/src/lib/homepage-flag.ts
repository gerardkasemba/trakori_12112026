type HomepageKind = "office" | "field" | "coming";

/** Current public homepage. Missing settings keep the office homepage, the original default. */
export async function currentHomepage(): Promise<HomepageKind> {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!url || !key) return "office";
  try {
    const answer = await fetch(`${url}/rest/v1/platform_settings?id=eq.1&select=homepage`, {
      headers: { apikey: key, Authorization: `Bearer ${key}` },
      cache: "no-store",
    });
    if (!answer.ok) return "office";
    const rows = (await answer.json()) as Array<{ homepage?: unknown }>;
    if (rows[0]?.homepage === "field") return "field";
    if (rows[0]?.homepage === "coming") return "coming";
    return "office";
  } catch {
    return "office";
  }
}
