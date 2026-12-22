import { publicPlans } from "@/lib/office-license";
import { reply } from "@/lib/host-api";

export const dynamic = "force-dynamic";

/** Plans and trial length. The office app uses the trial length and never shows a price. */
export async function GET() {
  try {
    const catalog = await publicPlans();
    return reply(200, {
      trial_days: catalog.trialDays,
      grace_days: catalog.graceDays,
      yearly_label: catalog.yearlyLabel,
      plans: catalog.plans.map((plan) => ({
        name: plan.name,
        copiers: plan.copier_limit,
        contact: plan.contact_only,
      })),
    });
  } catch (err) {
    console.error("plans", err);
    return reply(500, { status: "unavailable", message: "Plans could not be loaded." });
  }
}
