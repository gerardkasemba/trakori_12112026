"use client";

import { useActionState } from "react";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import { generateFieldKey, type GenerateState } from "./actions";

export function GenerateKeyForm() {
  const [state, action] = useActionState<GenerateState, FormData>(generateFieldKey, {});
  return (
    <section className="card space-y-4 p-6">
      <div>
        <h2 className="text-lg font-semibold">Generate a new key</h2>
        <p className="mt-1 text-sm text-muted">
          Use this after you revoke a license and want to give that technician access again. They enter the key in the warning at the top of the Field Tool.
        </p>
      </div>
      <form action={action} className="max-w-md space-y-4">
        <FormMessage message={state.message} />
        <Field key={state.key ?? "email"} label="Technician email" name="email" type="email" autoComplete="off" required defaultValue={state.key ? "" : state.email} />
        <SubmitButton className="btn btn-primary" pending="Generating…">
          Generate key
        </SubmitButton>
      </form>
      {state.key ? (
        <div role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3">
          <p className="text-sm">Key for {state.email}. Copy it now. It is shown only once.</p>
          <p className="mt-2 select-all font-mono text-xl font-semibold tracking-wider">{state.key}</p>
        </div>
      ) : null}
    </section>
  );
}
