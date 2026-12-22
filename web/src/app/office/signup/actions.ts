"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { siteUrl } from "@/lib/env";
import { clientAddress, tooMany } from "@/lib/rate-limit";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { z } from "zod";

const schema = z.object({
  company_name: z.string().trim().min(2, "Company name is required.").max(160),
  contact_name: z.string().trim().min(2, "Your name is required.").max(120),
  email: z.email("Enter a valid email address.").max(254),
  password: z.string().min(10, "Use at least 10 characters.").max(128),
  password_again: z.string(),
  company_fax: z.string().optional(),
}).refine((form) => form.password === form.password_again, { path: ["password_again"], message: "The two passwords are different." });

export type OfficeJoinState = { message?: string; sentTo?: string };

export async function signUpOffice(_prev: OfficeJoinState, form: FormData): Promise<OfficeJoinState> {
  const parsed = schema.safeParse({
    company_name: form.get("company_name"),
    contact_name: form.get("contact_name"),
    email: form.get("email"),
    password: form.get("password"),
    password_again: form.get("password_again"),
    company_fax: form.get("company_fax"),
  });
  if (!parsed.success) {
    if (String(form.get("company_fax") ?? "")) return { sentTo: String(form.get("email") ?? "") };
    return { message: parsed.error.issues[0]?.message ?? "Check the form." };
  }
  const input = parsed.data;
  const ip = clientAddress(await headers());
  if (tooMany(`office-join:${ip || "unknown"}`, 5, 60 * 60_000)) {
    return { message: "Too many sign-ups from this network. Wait an hour and try again." };
  }
  const supabase = await createClient();
  const { data, error } = await supabase.auth.signUp({
    email: input.email,
    password: input.password,
    options: {
      emailRedirectTo: `${siteUrl()}/auth/confirm?next=/account`,
      data: { contact_name: input.contact_name, company_name: input.company_name, account_kind: "office" },
    },
  });
  if (error) {
    if (/already|registered|exists/i.test(error.message)) return { sentTo: input.email };
    return { message: "The account could not be created. Try again." };
  }
  const user = data.user;
  if (!user || (user.identities && user.identities.length === 0)) return { sentTo: input.email };
  const { error: officeError } = await createAdminClient().from("office_accounts").insert({
    user_id: user.id,
    company_name: input.company_name,
    contact_name: input.contact_name,
    email: input.email.trim().toLowerCase(),
  });
  if (officeError) {
    await createAdminClient().auth.admin.deleteUser(user.id);
    console.error("office insert failed", officeError);
    return { message: "The office account could not be saved. Nothing was created. Try again." };
  }
  if (data.session) redirect("/account");
  return { sentTo: input.email };
}
