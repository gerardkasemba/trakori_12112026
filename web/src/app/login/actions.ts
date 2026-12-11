"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { siteUrl } from "@/lib/env";
import { clientAddress, tooMany } from "@/lib/rate-limit";
import { safeNext } from "@/lib/redirects";
import { createClient } from "@/lib/supabase/server";

export type AuthState = { message?: string; sent?: boolean; email?: string };

export async function signIn(_prev: AuthState, form: FormData): Promise<AuthState> {
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) return { message: "Enter your email and password.", email };
  const ip = clientAddress(await headers());
  if (tooMany(`signin:${ip || "unknown"}:${email.toLowerCase()}`, 8, 15 * 60_000)) {
    return { message: "Too many sign-in tries. Wait 15 minutes and try again.", email };
  }

  const supabase = await createClient();
  const { error } = await supabase.auth.signInWithPassword({ email, password });
  if (error) {
    const unconfirmed = /confirm/i.test(error.message);
    return {
      message: unconfirmed
        ? "Confirm your email first. The link is in the email we sent when you signed up."
        : "That email and password do not match.",
      email,
    };
  }
  redirect(safeNext(form.get("next")));
}

export async function sendReset(_prev: AuthState, form: FormData): Promise<AuthState> {
  const email = String(form.get("email") ?? "").trim();
  if (!email) return { message: "Enter your email." };
  const ip = clientAddress(await headers());
  if (tooMany(`reset:${ip || "unknown"}:${email.toLowerCase()}`, 5, 60 * 60_000)) {
    return { message: "Too many reset emails. Wait an hour and try again." };
  }
  const supabase = await createClient();
  await supabase.auth.resetPasswordForEmail(email, {
    redirectTo: `${siteUrl()}/auth/confirm?next=/auth/update-password`,
  });
  // Same answer either way, so this page cannot be used to find out who has an account.
  return { sent: true, email };
}

export async function updatePassword(_prev: AuthState, form: FormData): Promise<AuthState> {
  const password = String(form.get("password") ?? "");
  const again = String(form.get("password_again") ?? "");
  if (password.length < 10) return { message: "Use at least 10 characters." };
  if (password !== again) return { message: "The two passwords are different." };
  const supabase = await createClient();
  const { error } = await supabase.auth.updateUser({ password });
  if (error) return { message: "The password was not changed. Open the newest reset link and try again." };
  redirect("/dashboard");
}
