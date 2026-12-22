import "server-only";

import { cache } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";
import { createAdminClient } from "@/lib/supabase/admin";
import type { MemberRole } from "@/lib/roles";
import type { Dealer } from "@/lib/types";

export type Session = {
  userId: string;
  email: string;
  dealer: Dealer | null;
  role: MemberRole | null;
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

  let dealer = (membership?.dealers ?? null) as Dealer | null;
  let role = (membership?.role as MemberRole | null) ?? null;
  if (!membership && typeof claims.email === "string") {
    const claimed = await claimInvite(claims.sub, claims.email);
    if (claimed) {
      const again = await supabase.from("dealer_members").select("role, dealers(*)").eq("user_id", claims.sub).limit(1).maybeSingle();
      dealer = (again.data?.dealers ?? null) as Dealer | null;
      role = (again.data?.role as MemberRole | null) ?? null;
    }
  }
  return {
    userId: claims.sub,
    email: typeof claims.email === "string" ? claims.email : "",
    dealer,
    role,
    isAdmin: Boolean(admin),
  };
});

/** A pending invite becomes a membership the first time that person signs in. */
async function claimInvite(userId: string, email: string): Promise<boolean> {
  try {
    const admin = createAdminClient();
    const normalized = email.trim().toLowerCase();
    const { data: invite } = await admin
      .from("dealer_invites")
      .select("id, dealer_id, role")
      .eq("email", normalized)
      .is("accepted_at", null)
      .limit(1)
      .maybeSingle();
    if (!invite) return false;
    let { error } = await admin.from("dealer_members").insert({
      dealer_id: invite.dealer_id,
      user_id: userId,
      role: invite.role,
      email: normalized,
    });
    if (error && /email|column|schema cache/i.test(error.message ?? "")) {
      error = (await admin.from("dealer_members").insert({
        dealer_id: invite.dealer_id,
        user_id: userId,
        role: invite.role,
      })).error;
    }
    if (error) return false;
    await admin.from("dealer_invites").update({ accepted_at: new Date().toISOString() }).eq("id", invite.id);
    return true;
  } catch (err) {
    console.error("invite claim failed", err);
    return false;
  }
}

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
