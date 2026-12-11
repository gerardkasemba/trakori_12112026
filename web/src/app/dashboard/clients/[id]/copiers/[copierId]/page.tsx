import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { CopierStatus, LevelBar } from "@/components/status";
import { requireDealer } from "@/lib/dealer";
import { ago, dateTime, pages, supplyLabel } from "@/lib/format";
import { createClient } from "@/lib/supabase/server";
import type { Copier, CopierReading, PredictionLine } from "@/lib/types";

export const metadata: Metadata = { title: "Copier" };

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

export default async function CopierPage({ params }: { params: Promise<{ id: string; copierId: string }> }) {
  const { id, copierId } = await params;
  await requireDealer();
  const supabase = await createClient();
  const [{ data: copierData }, { data: clientData }, { data: readingData }] = await Promise.all([
    supabase.from("copiers").select("*").eq("id", copierId).eq("client_id", id).maybeSingle(),
    supabase.from("clients").select("business_name").eq("id", id).maybeSingle(),
    supabase.from("copier_readings").select("*").eq("copier_id", copierId).order("read_at", { ascending: false }).limit(30),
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
        <div className="text-right">
          <CopierStatus status={copier.status} />
          <p className="mt-2 text-sm text-muted">Reported {ago(copier.last_seen_at)}</p>
        </div>
      </div>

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
