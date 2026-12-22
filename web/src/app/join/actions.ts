"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { siteUrl } from "@/lib/env";
import { clientAddress, tooMany } from "@/lib/rate-limit";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { dealerJoinSchema, fieldErrors, formObject, type FieldErrors } from "@/lib/validation";

export type JoinState = {
  errors?: FieldErrors;
  message?: string;
  sentTo?: string;
  values?: Record<string, unknown>;
};

export async function joinAsDealer(_prev: JoinState, form: FormData): Promise<JoinState> {
  const raw = formObject(form, ["brands"]);
  const values = { ...raw, password: "", password_again: "" };
  const parsed = dealerJoinSchema.safeParse(raw);
  if (!parsed.success) {
    // A bot filled the hidden field: answer as if it worked, and do nothing.
    if (typeof raw.company_fax === "string" && raw.company_fax) return { sentTo: String(raw.email ?? "") };
    return { errors: fieldErrors(parsed.error), values };
  }
  const input = parsed.data;
  const ip = clientAddress(await headers());
  if (tooMany(`join:${ip || "unknown"}`, 5, 60 * 60_000)) {
    return { message: "Too many sign-ups from this network. Wait an hour and try again.", values };
  }

  const supabase = await createClient();
  const { data, error } = await supabase.auth.signUp({
    email: input.email,
    password: input.password,
    options: {
      emailRedirectTo: `${siteUrl()}/auth/confirm?next=/dashboard`,
      data: { contact_name: input.contact_name, company_name: input.company_name },
    },
  });
  if (error) {
    if (/already|registered|exists/i.test(error.message)) return { sentTo: input.email };
    return { message: "The account could not be created. Try again.", values };
  }
  const user = data.user;
  // An existing email gets the same answer as a new one, so this page does not reveal accounts.
  if (!user || (user.identities && user.identities.length === 0)) {
    return { sentTo: input.email };
  }

  const admin = createAdminClient();
  const { data: dealer, error: dealerError } = await admin
    .from("dealers")
    .insert({
      company_name: input.company_name,
      contact_name: input.contact_name,
      email: input.email,
      phone: input.phone,
      website: input.website,
      address_line1: input.address_line1,
      address_line2: input.address_line2,
      city: input.city,
      region: input.region,
      postal_code: input.postal_code,
      country: input.country || "US",
      brands: input.brands,
      copiers_under_contract: input.copiers_under_contract,
    })
    .select("id")
    .single();
  if (dealerError || !dealer) {
    await admin.auth.admin.deleteUser(user.id);
    console.error("dealer insert failed", dealerError);
    return { message: "The dealer account could not be saved. Nothing was created. Try again.", values };
  }
  let { error: memberError } = await admin
    .from("dealer_members")
    .insert({ dealer_id: dealer.id, user_id: user.id, role: "owner", email: input.email.toLowerCase() });
  if (memberError && /email|column|schema cache/i.test(memberError.message ?? "")) {
    memberError = (await admin.from("dealer_members").insert({ dealer_id: dealer.id, user_id: user.id, role: "owner" })).error;
  }
  if (memberError) {
    await admin.from("dealers").delete().eq("id", dealer.id);
    await admin.auth.admin.deleteUser(user.id);
    console.error("dealer member insert failed", memberError);
    return { message: "The dealer account could not be saved. Nothing was created. Try again.", values };
  }

  if (data.session) redirect("/dashboard");
  return { sentTo: input.email };
}
