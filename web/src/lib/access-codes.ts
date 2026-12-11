import "server-only";

import { ACCESS_CODE_DAYS, accessCodeHint, hashAccessCode, newAccessCode } from "@/lib/codes";
import { createAdminClient } from "@/lib/supabase/admin";

/**
 * Give a client a new one-time access code. Any older unused code stops working.
 * Call only after a Row Level Security read has shown the client belongs to the dealer.
 */
export async function issueAccessCode(clientId: string): Promise<{ code: string; expiresAt: string }> {
  const code = newAccessCode();
  const expiresAt = new Date(Date.now() + ACCESS_CODE_DAYS * 24 * 3600_000).toISOString();
  const admin = createAdminClient();
  const { error } = await admin
    .from("client_access_codes")
    .upsert({ client_id: clientId, code_hash: hashAccessCode(code), expires_at: expiresAt, created_at: new Date().toISOString() });
  if (error) throw new Error(`access code not saved: ${error.message}`);
  const { error: hintError } = await admin
    .from("clients")
    .update({ access_code_hint: accessCodeHint(code), access_code_expires_at: expiresAt, access_code_used_at: null })
    .eq("id", clientId);
  if (hintError) throw new Error(`access code hint not saved: ${hintError.message}`);
  return { code, expiresAt };
}
