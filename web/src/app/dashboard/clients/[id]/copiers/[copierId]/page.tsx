import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { CopierStatus, LevelBar } from "@/components/status";
import { requireDealer } from "@/lib/dealer";
import { ago, dateTime, pages, supplyLabel } from "@/lib/format";
import { canEditClients } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";
import type { Copier, CopierReading, PredictionLine } from "@/lib/types";
import { saveCopierNotes } from "./actions";

export const metadata: Metadata = { title: "Copier" };

type Repair = {
  id: string;
  problem: string;
  status: string;
  created_at: string;
  closed_at: string | null;
  total_pages: number | null;
  black_pages: number | null;
  color_pages: number | null;
  alerts_at_open: string[] | null;
  opened_by: string;
};

function Lines({ lines }: { lines: (PredictionLine | undefined)[] }) {
  const shown = lines.filter((line): line is PredictionLine => Boolean(line?.text));
  if (!shown.length) return <p className="text-sm text-muted">Nothing yet.</p>;
  return (
    <ul className="space-y-2 text-sm">
      {shown.map((line) => (
        <li key={line.text} className={`rounded-lg px-3 py-2 ${line.act ? "bg-bad/5 font-medium text-bad" : "bg-soft"}`}>
          {line.text}
        </li>
      ))}
    </ul>
  );
}

