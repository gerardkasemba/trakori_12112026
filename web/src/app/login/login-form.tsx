"use client";

import Link from "next/link";
import { useActionState } from "react";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import { signIn, type AuthState } from "./actions";

export function LoginForm({ next, notice, office, officeOpen = true }: { next: string; notice?: string; office?: boolean; officeOpen?: boolean }) {
  const [state, action] = useActionState<AuthState, FormData>(signIn, {});
  return (
    <form action={action} className="space-y-4">
      {notice ? <FormMessage message={notice} bad={false} /> : null}
      <FormMessage message={state.message} />
      <input type="hidden" name="next" value={next} />
      <Field label="Email" name="email" type="email" autoComplete="email" required defaultValue={state.email} />
      <Field label="Password" name="password" type="password" autoComplete="current-password" required />
      <SubmitButton className="btn btn-primary w-full" pending="Signing in…">
        Sign in
      </SubmitButton>
      <div className="flex justify-between text-sm">
        <Link href="/forgot" className="underline underline-offset-4">
          Forgot password
        </Link>
        {officeOpen ? (
          office ? (
            <Link href="/office/signup" className="underline underline-offset-4">
              Create an office account
            </Link>
          ) : (
            <Link href="/join" className="underline underline-offset-4">
              Become a dealer
            </Link>
          )
        ) : null}
      </div>
    </form>
  );
}
