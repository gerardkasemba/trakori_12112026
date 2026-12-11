import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ConnectionBadge, CopierStatus } from "@/components/status";
import { requireDealer } from "@/lib/dealer";
import { ago, connectionOf, dateTime, isToner, lowSupplies, pages, supplyLabel } from "@/lib/format";
import { createClient } from "@/lib/supabase/server";
import type { Client, Copier, Host } from "@/lib/types";
import { disconnectHostAction, newAccessCodeAction } from "../../actions";
import { CodePanel } from "./code-panel";

export const metadata: Metadata = { title: "Client" };

export default async function ClientPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ saved?: string; disconnected?: string; owner?: string }>;
}) {
  const { id } = await params;
  const notice = await searchParams;
  const { dealer } = await requireDealer();
  const supabase = await createClient();

  const [{ data: clientData }, { data: hostData }, { data: copierData }, { data: checkInData }] = await Promise.all([
    supabase.from("clients").select("*").eq("id", id).maybeSingle(),
    supabase.from("hosts").select("*").eq("client_id", id).order("paired_at", { ascending: false }),
    supabase.from("copiers").select("*").eq("client_id", id).order("brand").order("model"),
    supabase.from("check_ins").select("at, copier_count").eq("client_id", id).order("at", { ascending: false }).limit(8),
  ]);
  const client = clientData as Client | null;
  if (!client) notFound();
  const hosts = (hostData ?? []) as Host[];
  const copiers = (copierData ?? []) as Copier[];
  const checkIns = (checkInData ?? []) as { at: string; copier_count: number }[];
  const host = hosts.find((item) => !item.revoked_at) ?? null;
  const replaced = hosts.find((item) => item.revoked_at && item.revoked_reason === "replaced") ?? null;
  const connection = connectionOf(host);
  const canEdit = dealer.status === "active";
  const address = [client.address_line1, client.address_line2, [client.city, client.region, client.postal_code].filter(Boolean).join(" ")]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Link href="/dashboard" className="text-sm text-muted underline-offset-4 hover:underline">
            Clients
          </Link>
          <h1 className="mt-1 text-3xl font-semibold">{client.business_name}</h1>
          <p className="mt-1 text-muted">{address || "No address"}</p>
        </div>
        <div className="flex items-center gap-3">
          <ConnectionBadge state={connection} />
          {canEdit ? (
            <Link href={`/dashboard/clients/${client.id}/edit`} className="btn btn-secondary">
              Edit client
            </Link>
          ) : null}
        </div>
      </div>

      {notice.saved ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Changes saved.</p> : null}
      {notice.disconnected ? (
        <p role="status" className="rounded-lg border border-line bg-card px-4 py-3 text-sm">
          The office PC is disconnected. It stops sending readings at its next check-in. Make a new access code to connect again.
        </p>
      ) : null}
      {notice.owner ? (
        <p role="status" className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          Only the account owner can do that.
        </p>
      ) : null}
      {host && replaced ? (
        <p role="status" className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          {host.computer_name} replaced {replaced.computer_name}. If that was not expected, disconnect this PC and
          issue a new access code.
        </p>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-3">
        <section className="card p-6 lg:col-span-2" aria-labelledby="connection-title">
          <h2 id="connection-title" className="text-lg font-semibold">
            Office PC
          </h2>
          {host ? (
            <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-muted">Computer</dt>
                <dd className="font-medium">{host.computer_name || "Unnamed PC"}</dd>
              </div>
              <div>
                <dt className="text-muted">Last check-in</dt>
                <dd className="font-medium">
                  {ago(host.last_seen_at)} <span className="text-muted">({dateTime(host.last_seen_at)})</span>
                </dd>
              </div>
              <div>
                <dt className="text-muted">TraKoRi version</dt>
                <dd className="font-medium">{[host.host_version, host.platform].filter(Boolean).join(" on ") || "Unknown"}</dd>
              </div>
              <div>
                <dt className="text-muted">Connected since</dt>
                <dd className="font-medium">{dateTime(host.paired_at)}</dd>
              </div>
              {host.over_limit ? (
                <div className="sm:col-span-2">
                  <dd className="rounded-lg bg-bad/5 px-3 py-2 text-bad">
                    This office shares {host.copier_count} copiers; the client covers {client.copier_limit}. Update the
                    count under Edit client, or check the contract.
                  </dd>
                </div>
              ) : null}
            </dl>
          ) : (
            <p className="mt-3 text-sm text-muted">
              No PC is connected. Give the client an access code; they enter it in TraKoRi under Settings › Dealer
              connection.
            </p>
          )}
          {host && canEdit ? (
            <form action={disconnectHostAction.bind(null, client.id)} className="mt-6">
              <button type="submit" className="btn btn-danger">
                Disconnect this PC
              </button>
            </form>
          ) : null}
        </section>

        <section className="card p-6" aria-labelledby="code-title">
          <h2 id="code-title" className="text-lg font-semibold">
            Access code
          </h2>
          <div className="mt-4">
            <CodePanel
              action={newAccessCodeAction.bind(null, client.id)}
              hint={client.access_code_hint}
              expiresAt={client.access_code_expires_at}
              usedAt={client.access_code_used_at}
              connected={Boolean(host)}
              canEdit={canEdit}
            />
          </div>
        </section>
      </div>

      <section aria-labelledby="copiers-title">
        <h2 id="copiers-title" className="text-xl font-semibold">
          Copiers
        </h2>
        {copiers.length === 0 ? (
          <div className="card mt-4 p-8 text-center text-muted">
            {host ? "The office PC has not reported any copiers yet." : "Copiers appear here after the office connects."}
          </div>
        ) : (
          <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {copiers.map((copier) => {
              const low = lowSupplies(copier.supplies);
              const toners = Object.entries(copier.supplies ?? {}).filter(([key]) => isToner(key));
              const actions = [...(copier.prediction?.toner ?? []), ...(copier.prediction?.parts ?? [])].filter((line) => line.act);
              return (
                <Link
                  key={copier.id}
                  href={`/dashboard/clients/${client.id}/copiers/${copier.id}`}
                  className="card block p-5 transition-colors hover:border-olive"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="font-semibold">{[copier.brand, copier.model].filter(Boolean).join(" ") || "Copier"}</p>
                      <p className="text-sm text-muted">
                        {copier.serial_number ? `Serial ${copier.serial_number}` : "No serial read"} · {copier.ip_address || "No address"}
                      </p>
                    </div>
                    <CopierStatus status={copier.status} />
                  </div>
                  {toners.length ? (
                    <div className="mt-4 flex gap-1.5" aria-label="Toner levels">
                      {toners.map(([key, value]) => (
                        <div key={key} className="flex-1" title={`${supplyLabel(key)}: ${typeof value === "number" && value >= 0 ? `${value}%` : "not reported"}`}>
                          <div className="h-1.5 overflow-hidden rounded-full bg-soft">
                            <div
                              className={`h-full ${typeof value === "number" && value < 15 ? "bg-bad" : "bg-olive"}`}
                              style={{ width: `${typeof value === "number" && value >= 0 ? Math.min(100, value) : 0}%` }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : null}
                  <dl className="mt-4 grid grid-cols-2 gap-2 text-sm">
                    <div>
                      <dt className="text-muted">Pages</dt>
                      <dd className="font-medium">{pages(copier.total_pages) || "Not read"}</dd>
                    </div>
                    <div>
                      <dt className="text-muted">Alerts</dt>
                      <dd className={copier.alert_count ? "font-semibold text-bad" : "font-medium"}>{copier.alert_count || "None"}</dd>
                    </div>
                  </dl>
                  {low.length || actions.length ? (
                    <ul className="mt-3 space-y-1 text-sm text-bad">
                      {low.length ? <li>Low: {low.join(", ")}</li> : null}
                      {actions.slice(0, 2).map((line) => (
                        <li key={line.text}>{line.text}</li>
                      ))}
                    </ul>
                  ) : null}
                </Link>
              );
            })}
          </div>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="card p-6" aria-labelledby="details-title">
          <h2 id="details-title" className="text-lg font-semibold">
            Client details
          </h2>
          <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
            {[
              ["Contact", client.contact_name],
              ["Email", client.email],
              ["Phone", client.phone],
              ["Contract", client.contract_number],
              ["Copiers covered", String(client.copier_limit)],
              ["Monitoring", client.status === "active" ? "Active" : "Paused"],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-muted">{label}</dt>
                <dd className="font-medium">{value || "Not set"}</dd>
              </div>
            ))}
          </dl>
          {client.notes ? <p className="mt-4 whitespace-pre-line rounded-lg bg-soft p-3 text-sm">{client.notes}</p> : null}
        </section>

        <section className="card p-6" aria-labelledby="checkins-title">
          <h2 id="checkins-title" className="text-lg font-semibold">
            Recent check-ins
          </h2>
          {checkIns.length ? (
            <ul className="mt-4 divide-y divide-line text-sm">
              {checkIns.map((row) => (
                <li key={row.at} className="flex justify-between py-2">
                  <span>{dateTime(row.at)}</span>
                  <span className="text-muted">{row.copier_count} copiers</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-3 text-sm text-muted">None yet. The office PC checks in every 15 minutes once connected.</p>
          )}
        </section>
      </div>
    </div>
  );
}
