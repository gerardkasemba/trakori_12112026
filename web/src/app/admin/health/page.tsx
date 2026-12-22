import type { Metadata } from "next";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { ago } from "@/lib/format";
import {
  CAPABILITY_LABEL,
  cellTone,
  failedCapability,
  familyLabel,
  type LatestCheck,
} from "@/lib/integration-health";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Integration health" };

type Profile = {
  id: string;
  family: string;
  firmware_version: string;
  status: string;
};

type CheckRow = {
  profile_id: string;
  capability: string;
  result: "pass" | "fail" | "skip";
  detail: string;
  ran_at: string;
};

const TONE: Record<string, string> = {
  good: "bg-olive/15 text-olive",
  partial: "bg-warn/15 text-warn",
  drift: "bg-bad/15 text-bad",
  idle: "bg-soft text-muted",
};

const TONE_LABEL: Record<string, string> = {
  good: "Passing",
  partial: "Partial",
  drift: "Drift",
  idle: "Not checked",
};

function latestByCapability(rows: CheckRow[]): LatestCheck[] {
  const seen = new Set<string>();
  const latest: LatestCheck[] = [];
  for (const row of rows) {
    if (seen.has(row.capability)) continue;
    seen.add(row.capability);
    latest.push({ capability: row.capability, result: row.result, detail: row.detail, ran_at: row.ran_at });
  }
  return latest;
}

export default async function HealthPage() {
  const admin = createAdminClient();
  const [{ data: profiles, error }, { data: checks, error: checkError }, { data: incidents }] = await Promise.all([
    admin.from("firmware_profiles").select("id, family, firmware_version, status").order("family").order("firmware_version"),
    admin.from("health_checks").select("profile_id, capability, result, detail, ran_at").order("ran_at", { ascending: false }).limit(2000),
    admin.from("drift_incidents").select("id, profile_id, capability, opened_at, detail, state").neq("state", "resolved").order("opened_at"),
  ]);

  if (databaseNotReady(error) || databaseNotReady(checkError)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Integration health</h1>
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          This part of the account is not in the database yet. In the Supabase SQL editor, run
          supabase/migrations/20261221000200_integration_health.sql and
          supabase/migrations/20261221000300_health_any_office.sql, then reload.
        </p>
      </div>
    );
  }

  const profileRows = (profiles ?? []) as Profile[];
  const checkRows = (checks ?? []) as CheckRow[];
  const byProfile = new Map<string, CheckRow[]>();
  for (const row of checkRows) {
    const list = byProfile.get(row.profile_id) ?? [];
    list.push(row);
    byProfile.set(row.profile_id, list);
  }
  const families = [...new Set(profileRows.map((row) => row.family))];
  const firmwares = [...new Set(profileRows.map((row) => row.firmware_version))];
  const profileAt = new Map(profileRows.map((row) => [`${row.family}\n${row.firmware_version}`, row]));
  const open = (incidents ?? []) as { id: string; profile_id: string; capability: string; opened_at: string; detail: string }[];
  const profileName = new Map(profileRows.map((row) => [row.id, `${familyLabel(row.family)} ${row.firmware_version}`]));

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Integration health</h1>
        <p className="mt-2 max-w-3xl text-muted">
          Each cell is one brand and firmware. A passing read means TraKoRi still matches that copier. A failed read is
          drift for every office on that firmware. Address-book writes and SMTP writes stay off this check until a
          reference device can add a test contact and remove it again.
        </p>
      </div>

      {profileRows.length === 0 ? (
        <div className="card p-10 text-center">
          <h2 className="text-xl font-semibold">No check has reported yet</h2>
          <p className="mt-2 text-muted">Any office PC running TraKoRi sends its read checks here.</p>
        </div>
      ) : (
        <div className="card overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="px-4 py-3 font-medium">Brand</th>
                {firmwares.map((firmware) => (
                  <th key={firmware} className="px-4 py-3 font-medium">{firmware}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {families.map((family) => (
                <tr key={family} className="border-b border-line align-top">
                  <th className="px-4 py-3 font-medium">{familyLabel(family)}</th>
                  {firmwares.map((firmware) => {
                    const profile = profileAt.get(`${family}\n${firmware}`);
                    if (!profile) return <td key={firmware} className="px-4 py-3 text-muted">None</td>;
                    const latest = latestByCapability(byProfile.get(profile.id) ?? []);
                    const tone = cellTone(latest);
                    const failed = failedCapability(latest);
                    const checked = latest[0]?.ran_at;
                    return (
                      <td key={firmware} className="px-4 py-3">
                        <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${TONE[tone]}`}>{TONE_LABEL[tone]}</span>
                        <p className="mt-2 text-muted">{checked ? ago(checked) : "Not checked"}</p>
                        {failed ? <p className="mt-1 text-bad">{failed} failed</p> : null}
                        <ul className="mt-2 space-y-1 text-xs text-muted">
                          {latest.map((check) => (
                            <li key={check.capability}>
                              {CAPABILITY_LABEL[check.capability as keyof typeof CAPABILITY_LABEL] ?? check.capability}: {check.result}
                            </li>
                          ))}
                        </ul>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <section className="card p-6">
        <h2 className="text-lg font-semibold">Open drift</h2>
        {open.length === 0 ? (
          <p className="mt-3 text-sm text-muted">No brand integration is failing.</p>
        ) : (
          <ul className="mt-4 divide-y divide-line text-sm">
            {open.map((incident) => (
              <li key={incident.id} className="py-3">
                <p className="font-medium">{profileName.get(incident.profile_id) ?? "Firmware"} · {CAPABILITY_LABEL[incident.capability as keyof typeof CAPABILITY_LABEL] ?? incident.capability}</p>
                <p className="mt-1 text-muted">{incident.detail || "The read check failed."} · Opened {ago(incident.opened_at)}</p>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
