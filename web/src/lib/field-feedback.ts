import "server-only";

import { createAdminClient } from "@/lib/supabase/admin";

export type FieldFeedback = {
  id: string;
  name: string;
  email: string;
  message: string;
  platform: string;
  version: string;
  created_at: string;
};

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function cleanFeedbackName(raw: unknown): string {
  return String(raw ?? "").trim().slice(0, 80);
}

export function cleanFeedbackEmail(raw: unknown): string | null {
  const value = String(raw ?? "").trim().slice(0, 120);
  if (!value) return "";
  return EMAIL.test(value) ? value : null;
}

export function cleanFeedbackMessage(raw: unknown): string {
  return String(raw ?? "").trim().slice(0, 2000);
}

export function cleanFeedbackPlatform(raw: unknown): string {
  const value = String(raw ?? "").trim().toLowerCase();
  return value === "windows" || value === "mac" || value === "linux" ? value : "";
}

export function cleanFeedbackVersion(raw: unknown): string {
  return String(raw ?? "").trim().slice(0, 40);
}

function missingSchema(message: string): boolean {
  return /field_feedback|schema cache|does not exist|column/i.test(message);
}

export async function saveFieldFeedback(input: {
  name: string;
  email: string;
  message: string;
  platform: string;
  version: string;
}): Promise<"ok" | "missing" | "bad"> {
  const message = cleanFeedbackMessage(input.message);
  const email = cleanFeedbackEmail(input.email);
  if (message.length < 8 || email == null) return "bad";
  try {
    const { error } = await createAdminClient().from("field_feedback").insert({
      name: cleanFeedbackName(input.name),
      email,
      message,
      platform: cleanFeedbackPlatform(input.platform),
      version: cleanFeedbackVersion(input.version),
    });
    if (error) return missingSchema(error.message) ? "missing" : "bad";
    return "ok";
  } catch {
    return "bad";
  }
}

export async function loadFieldFeedback(): Promise<{ schema: boolean; rows: FieldFeedback[] }> {
  try {
    const { data, error } = await createAdminClient()
      .from("field_feedback")
      .select("id, name, email, message, platform, version, created_at")
      .order("created_at", { ascending: false })
      .limit(200);
    if (error) return { schema: !missingSchema(error.message), rows: [] };
    return { schema: true, rows: (data ?? []) as FieldFeedback[] };
  } catch {
    return { schema: false, rows: [] };
  }
}

export async function countFieldFeedback(): Promise<{ schema: boolean; count: number }> {
  try {
    const { count, error } = await createAdminClient()
      .from("field_feedback")
      .select("id", { count: "exact", head: true });
    if (error) return { schema: !missingSchema(error.message), count: 0 };
    return { schema: true, count: count ?? 0 };
  } catch {
    return { schema: false, count: 0 };
  }
}
