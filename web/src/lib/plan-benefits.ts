/** One benefit per line. Empty text uses the default list. */

export const DEFAULT_FREE_BENEFITS = `Print to one copier
Change that copier's driver settings
Other copiers and paid features stay off`;

export const DEFAULT_MONTHLY_BENEFITS = `Every copier in the office
Scans to folders and email
Monitoring and supply forecasts
Address book and job presets
Add copiers and drivers
Billed every month`;

export const DEFAULT_YEARLY_BENEFITS = `Everything in the monthly plan
Two months free
Billed once for the year`;

export function benefitLines(text: string | null | undefined, fallback: string): string[] {
  const source = (text ?? "").trim() || fallback;
  return source.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).slice(0, 40);
}

export type PlanCopy = {
  trialDays: number;
  yearlyLabel: string;
  free: string;
  monthly: string;
  yearly: string;
  ready: boolean;
};

type SettingsRow = {
  trial_days?: number | null;
  yearly_discount_label?: string | null;
  free_benefits?: string | null;
  monthly_benefits?: string | null;
  yearly_benefits?: string | null;
};

/** Reads the public pricing copy. Missing benefit columns keep the built-in lists. */
export async function loadPlanCopy(admin: { from(table: string): any }): Promise<PlanCopy> {
  const full: { data: SettingsRow | null; error: { message: string } | null } = await admin.from("platform_settings").select("trial_days, yearly_discount_label, free_benefits, monthly_benefits, yearly_benefits").eq("id", 1).maybeSingle();
  const row = full.error ? null : full.data;
  const basic = row ? null : await admin.from("platform_settings").select("trial_days, yearly_discount_label").eq("id", 1).maybeSingle();
  const data = row ?? basic?.data;
  return {
    trialDays: data?.trial_days ?? 30,
    yearlyLabel: data?.yearly_discount_label || "2 months free",
    free: data?.free_benefits?.trim() || DEFAULT_FREE_BENEFITS,
    monthly: data?.monthly_benefits?.trim() || DEFAULT_MONTHLY_BENEFITS,
    yearly: data?.yearly_benefits?.trim() || DEFAULT_YEARLY_BENEFITS,
    ready: !full.error,
  };
}
