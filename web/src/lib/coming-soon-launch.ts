/** Launch is 30 days after December 31, 2026, at midnight Eastern. */
export const COMING_SOON_LAUNCH_AT = Date.parse("2027-01-30T05:00:00.000Z");

export type ComingSoonRemaining = {
  days: number;
  hours: number;
  minutes: number;
  seconds: number;
  done: boolean;
};

export function comingSoonRemaining(now = Date.now()): ComingSoonRemaining {
  const left = Math.max(0, COMING_SOON_LAUNCH_AT - now);
  const total = Math.floor(left / 1000);
  return {
    days: Math.floor(total / 86400),
    hours: Math.floor((total % 86400) / 3600),
    minutes: Math.floor((total % 3600) / 60),
    seconds: total % 60,
    done: left === 0,
  };
}
