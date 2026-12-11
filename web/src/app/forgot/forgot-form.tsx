"use client";

import Link from "next/link";
import { useActionState } from "react";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import { sendReset, type AuthState } from "../login/actions";

export function ForgotForm() {
  const [state, action] = useActionState<AuthState, FormData>(sendReset, {});
  if (state.sent) {
    return (
      <p className="text-muted">
        If <strong className="text-ink">{state.email}</strong> has a dealer account, a reset link is on its way.{" "}
        <Link href="/login" className="underline underline-offset-4">
          Back to sign in
        </Link>
      </p>
    );
  }
  return (
    <form action={action} className="space-y-4">
      <FormMessage message={state.message} />
      <Field label="Email" name="email" type="email" autoComplete="email" required />
      <SubmitButton className="btn btn-primary w-full" pending="Sending…">
        Send reset link
      </SubmitButton>
    </form>
  );
}
