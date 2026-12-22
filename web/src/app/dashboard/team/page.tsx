import type { Metadata } from "next";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { requireDealer } from "@/lib/dealer";
import { canManageTeam } from "@/lib/roles";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { changeRole, inviteMember, removeMember } from "./actions";

export const metadata: Metadata = { title: "Team" };

const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  staff: "Staff",
  technician: "Technician",
};

type Member = { user_id: string; role: string; email: string };
type Invite = { id: string; email: string; role: string; accepted_at: string | null };

export default async function TeamPage({
  searchParams,
}: {
  searchParams: Promise<{ sent?: string; removed?: string; saved?: string; owner?: string; bad?: string; email?: string; last?: string; member?: string }>;
}) {
  const notice = await searchParams;
  const { dealer, role, email, userId } = await requireDealer();
  if (!canManageTeam(role)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Team</h1>
        <p className="text-muted">Only the account owner can invite people or change roles.</p>
      </div>
    );
  }
  if (email) {
    await createAdminClient()
      .from("dealer_members")
      .update({ email: email.toLowerCase() })
      .eq("user_id", userId)
      .eq("dealer_id", dealer.id)
      .eq("email", "");
  }
  const supabase = await createClient();
  const [{ data: members, error }, { data: invites, error: inviteError }] = await Promise.all([
    supabase.from("dealer_members").select("user_id, role, email").eq("dealer_id", dealer.id),
    supabase.from("dealer_invites").select("id, email, role, accepted_at").eq("dealer_id", dealer.id).is("accepted_at", null),
  ]);
  if (databaseNotReady(error) || databaseNotReady(inviteError)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Team</h1>
        <DatabaseSetup />
      </div>
    );
  }
  const people = (members ?? []) as Member[];
  const pending = (invites ?? []) as Invite[];

  return (
    <div className="space-y-8">
      <div>
        <p className="eyebrow">{dealer.company_name}</p>
        <h1 className="mt-1 text-3xl font-semibold">Team</h1>
        <p className="mt-2 max-w-2xl text-muted">
          Owners can do everything, including billing and inviting people. Staff manage clients and copiers. Technicians
          work alerts and service. They cannot delete clients or make access codes.
        </p>
      </div>

      {notice.sent ? <p className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Invitation saved. If they already have an account, it joins this dealer the next time they sign in.</p> : null}
      {notice.removed ? <p className="rounded-lg border border-line bg-card px-4 py-3 text-sm">That person was removed.</p> : null}
      {notice.saved ? <p className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Role saved.</p> : null}
      {notice.last ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">The account needs at least one owner.</p> : null}
      {notice.email ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Enter a valid email address.</p> : null}
      {notice.member ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">That person is already on the team.</p> : null}
      {notice.bad ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">That change was not saved.</p> : null}

      <ul className="card divide-y divide-line">
        {people.map((person) => (
          <li key={person.user_id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
            <div>
              <p className="font-medium">{person.email || (person.user_id === userId ? email : "No email stored")}</p>
              <p className="text-sm text-muted">{ROLE_LABEL[person.role] ?? person.role}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <form action={changeRole} className="flex items-center gap-2">
                <input type="hidden" name="user_id" value={person.user_id} />
                <label className="sr-only" htmlFor={`role-${person.user_id}`}>Role</label>
                <select id={`role-${person.user_id}`} name="role" defaultValue={person.role} className="input w-auto">
                  <option value="owner">Owner</option>
                  <option value="staff">Staff</option>
                  <option value="technician">Technician</option>
                </select>
                <button type="submit" className="btn btn-secondary">Save role</button>
              </form>
              <form action={removeMember}>
                <input type="hidden" name="user_id" value={person.user_id} />
                <button type="submit" className="btn btn-danger">Remove</button>
              </form>
            </div>
          </li>
        ))}
      </ul>

      {pending.length ? (
        <section>
          <h2 className="text-lg font-semibold">Waiting to sign in</h2>
          <ul className="card mt-3 divide-y divide-line">
            {pending.map((invite) => (
              <li key={invite.id} className="flex items-center justify-between px-5 py-3 text-sm">
                <span>{invite.email}</span>
                <span className="text-muted">{ROLE_LABEL[invite.role] ?? invite.role}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <form action={inviteMember} className="card grid gap-4 p-5 sm:grid-cols-[1fr_12rem_auto] sm:items-end">
        <div>
          <label htmlFor="email" className="label">Email</label>
          <input id="email" name="email" type="email" required className="input" autoComplete="off" />
        </div>
        <div>
          <label htmlFor="role" className="label">Role</label>
          <select id="role" name="role" className="input" defaultValue="staff">
            <option value="staff">Staff</option>
            <option value="technician">Technician</option>
            <option value="owner">Owner</option>
          </select>
        </div>
        <button type="submit" className="btn btn-primary">Invite</button>
      </form>
    </div>
  );
}
