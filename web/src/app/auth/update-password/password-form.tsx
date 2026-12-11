"use client";

import { useActionState } from "react";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import { updatePassword, type AuthState } from "../../login/actions";

export function PasswordForm() {
  const [state, action] = useActionState<AuthState, FormData>(updatePassword, {});
  return (
    <form action={action} className="space-y-4">
      <FormMessage message={state.message} />
      <Field label="New password" name="password" type="password" autoComplete="new-password" required hint="At least 10 characters." />
      <Field label="New password again" name="password_again" type="password" autoComplete="new-password" required />
      <SubmitButton className="btn btn-primary w-full">Save password</SubmitButton>
    </form>
  );
}
