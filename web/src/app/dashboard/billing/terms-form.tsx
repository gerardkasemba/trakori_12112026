"use client";

import { useState } from "react";
import {
  centsToInput,
  PAY_LABEL,
  PAY_METHODS,
  PLAN_LABEL,
  PLANS,
  unitsToInput,
  type BillingTerms,
  type BillPlan,
} from "@/lib/billing-terms";
import { catalogGroups, catalogService, SERVICE_CATALOG, type ServiceCadence } from "@/lib/service-catalog";
import { saveBillingTerms } from "./actions";

const PLAN_HELP: Record<BillPlan, string> = {
  none: "Meters stay on this page. TraKoRi does not calculate a charge.",
  flat: "The same amount every billing period, whatever the page count.",
  per_page: "Black and color pages each have a price. A minimum is optional.",
  base_overage: "A base amount covers a page allowance. Pages past that allowance are extra.",
};

export function TermsForm({
  clientId,
  year,
  month,
  terms,
  contactName,
  contactEmail,
}: {
  clientId: string;
  year: number;
  month: number;
  terms: BillingTerms;
  contactName: string;
  contactEmail: string;
}) {
  const [plan, setPlan] = useState<BillPlan>(terms.plan);
  const [rows, setRows] = useState<ServiceRow[]>(() => rowsFrom(terms, year, month));
  const [picker, setPicker] = useState("");
  const field = (name: string) => `${name}-${clientId}`;
  const suggestedEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(contactEmail) ? contactEmail : "";
  const needsPayee = plan !== "none" || rows.length > 0;

  function changeRow(key: string, patch: Partial<ServiceRow>) {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }

  function addService(catalogId: string) {
    const known = catalogService(catalogId);
    setRows((current) => [
      ...current,
      known
        ? { key: newServiceId(), catalog: known.id, name: known.name, amount: "0.00", cadence: known.cadence }
        : { key: newServiceId(), catalog: "custom", name: "", amount: "0.00", cadence: "once" },
    ]);
  }

  return (
    <form action={saveBillingTerms} className="space-y-4 border-t border-line px-4 py-4 sm:px-5">
      <input type="hidden" name="client_id" value={clientId} />
      <input type="hidden" name="year" value={year} />
      <input type="hidden" name="month" value={month} />
      <div>
        <h3 className="text-base font-semibold">How this client is billed</h3>
        <p className="mt-1 text-sm text-muted">This price belongs to this client only.</p>
      </div>
      <div>
        <label htmlFor={field("plan")} className="label">Price</label>
        <select
          id={field("plan")}
          name="plan"
          className="input"
          value={plan}
          onChange={(event) => setPlan(event.target.value as BillPlan)}
        >
          {PLANS.map((item) => (
            <option key={item} value={item}>{PLAN_LABEL[item]}</option>
          ))}
        </select>
        <p className="mt-1 text-sm text-muted">{PLAN_HELP[plan]}</p>
      </div>

      <div className={plan === "flat" ? "" : "hidden"}>
        <Money id={field("flat")} name="flat" label="Monthly amount" defaultValue={centsToInput(terms.flatCents)} />
      </div>

      <div className={plan === "base_overage" ? "grid gap-4 sm:grid-cols-2" : "hidden"}>
        <Money id={field("base")} name="base" label="Base amount" defaultValue={centsToInput(terms.baseCents)} />
        <Pages id={field("included-black")} name="included_black" label="Black pages included" defaultValue={terms.includedBlack} />
        <Pages id={field("included-color")} name="included_color" label="Color pages included" defaultValue={terms.includedColor} />
      </div>

      <div className={plan === "per_page" || plan === "base_overage" ? "grid gap-4 sm:grid-cols-2" : "hidden"}>
        <Money id={field("black-rate")} name="black_rate" label="Black price per page" defaultValue={unitsToInput(terms.blackRate)} hint="Dollars, such as 0.0125" />
        <Money id={field("color-rate")} name="color_rate" label="Color price per page" defaultValue={unitsToInput(terms.colorRate)} hint="Dollars, such as 0.08" />
        <Money id={field("minimum")} name="minimum" label="Minimum charge" defaultValue={centsToInput(terms.minimumCents)} hint="Optional. Use 0.00 for none." />
      </div>

      <div className="space-y-3">
        <div>
          <h3 className="text-base font-semibold">Services on this bill</h3>
          <p className="mt-1 text-sm text-muted">Add only what this client pays for. You set the price. Every month repeats. This period only is kept on the month you add it.</p>
        </div>
        {rows.length ? (
          <ul className="space-y-3">
            {rows.map((row) => {
              const known = catalogService(row.catalog);
              return (
                <li key={row.key} className="grid gap-2 rounded-xl border border-line p-3 sm:grid-cols-[minmax(0,1fr)_8rem_11rem_auto] sm:items-end">
                  <div>
                    <label htmlFor={`${field("svc-name")}-${row.key}`} className="label">Service</label>
                    <input id={`${field("svc-name")}-${row.key}`} name="service_name" value={row.name} maxLength={80} required className="input" autoComplete="off" onChange={(event) => changeRow(row.key, { name: event.target.value })} />
                    {known ? <p className="mt-1 text-sm text-muted">{known.detail}</p> : null}
                  </div>
                  <div>
                    <label htmlFor={`${field("svc-amount")}-${row.key}`} className="label">Amount</label>
                    <input id={`${field("svc-amount")}-${row.key}`} name="service_amount" inputMode="decimal" value={row.amount} className="input" autoComplete="off" onChange={(event) => changeRow(row.key, { amount: event.target.value })} />
                  </div>
                  <div>
                    <label htmlFor={`${field("svc-when")}-${row.key}`} className="label">How often</label>
                    <select id={`${field("svc-when")}-${row.key}`} name="service_cadence" className="input" value={row.cadence} onChange={(event) => changeRow(row.key, { cadence: event.target.value as ServiceCadence })}>
                      <option value="monthly">Every month</option>
                      <option value="once">This period only</option>
                    </select>
                  </div>
                  <button type="button" className="btn btn-secondary" onClick={() => setRows((current) => current.filter((item) => item.key !== row.key))}>Remove</button>
                  <input type="hidden" name="service_catalog" value={row.catalog} className="hidden" />
                  <input type="hidden" name="service_id" value={row.key} className="hidden" />
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="text-sm text-muted">No services on this client yet.</p>
        )}
        <div>
          <label htmlFor={field("add-service")} className="label">Add a service</label>
          <select
            id={field("add-service")}
            className="input"
            value={picker}
            onChange={(event) => {
              const value = event.target.value;
              if (value) addService(value);
              setPicker("");
            }}
          >
            <option value="">Choose a service</option>
            {catalogGroups().map((group) => (
              <optgroup key={group} label={group}>
                {SERVICE_CATALOG.filter((item) => item.group === group).map((item) => (
                  <option key={item.id} value={item.id}>{item.name}</option>
                ))}
              </optgroup>
            ))}
            <option value="custom">My own service</option>
          </select>
        </div>
      </div>

      <div className={needsPayee ? "space-y-4" : "hidden"}>
        <div>
          <h3 className="text-base font-semibold">Who receives the bill</h3>
          <p className="mt-1 text-sm text-muted">This can be someone other than the office contact{contactName ? ` (${contactName})` : ""}.</p>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor={field("bill-name")} className="label">Name</label>
            <input id={field("bill-name")} name="bill_to_name" defaultValue={terms.billToName} placeholder={contactName || "Billing contact"} className="input" autoComplete="off" maxLength={120} />
          </div>
          <div>
            <label htmlFor={field("bill-email")} className="label">Email</label>
            <input id={field("bill-email")} name="bill_to_email" type="email" defaultValue={terms.billToEmail || suggestedEmail} placeholder={suggestedEmail || "Billing email"} className="input" autoComplete="off" maxLength={254} />
          </div>
        </div>
        <div>
          <h3 className="text-base font-semibold">How they pay</h3>
          <p className="mt-1 text-sm text-muted">TraKoRi records the payment. It does not take the money.</p>
        </div>
        <div>
          <label htmlFor={field("pay")} className="label">Payment</label>
          <select id={field("pay")} name="pay_method" className="input" defaultValue={terms.payMethod}>
            {PAY_METHODS.map((item) => (
              <option key={item} value={item}>{PAY_LABEL[item]}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor={field("instructions")} className="label">Where the payment goes</label>
          <textarea id={field("instructions")} name="instructions" rows={3} className="input py-2" defaultValue={terms.instructions} maxLength={500} placeholder="Where to mail a check, or how they should send the payment." />
        </div>
      </div>

      <button type="submit" className="btn btn-primary">Save billing</button>
    </form>
  );
}

type ServiceRow = { key: string; catalog: string; name: string; amount: string; cadence: ServiceCadence };

function rowsFrom(terms: BillingTerms, year: number, month: number): ServiceRow[] {
  return terms.services
    .filter((service) => service.cadence === "monthly" || (service.periodYear === year && service.periodMonth === month))
    .map((service) => ({
      key: service.id,
      catalog: service.catalog,
      name: service.name,
      amount: centsToInput(service.cents),
      cadence: service.cadence,
    }));
}

function newServiceId(): string {
  return crypto.randomUUID();
}

function Money({ id, name, label, defaultValue, hint }: { id: string; name: string; label: string; defaultValue: string; hint?: string }) {
  return (
    <div>
      <label htmlFor={id} className="label">{label}</label>
      <input id={id} name={name} inputMode="decimal" defaultValue={defaultValue} className="input" autoComplete="off" />
      {hint ? <p className="mt-1 text-sm text-muted">{hint}</p> : null}
    </div>
  );
}

function Pages({ id, name, label, defaultValue }: { id: string; name: string; label: string; defaultValue: number }) {
  return (
    <div>
      <label htmlFor={id} className="label">{label}</label>
      <input id={id} name={name} inputMode="numeric" defaultValue={defaultValue} className="input" autoComplete="off" />
    </div>
  );
}
