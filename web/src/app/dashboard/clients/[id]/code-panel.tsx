"use client";

import { useActionState } from "react";
import { AccessCodeReveal } from "@/components/access-code";
import { FormMessage, SubmitButton } from "@/components/form";
import type { CodeState } from "../../actions";

export function CodePanel({
  action: serverAction,
  hint,
  expiresAt,
  usedAt,
  connected,
  canEdit,
}: {
  action: (prev: CodeState, form: FormData) => Promise<CodeState>;
  hint: string | null;
  expiresAt: string | null;
  usedAt: string | null;
  connected: boolean;
  canEdit: boolean;
}) {
  const [state, action] = useActionState<CodeState, FormData>(serverAction, {});
  if (state.code && state.expiresAt) {
    return <AccessCodeReveal code={state.code} expiresAt={state.expiresAt} />;
  }

  const expired = expiresAt ? new Date(expiresAt).getTime() < Date.now() : false;
  let line = "No access code yet.";
  if (usedAt) line = `The last code was used on ${new Date(usedAt).toLocaleDateString("en-US")}.`;
  else if (hint && expired) line = `The code ending ${hint} has expired.`;
  else if (hint && expiresAt) line = `A code ending ${hint} is waiting to be entered. It expires ${new Date(expiresAt).toLocaleDateString("en-US")}.`;

  return (
    <form action={action} className="space-y-3">
      <FormMessage message={state.message} />
      <p className="text-sm">{line}</p>
      {connected ? (
        <p className="text-sm text-muted">A new code connects a different PC and disconnects the current one when it is used.</p>
      ) : null}
      {canEdit ? (
        <SubmitButton className="btn btn-secondary" pending="Making a code…">
          New access code
        </SubmitButton>
      ) : null}
    </form>
  );
}
