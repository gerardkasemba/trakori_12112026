/** Which copiers are worth a sales conversation. Lease uses the stored end date.
 * Life and volume use the forecast the office PC already sends. */

export type OpportunityKind = "lease" | "life" | "volume";

export type OpportunityReason = { kind: OpportunityKind; text: string };

const DAY = 86_400_000;

export function opportunityReasons(
  input: {
    leaseEnd: string;
    lifeAct: boolean;
    lifeText: string;
    sizeAct: boolean;
    sizeText: string;
  },
  today: string,
): OpportunityReason[] {
  const reasons: OpportunityReason[] = [];
  const days = daysUntil(input.leaseEnd, today);
  if (days != null && days <= 90) {
    const when = input.leaseEnd.trim().slice(0, 10);
    reasons.push({
      kind: "lease",
      text: days < 0 ? `The lease ended ${when}.` : `The lease ends in ${days} days (${when}).`,
    });
  }
  if (input.lifeAct && input.lifeText.trim()) reasons.push({ kind: "life", text: input.lifeText.trim() });
  if (input.sizeAct && input.sizeText.trim()) reasons.push({ kind: "volume", text: input.sizeText.trim() });
  return reasons;
}

function daysUntil(leaseEnd: string, today: string): number | null {
  const end = /^(\d{4})-(\d{2})-(\d{2})/.exec(leaseEnd.trim());
  const now = /^(\d{4})-(\d{2})-(\d{2})/.exec(today.trim());
  if (!end || !now) return null;
  const endUtc = Date.UTC(Number(end[1]), Number(end[2]) - 1, Number(end[3]));
  const todayUtc = Date.UTC(Number(now[1]), Number(now[2]) - 1, Number(now[3]));
  if (Number.isNaN(endUtc) || Number.isNaN(todayUtc)) return null;
  return Math.round((endUtc - todayUtc) / DAY);
}
