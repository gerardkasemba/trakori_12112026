"use client";

import Link from "next/link";
import { useActionState } from "react";
import { Field, FormMessage, SubmitButton } from "@/components/form";
import { BRANDS, US_STATES } from "@/lib/validation";
import { joinAsDealer, type JoinState } from "./actions";

export function JoinForm() {
  const [state, action] = useActionState<JoinState, FormData>(joinAsDealer, {});
  const v = (key: string) => (typeof state.values?.[key] === "string" ? (state.values[key] as string) : "");
  const picked = Array.isArray(state.values?.brands) ? (state.values?.brands as string[]) : [];
  const e = state.errors ?? {};

  if (state.sentTo) {
    return (
      <div className="card p-8">
        <h2 className="text-2xl font-semibold">Check your email</h2>
        <p className="mt-3 text-muted">
          We sent a confirmation link to <strong className="text-ink">{state.sentTo}</strong>. Open it to finish
          signing up. After that, TraKoRi reviews new dealer accounts, usually within one business day, and you can
          add clients once yours is approved.
        </p>
        <Link href="/login" className="btn btn-secondary mt-6">
          Go to sign in
        </Link>
      </div>
    );
  }

  return (
    <form action={action} className="card space-y-8 p-6 md:p-8" noValidate>
      <FormMessage message={state.message} />

      <fieldset className="space-y-4">
        <legend className="mb-2 font-display text-lg font-semibold">Your dealership</legend>
        <Field label="Company name" name="company_name" required autoComplete="organization" defaultValue={v("company_name")} error={e.company_name} />
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Phone" name="phone" type="tel" autoComplete="tel" defaultValue={v("phone")} error={e.phone} />
          <Field label="Website" name="website" placeholder="example.com" autoComplete="url" defaultValue={v("website")} error={e.website} />
        </div>
        <Field label="Street address" name="address_line1" autoComplete="address-line1" defaultValue={v("address_line1")} error={e.address_line1} />
        <Field label="Suite or unit (optional)" name="address_line2" autoComplete="address-line2" defaultValue={v("address_line2")} />
        <div className="grid gap-4 md:grid-cols-[2fr_1fr_1fr]">
          <Field label="City" name="city" autoComplete="address-level2" defaultValue={v("city")} error={e.city} />
          <div>
            <label htmlFor="f-region" className="label">
              State
            </label>
            <select id="f-region" name="region" className="input" defaultValue={v("region")} autoComplete="address-level1">
              <option value="">Choose</option>
              {US_STATES.map((code) => (
                <option key={code} value={code}>
                  {code}
                </option>
              ))}
            </select>
          </div>
          <Field label="ZIP code" name="postal_code" autoComplete="postal-code" defaultValue={v("postal_code")} error={e.postal_code} />
        </div>
        <input type="hidden" name="country" value="US" />
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="mb-2 font-display text-lg font-semibold">Your business</legend>
        <div>
          <p className="label" id="brands-label">
            Brands you sell or service
          </p>
          <div className="flex flex-wrap gap-2" role="group" aria-labelledby="brands-label">
            {BRANDS.map((brand) => (
              <label key={brand} className="flex min-h-11 cursor-pointer items-center gap-2 rounded-lg border border-line bg-white px-3 text-sm has-[:checked]:border-olive has-[:checked]:bg-olive/5">
                <input type="checkbox" name="brands" value={brand} defaultChecked={picked.includes(brand)} className="accent-olive" />
                {brand}
              </label>
            ))}
          </div>
        </div>
        <Field
          label="Copiers under service contract (about)"
          name="copiers_under_contract"
          type="number"
          min={0}
          inputMode="numeric"
          className="md:max-w-xs"
          defaultValue={v("copiers_under_contract")}
          error={e.copiers_under_contract}
        />
      </fieldset>

      <fieldset className="space-y-4">
        <legend className="mb-2 font-display text-lg font-semibold">Your sign-in</legend>
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="Your name" name="contact_name" required autoComplete="name" defaultValue={v("contact_name")} error={e.contact_name} />
          <Field label="Work email" name="email" type="email" required autoComplete="email" defaultValue={v("email")} error={e.email} />
          <Field label="Password" name="password" type="password" required autoComplete="new-password" hint="At least 10 characters." error={e.password} />
          <Field label="Password again" name="password_again" type="password" required autoComplete="new-password" error={e.password_again} />
        </div>
        <div className="hidden" aria-hidden="true">
          <label>
            Company fax
            <input name="company_fax" tabIndex={-1} autoComplete="off" />
          </label>
        </div>
        <label className="flex items-start gap-3 text-sm">
          <input type="checkbox" name="agree" className="mt-1 size-4 accent-olive" />
          <span>
            I agree to the TraKoRi dealer terms and will only connect offices that agreed to share copier status with
            us.
          </span>
        </label>
        {e.agree ? <p className="text-sm text-bad">{e.agree}</p> : null}
      </fieldset>

      <div className="flex flex-wrap items-center gap-4">
        <SubmitButton pending="Creating your account…">Apply as a dealer</SubmitButton>
        <Link href="/login" className="text-sm underline underline-offset-4">
          Already a dealer? Sign in
        </Link>
      </div>
    </form>
  );
}
