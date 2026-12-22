import "server-only";

import { createClient } from "@supabase/supabase-js";
import { serviceRoleKey, supabaseUrl } from "@/lib/env";

/**
 * Supabase with the service role. It skips Row Level Security, so use it only
 * after the code has checked who is asking: in the host API (by token) and in
 * dealer actions (after a Row Level Security read has proved the row is theirs).
 */
export function createAdminClient() {
  return createClient(supabaseUrl(), serviceRoleKey(), {
    auth: { persistSession: false, autoRefreshToken: false },
    global: {
      fetch: (input, init) => fetch(input, { ...init, cache: "no-store" }),
    },
  });
}
