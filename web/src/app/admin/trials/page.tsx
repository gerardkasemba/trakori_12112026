import type { Metadata } from "next";
import { extendTrial, saveTrialCompany } from "../catalog-actions";
import { trialDaysLabel, trialDaysLeft } from "@/lib/format";
import { activeLicensePcs } from "@/lib/office-license";
import { createAdminClient } from "@/lib/supabase/admin";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Trials" };

type Trial = {
  pc_hash: string;
  email?: string | null;
  computer_name?: string | null;
  company_name?: string | null;
  started_on: string;
  ends_on: string;
};

export default async function TrialsPage({ searchParams }: { searchParams: Promise<{ saved?: string; bad?: string; company?: string }> }) {
  const query = await searchParams;
  const admin = createAdminClient();
  const full = await admin.from("trials").select("pc_hash, email, computer_name, company_name, started_on, ends_on").order("ends_on");
  const narrowed = full.error && /computer_name|company_name|column|schema cache/i.test(full.error.message)
    ? await admin.from("trials").select("pc_hash, email, started_on, ends_on").order("ends_on")
    : full;
  const trials = (narrowed.data ?? []) as Trial[];
  const licensed = await activeLicensePcs();
  const missingCompanyColumn = Boolean(full.error && /company_name|column|schema cache/i.test(full.error.message));

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Trials</h1>
        <p className="mt-2 text-muted">Each row is one company. Days left counts today. When that PC enters a license key, the trial stops. Revoking or deleting the key uses the days that are still left.</p>
      </div>
      {query.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {query.bad ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That change was not saved. Enter the company name.</p> : null}
      {query.company === "0" || missingCompanyColumn ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">Company names are not in the database yet. Run supabase/migrations/20261212000800_trial_company.sql in the Supabase SQL editor, then save the company again.</p> : null}
      {narrowed.error ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">The trial list could not be read.</p> : null}
      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line text-muted">
            <tr>
              <th className="px-5 py-3 font-medium">Company</th>
              <th className="px-5 py-3 font-medium">Days left</th>
              <th className="px-5 py-3 font-medium">Computer</th>
              <th className="px-5 py-3 font-medium">Change days</th>
            </tr>
          </thead>
          <tbody>
            {trials.map((trial) => {
              const left = trialDaysLeft(String(trial.ends_on));
              const company = trial.company_name?.trim() || "";
              const computer = trial.computer_name?.trim() && trial.computer_name.trim() !== company ? trial.computer_name.trim() : "";
              const stopped = licensed.has(trial.pc_hash);
              return (
                <tr key={trial.pc_hash} className="border-b border-line last:border-0 align-top">
                  <td className="px-5 py-4">
                    <form action={saveTrialCompany} className="flex min-w-64 flex-wrap items-center gap-2">
                      <input type="hidden" name="pc_hash" value={trial.pc_hash} />
                      <label className="sr-only" htmlFor={`company-${trial.pc_hash}`}>Company</label>
                      <input id={`company-${trial.pc_hash}`} name="company_name" defaultValue={company} placeholder="Company name" className="input min-w-48 flex-1" required />
                      <button type="submit" className="btn btn-secondary">Save</button>
                    </form>
                  </td>
                  <td className="px-5 py-4">
                    {stopped ? (
                      <>
                        <p className="font-semibold">Trial stopped</p>
                        <p className="text-muted">Key activated</p>
                      </>
                    ) : (
                      <>
                        <p className="font-semibold">{trialDaysLabel(left)}</p>
                        <p className="text-muted">{trial.started_on} to {trial.ends_on}</p>
                      </>
                    )}
                  </td>
                  <td className="px-5 py-4 text-muted">{computer || "None"}</td>
                  <td className="px-5 py-4">
                    <form action={extendTrial} className="flex flex-wrap items-end gap-2">
                      <input type="hidden" name="pc_hash" value={trial.pc_hash} />
                      <label className="text-xs text-muted">Days
                        <input name="days" type="number" min={1} max={365} defaultValue={14} className="input mt-1 w-24" />
                      </label>
                      <button type="submit" name="direction" value="add" className="btn btn-secondary">Add</button>
                      <button type="submit" name="direction" value="remove" className="btn btn-secondary">Remove</button>
                    </form>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {trials.length === 0 && !narrowed.error ? <p className="p-6 text-muted">No office has checked in with a trial yet.</p> : null}
      </div>
    </>
  );
}
