"use client";

import { useActionState } from "react";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import { signUpOffice, type OfficeJoinState } from "./actions";

export function OfficeSignupForm() {
  const [state, action] = useActionState<OfficeJoinState, FormData>(signUpOffice, {});
  if (state.sentTo) {
    return <p role="status">Check {state.sentTo} for a confirmation link, then sign in.</p>;
  }
  return (
    <form action={action} className="space-y-4">
      <FormMessage message={state.message} />
      <Field label="Company" name="company_name" required autoComplete="organization" />
      <Field label="Your name" name="contact_name" required autoComplete="name" />
      <Field label="Email" name="email" type="email" required autoComplete="email" />
      <Field label="Password" name="password" type="password" required autoComplete="new-password" hint="At least 10 characters." />
      <Field label="Password again" name="password_again" type="password" required autoComplete="new-password" />
      <input name="company_fax" tabIndex={-1} autoComplete="off" className="hidden" aria-hidden="true" />
      <SubmitButton className="btn btn-primary w-full" pending="Creating…">Create office account</SubmitButton>
    </form>
  );
}