export default async function CopierPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string; copierId: string }>;
  searchParams: Promise<{ notes?: string }>;
}) {
  const { id, copierId } = await params;
  const notice = await searchParams;
  const { dealer, role } = await requireDealer();
  const supabase = await createClient();
  const [{ data: copierData }, { data: clientData }, { data: readingData }, ticketResult] = await Promise.all([
    supabase.from("copiers").select("*").eq("id", copierId).eq("client_id", id).maybeSingle(),
    supabase.from("clients").select("business_name").eq("id", id).maybeSingle(),
    supabase.from("copier_readings").select("*").eq("copier_id", copierId).order("read_at", { ascending: false }).limit(30),
    supabase.from("service_tickets").select("id, problem, status, created_at, closed_at, total_pages, black_pages, color_pages, alerts_at_open, opened_by").eq("copier_id", copierId).order("created_at", { ascending: false }),
  ]);
  const copier = copierData as Copier | null;
  if (!copier || !clientData) notFound();
  const readings = (readingData ?? []) as CopierReading[];
  const monitor = copier.monitor ?? {};
  const prediction = copier.prediction ?? {};
  const name = [copier.brand, copier.model].filter(Boolean).join(" ") || "Copier";
  const readAt = monitor.read_at ? new Date(monitor.read_at * 1000).toISOString() : null;
  const supplies = Object.entries(copier.supplies ?? {});

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Link href={`/dashboard/clients/${id}`} className="text-sm text-muted underline-offset-4 hover:underline">
            {clientData.business_name}
          </Link>
          <h1 className="mt-1 text-3xl font-semibold">{name}</h1>
          <p className="mt-1 text-muted">
            {[copier.serial_number && `Serial ${copier.serial_number}`, copier.ip_address, copier.share_name && `Shared as ${copier.share_name}`]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className="flex flex-col items-stretch gap-3 sm:items-end">
          <CopierStatus status={copier.status} />
          <p className="text-sm text-muted">Reported {ago(copier.last_seen_at)}</p>
          <Link href={`/dashboard/tickets/new?client=${id}&copier=${copier.id}`} className="btn btn-primary">Open ticket</Link>
        </div>
      </div>

      {notice.notes === "1" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Notes saved. A check-in will not erase them.</p> : null}
      {notice.notes === "0" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Notes were not saved. Run the latest migration in the Supabase SQL editor, then try again.</p> : null}

      <section className="card p-6" aria-labelledby="dealer-notes-title">
        <h2 id="dealer-notes-title" className="text-lg font-semibold">Your notes</h2>
        <p className="mt-1 text-sm text-muted">Location, asset tag, install date, and notes stay here. The office PC does not send them, and a check-in cannot change them.</p>
        {canEditClients(role) && dealer.status === "active" ? (
          <form action={saveCopierNotes.bind(null, id, copier.id)} className="mt-4 grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="location" className="label">Location</label>
              <input id="location" name="location" defaultValue={copier.location ?? ""} maxLength={120} placeholder="2nd floor, by HR" className="input" autoComplete="off" />
            </div>
            <div>
              <label htmlFor="asset_tag" className="label">Asset tag</label>
              <input id="asset_tag" name="asset_tag" defaultValue={copier.asset_tag ?? ""} maxLength={40} className="input" autoComplete="off" />
            </div>
            <div>
              <label htmlFor="installed_on" className="label">Install date</label>
              <input id="installed_on" name="installed_on" type="date" defaultValue={copier.installed_on ?? ""} className="input" />
            </div>
            <div className="sm:col-span-2">
              <label htmlFor="dealer_notes" className="label">Notes</label>
              <textarea id="dealer_notes" name="dealer_notes" rows={3} maxLength={2000} defaultValue={copier.dealer_notes ?? ""} className="input py-2" />
            </div>
            <div>
              <button type="submit" className="btn btn-secondary">Save notes</button>
            </div>
          </form>
        ) : (
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
            <div><dt className="text-muted">Location</dt><dd className="font-medium">{copier.location || "Not set"}</dd></div>
            <div><dt className="text-muted">Asset tag</dt><dd className="font-medium">{copier.asset_tag || "Not set"}</dd></div>
            <div><dt className="text-muted">Install date</dt><dd className="font-medium">{copier.installed_on || "Not set"}</dd></div>
            {copier.dealer_notes ? <div className="sm:col-span-2"><dt className="text-muted">Notes</dt><dd className="whitespace-pre-line font-medium">{copier.dealer_notes}</dd></div> : null}
          </dl>
        )}
      </section>

      <section className="card p-6" aria-labelledby="repairs-title">
        <h2 id="repairs-title" className="text-lg font-semibold">Repair history</h2>
        {databaseNotReady(ticketResult.error) ? <div className="mt-4"><DatabaseSetup /></div> : null}
        {!ticketResult.error && (ticketResult.data ?? []).length === 0 ? <p className="mt-3 text-sm text-muted">No tickets yet.</p> : null}
        <ul className="mt-4 space-y-3">
          {((ticketResult.data ?? []) as Repair[]).map((ticket) => (
            <li key={ticket.id} className="rounded-lg bg-soft px-3 py-2 text-sm">
              <p className="font-medium">{ticket.problem}</p>
              <p className="text-muted">
                {ticket.status} · Opened {dateTime(ticket.created_at)}
                {ticket.closed_at ? ` · Done ${dateTime(ticket.closed_at)}` : ""}
                {typeof ticket.total_pages === "number" ? ` · ${pages(ticket.total_pages)} pages at open` : ""}
              </p>
              {(ticket.alerts_at_open ?? []).length ? <p className="text-muted">Alerts then: {ticket.alerts_at_open?.join("; ")}</p> : null}
            </li>
          ))}
        </ul>
      </section>

      <div className="grid gap-6 lg:grid-cols-3">
        <section className="card p-6" aria-labelledby="meters-title">
          <h2 id="meters-title" className="text-lg font-semibold">
            Page counts
          </h2>
          {monitor.meters?.length ? (
            <dl className="mt-4 space-y-2 text-sm">
              {monitor.meters.map((meter) => (
                <div key={meter.label} className="flex justify-between">
                  <dt className="text-muted">{meter.label}</dt>
                  <dd className="font-medium tabular-nums">{pages(meter.pages)}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="mt-3 text-sm text-muted">Not read yet.</p>
          )}
          <p className="mt-4 text-xs text-muted">{readAt ? `Read ${dateTime(readAt)}` : ""}</p>
        </section>

        <section className="card p-6" aria-labelledby="supplies-title">
          <h2 id="supplies-title" className="text-lg font-semibold">
            Toner and parts
          </h2>
          <div className="mt-4 space-y-3">
            {supplies.length ? (
              supplies.map(([key, value]) => <LevelBar key={key} label={supplyLabel(key)} percent={value} />)
            ) : (
              <p className="text-sm text-muted">Not reported.</p>
            )}
          </div>
        </section>

        <section className="card p-6" aria-labelledby="paper-title">
          <h2 id="paper-title" className="text-lg font-semibold">
            Paper
          </h2>
          <div className="mt-4 space-y-3">
            {monitor.paper?.length ? (
              monitor.paper.map((tray) => <LevelBar key={tray.name} label={tray.label || tray.name} percent={tray.percent} />)
            ) : (
              <p className="text-sm text-muted">Not reported.</p>
            )}
          </div>
        </section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card p-6" aria-labelledby="alerts-title">
          <h2 id="alerts-title" className="text-lg font-semibold">
            Alerts now
          </h2>
          {monitor.alerts?.length ? (
            <ul className="mt-4 space-y-2 text-sm">
              {monitor.alerts.map((alert) => (
                <li key={alert.text} className={`rounded-lg px-3 py-2 ${alert.severity === "critical" ? "bg-bad/10 font-medium text-bad" : "bg-warn/10 text-warn"}`}>
                  {alert.text}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">No alerts.</p>
          )}
          {monitor.codes?.length ? (
            <p className="mt-4 text-sm">
              <span className="text-muted">Service codes:</span> <span className="font-mono">{monitor.codes.join(", ")}</span>
            </p>
          ) : null}
          {monitor.history?.length ? (
            <details className="mt-4 text-sm">
              <summary className="cursor-pointer font-medium">Earlier alerts ({monitor.history.length})</summary>
              <ul className="mt-2 space-y-1">
                {[...monitor.history].reverse().map((item, index) => (
                  <li key={`${item.text}-${index}`} className="flex justify-between gap-4">
                    <span>{item.text}</span>
                    <span className="shrink-0 text-muted">{item.at ? dateTime(new Date(item.at * 1000).toISOString()) : ""}</span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </section>

        <section className="card p-6" aria-labelledby="forecast-title">
          <h2 id="forecast-title" className="text-lg font-semibold">
            Forecast
          </h2>
          {prediction.history ? <p className="mt-2 text-sm text-muted">{prediction.history}</p> : null}
          <div className="mt-4 space-y-5">
            <div>
              <h3 className="eyebrow mb-2">Toner</h3>
              <Lines lines={prediction.toner ?? []} />
            </div>
            <div>
              <h3 className="eyebrow mb-2">Parts</h3>
              <Lines lines={prediction.parts ?? []} />
            </div>
            <div>
              <h3 className="eyebrow mb-2">Copier</h3>
              <Lines lines={[prediction.life, prediction.size, prediction.lease]} />
            </div>
          </div>
        </section>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card p-6" aria-labelledby="health-title">
          <h2 id="health-title" className="text-lg font-semibold">
            Device health
          </h2>
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
            <div>
              <dt className="text-muted">Firmware</dt>
              <dd className="font-medium">{monitor.firmware || "Not read"}</dd>
            </div>
            <div>
              <dt className="text-muted">Running for</dt>
              <dd className="font-medium">{monitor.uptime || "Not read"}</dd>
            </div>
            <div>
              <dt className="text-muted">Restarts seen</dt>
              <dd className="font-medium">{monitor.restarts ?? 0}</dd>
            </div>
            <div>
              <dt className="text-muted">Scans today</dt>
              <dd className="font-medium">
                {monitor.scans?.today ?? 0}
                {monitor.scans?.failed ? <span className="ml-2 text-bad">{monitor.scans.failed} failed to send</span> : null}
              </dd>
            </div>
            <div>
              <dt className="text-muted">In service since</dt>
              <dd className="font-medium">{copier.in_service || "Not entered"}</dd>
            </div>
            <div>
              <dt className="text-muted">Lease ends</dt>
              <dd className="font-medium">{copier.lease_end || "Not entered"}</dd>
            </div>
          </dl>
        </section>

        <section className="card p-6" aria-labelledby="security-title">
          <h2 id="security-title" className="text-lg font-semibold">
            Security check
          </h2>
          {monitor.security?.length ? (
            <ul className="mt-4 space-y-2 text-sm">
              {monitor.security.map((line) => {
                const fine = /no problem|not checked|did not answer/i.test(line);
                return (
                  <li key={line} className={`rounded-lg px-3 py-2 ${fine ? "bg-soft" : "bg-bad/5 font-medium text-bad"}`}>
                    {line}
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">Not checked yet.</p>
          )}
        </section>
      </div>

      <section className="card overflow-x-auto" aria-labelledby="history-title">
        <h2 id="history-title" className="px-6 pt-6 text-lg font-semibold">
          Readings
        </h2>
        {readings.length ? (
          <table className="mt-4 w-full min-w-[560px] text-left text-sm">
            <thead className="border-y border-line text-muted">
              <tr>
                <th scope="col" className="px-6 py-3 font-medium">Read</th>
                <th scope="col" className="px-6 py-3 font-medium">Total pages</th>
                <th scope="col" className="px-6 py-3 font-medium">Pages since previous</th>
                <th scope="col" className="px-6 py-3 font-medium">Alerts</th>
              </tr>
            </thead>
            <tbody>
              {readings.map((reading, index) => {
                const previous = readings[index + 1];
                const delta =
                  typeof reading.total_pages === "number" && typeof previous?.total_pages === "number"
                    ? reading.total_pages - previous.total_pages
                    : null;
                return (
                  <tr key={reading.id} className="border-b border-line last:border-0">
                    <td className="px-6 py-3">{dateTime(reading.read_at)}</td>
                    <td className="px-6 py-3 tabular-nums">{pages(reading.total_pages)}</td>
                    <td className="px-6 py-3 tabular-nums">{delta === null ? "" : pages(delta)}</td>
                    <td className="px-6 py-3">{reading.alerts?.length ? reading.alerts.map((alert) => alert.text).join(", ") : ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : (
          <p className="px-6 pb-6 pt-3 text-sm text-muted">No readings yet.</p>
        )}
      </section>
    </div>
  );
}
