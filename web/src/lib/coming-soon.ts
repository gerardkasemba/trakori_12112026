import "server-only";

import { createAdminClient } from "@/lib/supabase/admin";

export type ComingSoonEmail = {
  id: string;
  email: string;
  created_at: string;
};

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function cleanComingSoonEmail(raw: unknown): string | null {
  const value = String(raw ?? "").trim().toLowerCase().slice(0, 120);
  return EMAIL.test(value) ? value : null;
}

function missingSchema(message: string): boolean {
  return /coming_soon_emails|schema cache|does not exist|column/i.test(message);
}

export async function saveComingSoonEmail(email: string): Promise<"ok" | "missing" | "bad"> {
  const cleaned = cleanComingSoonEmail(email);
  if (!cleaned) return "bad";
  try {
    const { error } = await createAdminClient().from("coming_soon_emails").insert({ email: cleaned });
    if (!error) return "ok";
    if (/duplicate|unique/i.test(error.message)) return "ok";
    return missingSchema(error.message) ? "missing" : "bad";
  } catch {
    return "bad";
  }
}

export async function loadComingSoonEmails(): Promise<{ schema: boolean; rows: ComingSoonEmail[] }> {
  try {
    const { data, error } = await createAdminClient()
      .from("coming_soon_emails")
      .select("id, email, created_at")
      .order("created_at", { ascending: false })
      .limit(500);
    if (error) return { schema: !missingSchema(error.message), rows: [] };
    return { schema: true, rows: (data ?? []) as ComingSoonEmail[] };
  } catch {
    return { schema: false, rows: [] };
  }
}
