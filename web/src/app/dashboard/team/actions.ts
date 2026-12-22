"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { siteUrl } from "@/lib/env";
import { canManageTeam, type MemberRole } from "@/lib/roles";
import { createAdminClient } from "@/lib/supabase/admin";

const ROLES = new Set<MemberRole>(["owner", "staff", "technician"]);

function back(flag: string): never {
  redirect(`/dashboard/team?${flag}=1`);
}

export async function inviteMember(form: FormData) {
  const { dealer, role, userId } = await requireDealer();
  if (!canManageTeam(role) || dealer.status !== "active") back("owner");
  const email = String(form.get("email") ?? "").trim().toLowerCase();
  const invitedRole = String(form.get("role") ?? "staff") as MemberRole;
  if (!ROLES.has(invitedRole)) back("bad");
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || email.length > 254) back("email");

  const admin = createAdminClient();
  const { data: already } = await admin
    .from("dealer_members")
    .select("user_id")
    .eq("dealer_id", dealer.id)
    .eq("email", email)
    .maybeSingle();
  if (already) back("member");
  const { error } = await admin.from("dealer_invites").upsert(
    { dealer_id: dealer.id, email, role: invitedRole, invited_by: userId, accepted_at: null },
    { onConflict: "dealer_id,email" },
  );
  if (error) {
    console.error("invite failed", error);
    back("bad");
  }
  const invited = await admin.auth.admin.inviteUserByEmail(email, {
    redirectTo: `${siteUrl()}/auth/confirm?next=/dashboard`,
  });
  if (invited.error && !/already|registered|exists/i.test(invited.error.message)) {
    console.error("invite email failed", invited.error);
  }
  revalidatePath("/dashboard/team");
  back("sent");
}

export async function removeMember(form: FormData) {
  const { dealer, role } = await requireDealer();
  if (!canManageTeam(role)) back("owner");
  const userId = String(form.get("user_id") ?? "");
  const admin = createAdminClient();
  const { data: members } = await admin.from("dealer_members").select("user_id, role").eq("dealer_id", dealer.id);
  const rows = members ?? [];
  const target = rows.find((member) => member.user_id === userId);
  if (!target) back("bad");
  if (target.role === "owner" && rows.filter((member) => member.role === "owner").length < 2) back("last");
  await admin.from("dealer_members").delete().eq("dealer_id", dealer.id).eq("user_id", userId);
  revalidatePath("/dashboard/team");
  back("removed");
}

export async function changeRole(form: FormData) {
  const { dealer, role, userId } = await requireDealer();
  if (!canManageTeam(role)) back("owner");
  const memberId = String(form.get("user_id") ?? "");
  const next = String(form.get("role") ?? "") as MemberRole;
  if (!ROLES.has(next)) back("bad");
  const admin = createAdminClient();
  const { data: members } = await admin.from("dealer_members").select("user_id, role").eq("dealer_id", dealer.id);
  const rows = members ?? [];
  const target = rows.find((member) => member.user_id === memberId);
  if (!target) back("bad");
  if (target.role === "owner" && next !== "owner" && rows.filter((member) => member.role === "owner").length < 2) back("last");
  if (memberId === userId && next !== "owner" && rows.filter((member) => member.role === "owner").length < 2) back("last");
  await admin.from("dealer_members").update({ role: next }).eq("dealer_id", dealer.id).eq("user_id", memberId);
  revalidatePath("/dashboard/team");
  back("saved");
}
