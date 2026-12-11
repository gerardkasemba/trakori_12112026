import "server-only";

import { cache } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import type { Dealer } from "@/lib/types";

export type Session = {
  userId: string;
  email: string;
  dealer: Dealer | null;
  role: "owner" | "staff" | null;
  isAdmin: boolean;
};

/** Who is signed in, and which dealer they belong to. One lookup per request. */
export const getSession = cache(async (): Promise<Session | null> => {
  const supabase = await createClient();
  const { data: claimsData } = await supabase.auth.getClaims();
  const claims = claimsData?.claims;
  if (!claims?.sub) return null;

  const [{ data: membership }, { data: admin }] = await Promise.all([
    supabase
      .from("dealer_members")
      .select("role, dealers(*)")
      .eq("user_id", claims.sub)
      .limit(1)
      .maybeSingle(),
    supabase.from("platform_admins").select("user_id").eq("user_id", claims.sub).maybeSingle(),
  ]);

  const dealer = (membership?.dealers ?? null) as Dealer | null;
  return {
    userId: claims.sub,
    email: typeof claims.email === "string" ? claims.email : "",
    dealer,
    role: (membership?.role as Session["role"]) ?? null,
    isAdmin: Boolean(admin),
  };
});

/** The signed-in dealer, or a redirect to sign in. */
export async function requireDealer(): Promise<Session & { dealer: Dealer }> {
  const session = await getSession();
  if (!session) redirect("/login");
  if (!session.dealer) redirect(session.isAdmin ? "/admin" : "/join?missing=1");
  return session as Session & { dealer: Dealer };
}

export async function requireAdmin(): Promise<Session> {
  const session = await getSession();
  if (!session) redirect("/login?next=/admin");
  if (!session.isAdmin) redirect("/dashboard");
  return session;
}
