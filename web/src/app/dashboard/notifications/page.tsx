import type { Metadata } from "next";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { ALERT_KINDS } from "@/lib/attention";
import { requireDealer } from "@/lib/dealer";
import { mailReady, smsReady } from "@/lib/notify";
import { canManageTeam } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";
import { addRoute, removeRoute } from "./actions";

export const metadata: Metadata = { title: "Notifications" };

const LABEL: Record<string, string> = {
  down: "Copier down",
  jam: "Paper jam",
  service_code: "Service code",
  toner: "Toner under 10%",
  offline: "Office PC offline",
  integration_drift: "Brand integration drift",
};

type Route = {
  id: string;
  email: string;
  phone: string;
  kinds: string[];
  daily_summary: boolean;
};

export default async function NotificationsPage({
  searchParams,
}: {
  searchParams: Promise<{ saved?: string; bad?: string }>;
}) {
  const notice = await searchParams;
  const { dealer, role } = await requireDealer();
  if (!canManageTeam(role)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Notifications</h1>
        <p className="text-muted">Only the account owner chooses who is emailed or texted.</p>
      </div>
    );
  }
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("notification_routes")
    .select("id, email, phone, kinds, daily_summary")
    .eq("dealer_id", dealer.id)
    .order("created_at");
  if (databaseNotReady(error)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Notifications</h1>
        <DatabaseSetup />
      </div>
    );
  }
  const routes = (data ?? []) as Route[];
  const messages: Record<string, string> = {
    dest: "Enter an email address, a mobile number, or both.",
    email: "That email address is not valid.",
    kind: "Choose at least one kind of alert.",
    save: "That notification was not saved.",
  };

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <div>
        <p className="eyebrow">{dealer.company_name}</p>
        <h1 className="mt-1 text-3xl font-semibold">Notifications</h1>
        <p className="mt-2 text-muted">
          When a check-in finds something new, TraKoRi emails or texts the people below. The same problem is not sent
          again every 15 minutes. A daily summary replaces those messages for that person. Office PCs that go quiet are
          checked every 15 minutes, because they cannot report it themselves.
        </p>
      </div>

      {!(await mailReady()) ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          Email is not connected yet. An admin can set up Resend, or the server can have RESEND_API_KEY and RESEND_FROM.
        </p>
      ) : null}
      {!smsReady() ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          Texts are not connected yet. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM on the server.
        </p>
      ) : null}
      {notice.saved ? <p className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Saved.</p> : null}
      {notice.bad && messages[notice.bad] ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">{messages[notice.bad]}</p> : null}

      <ul className="space-y-3">
        {routes.map((route) => (
          <li key={route.id} className="card flex flex-wrap items-start justify-between gap-3 p-5">
            <div>
              <p className="font-medium">{[route.email, route.phone].filter(Boolean).join(" · ")}</p>
              <p className="mt-1 text-sm text-muted">
                {(route.kinds ?? []).map((kind) => LABEL[kind] ?? kind).join(", ")}
                {route.daily_summary ? " · Daily summary instead of each alert" : ""}
              </p>
            </div>
            <form action={removeRoute}>
              <input type="hidden" name="id" value={route.id} />
              <button type="submit" className="btn btn-danger">Remove</button>
            </form>
          </li>
        ))}
      </ul>

      <form action={addRoute} className="card space-y-4 p-5">
        <h2 className="text-lg font-semibold">Add someone</h2>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="email" className="label">Email</label>
            <input id="email" name="email" type="email" className="input" autoComplete="off" />
          </div>
          <div>
            <label htmlFor="phone" className="label">Mobile number</label>
            <input id="phone" name="phone" type="tel" className="input" placeholder="Country code, then the number" autoComplete="tel" />
          </div>
        </div>
        <fieldset>
          <legend className="label">Send these</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {ALERT_KINDS.map((kind) => (
              <label key={kind} className="flex items-center gap-2 text-sm">
                <input type="checkbox" name="kinds" value={kind} defaultChecked />
                {LABEL[kind]}
              </label>
            ))}
          </div>
        </fieldset>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="daily_summary" />
          Send a daily summary instead of an email for each alert
        </label>
        <button type="submit" className="btn btn-primary">Save</button>
      </form>
    </div>
  );
}
