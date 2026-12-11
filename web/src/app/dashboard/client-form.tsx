"use client";

import Link from "next/link";
import { useActionState } from "react";
import { AccessCodeReveal } from "@/components/access-code";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import type { Client } from "@/lib/types";
import { US_STATES } from "@/lib/validation";
import type { ClientFormState } from "./actions";

export function ClientForm({
  action: serverAction,
  client,
  submitLabel,
}: {
  action: (prev: ClientFormState, form: FormData) => Promise<ClientFormState>;
  client?: Client;
  submitLabel: string;
}) {
  const [state, action] = useActionState<ClientFormState, FormData>(serverAction, {});
  const e = state.errors ?? {};
  const v = (key: keyof Client) => {
    const fromState = state.values?.[key];
    if (typeof fromState === "string") return fromState;
    const saved = client?.[key];
    return saved === null || saved === undefined ? "" : String(saved);
  };

  if (state.created) {
    return (
      <div className="card space-y-6 p-6 md:p-8">
        <div>
          <p className="eyebrow">Client added</p>
          <h2 className="mt-1 text-2xl font-semibold">{state.created.name}</h2>
        </div>
        <AccessCodeReveal code={state.created.code} expiresAt={state.created.expiresAt} />
        <div className="flex flex-wrap gap-3">
          <Link href={`/dashboard/clients/${state.created.id}`} className="btn btn-primary">
            Open client
          </Link>
          <Link href="/dashboard/clients/new" className="btn btn-secondary" prefetch={false}>
            Add another client
          </Link>
        </div>
      </div>
    );
  }

  return (
    <form action={action} className="card space-y-8 p-6 md:p-8" noValidate>
      <FormMessage message={state.message} />
      <fieldset className="space-y-4">
        <legend className="mb-2 font-display text-lg font-semibold">Business</legend>
        <Field label="Business name" name="business_name" required defaultValue={v("business_name")} error={e.business_name} />
        <div className="grid gap-4 md:grid-cols-3">
          <Field label="Contact person" name="contact_name" autoComplete="off" defaultValue={v("contact_name")} error={e.contact_name} />
          <Field label="Contact email" name="email" type="email" autoComplete="off" defaultValue={v("email")} error={e.email} />
          <Field label="Contact phone" name="phone" type="tel" autoComplete="off" defaultValue={v("phone")} error={e.phone} />
        </div>
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="mb-2 font-display text-lg font-semibold">Site address</legend>
        <Field label="Street address" name="address_line1" autoComplete="off" defaultValue={v("address_line1")} error={e.address_line1} />
        <Field label="Suite or unit (optional)" name="address_line2" autoComplete="off" defaultValue={v("address_line2")} />
        <div className="grid gap-4 md:grid-cols-[2fr_1fr_1fr]">
          <Field label="City" name="city" autoComplete="off" defaultValue={v("city")} error={e.city} />
          <div>
            <label htmlFor="f-region" className="label">
              State
            </label>
            <select id="f-region" name="region" className="input" defaultValue={v("region")}>
              <option value="">Choose</option>
              {US_STATES.map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </select>
          </div>
          <Field label="ZIP code" name="postal_code" autoComplete="off" defaultValue={v("postal_code")} error={e.postal_code} />
        </div>
        <input type="hidden" name="country" value={v("country") || "US"} />
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="mb-2 font-display text-lg font-semibold">Service</legend>
        <div className="grid gap-4 md:grid-cols-3">
          <Field
            label="Copiers covered"
            name="copier_limit"
            type="number"
            min={1}
            max={500}
            required
            inputMode="numeric"
            defaultValue={v("copier_limit") || "1"}
            hint="TraKoRi flags the office if it shares more."
            error={e.copier_limit}
          />
          <Field label="Contract number (optional)" name="contract_number" autoComplete="off" defaultValue={v("contract_number")} error={e.contract_number} />
          <div>
            <label htmlFor="f-status" className="label">
              Monitoring
            </label>
            <select id="f-status" name="status" className="input" defaultValue={v("status") || "active"}>
              <option value="active">Active</option>
              <option value="paused">Paused</option>
            </select>
          </div>
        </div>
        <div>
          <label htmlFor="f-notes" className="label">
            Notes (only your team sees these)
          </label>
          <textarea id="f-notes" name="notes" rows={4} className="input py-2" defaultValue={v("notes")} maxLength={4000} />
          {e.notes ? <p className="mt-1 text-sm text-bad">{e.notes}</p> : null}
        </div>
      </fieldset>

      <div className="flex flex-wrap gap-3">
        <SubmitButton>{submitLabel}</SubmitButton>
        <Link href={client ? `/dashboard/clients/${client.id}` : "/dashboard"} className="btn btn-secondary">
          Cancel
        </Link>
      </div>
    </form>
  );
}
