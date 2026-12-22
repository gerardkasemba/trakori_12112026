import type { Metadata } from "next";
import Link from "next/link";
import { ClientFold } from "@/components/client-fold";
import { DatabaseSetup, databaseNotReady } from "@/components/database-setup";
import { requireDealer } from "@/lib/dealer";
import { canShip } from "@/lib/roles";
import { shipmentStillCovers, tonerNeeds } from "@/lib/ship-list";
import { createClient } from "@/lib/supabase/server";
import type { CopierMonitor, CopierPrediction } from "@/lib/types";
import { markShipped, setShipDays } from "./actions";

export const metadata: Metadata = { title: "Toner to ship" };

type CopierRow = {
  id: string;
  brand: string;
  model: string;
  serial_number: string;
  supplies: Record<string, number | null> | null;
  prediction: CopierPrediction | null;
  monitor: CopierMonitor | null;
};

type ClientRow = {
  id: string;
  business_name: string;
  address_line1: string;
  address_line2: string;
  city: string;
  region: string;
  postal_code: string;
  copiers: CopierRow[] | null;
};

type Shipment = { id: string; copier_id: string; supply_key: string; level_at_ship: number | null };

function addressOf(client: ClientRow): string {
  return [client.address_line1, client.address_line2, [client.city, client.region, client.postal_code].filter(Boolean).join(" ")]
    .filter(Boolean)
    .join(", ");
}

export default async function SuppliesPage({ searchParams }: { searchParams: Promise<{ saved?: string; bad?: string; client?: string }> }) {
  const notice = await searchParams;
  const { dealer, role } = await requireDealer();
  if (!canShip(role)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Toner to ship</h1>
        <p className="text-muted">Technicians work alerts and service. Shipping stays with the office staff.</p>
      </div>
    );
  }
  const supabase = await createClient();
  const within = dealer.supply_ship_days ?? 14;
  const [{ data, error }, shipmentsResult] = await Promise.all([
    supabase
      .from("clients")
      .select("id, business_name, address_line1, address_line2, city, region, postal_code, copiers(id, brand, model, serial_number, supplies, prediction, monitor)")
      .eq("status", "active")
      .order("business_name"),
    supabase.from("supply_shipments").select("id, copier_id, supply_key, level_at_ship").is("cleared_at", null),
  ]);
  if (databaseNotReady(error) || databaseNotReady(shipmentsResult.error)) {
    return (
      <div className="space-y-4">
        <h1 className="text-3xl font-semibold">Toner to ship</h1>
        <DatabaseSetup />
      </div>
    );
  }

  const shipments = (shipmentsResult.data ?? []) as Shipment[];
  const clients = (data ?? []) as ClientRow[];
  const copierById = new Map(clients.flatMap((client) => client.copiers ?? []).map((copier) => [copier.id, copier]));
  const installed = shipments.filter((shipment) => {
    const level = copierById.get(shipment.copier_id)?.supplies?.[shipment.supply_key];
    const current = typeof level === "number" ? level : null;
    return !shipmentStillCovers(shipment.level_at_ship, current);
  });
  for (const shipment of installed) {
    await supabase.from("supply_shipments").update({ cleared_at: new Date().toISOString() }).eq("id", shipment.id);
  }
  const covered = new Set(
    shipments
      .filter((shipment) => !installed.includes(shipment))
      .map((shipment) => `${shipment.copier_id}:${shipment.supply_key}`),
  );

  const groups = clients
    .map((client) => {
      const lines = (client.copiers ?? []).flatMap((copier) =>
        tonerNeeds(copier.supplies, copier.prediction?.toner, copier.monitor?.forecast, within)
          .filter((need) => !covered.has(`${copier.id}:${need.supplyKey}`))
          .map((need) => ({ ...need, copier })),
      );
      return { client, lines };
    })
    .filter((group) => group.lines.length > 0);

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">{dealer.company_name}</p>
          <h1 className="mt-1 text-3xl font-semibold">Toner to ship</h1>
          <p className="mt-2 max-w-2xl text-muted">
            Cartridges with {within} days or less left, grouped by client. Mark shipped and it stays off this list
            until the new cartridge is installed and the level jumps.
          </p>
        </div>
        <a href="/dashboard/supplies/export" className="btn btn-secondary">
          Download CSV
        </a>
      </div>

      {notice.saved ? <p className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">The shipping window was saved.</p> : null}

      <form action={setShipDays} className="card flex flex-wrap items-end gap-3 p-5">
        <div>
          <label htmlFor="days" className="label">Show toner with this many days left, or fewer</label>
          <input id="days" name="days" type="number" min={1} max={90} defaultValue={within} className="input w-28" />
        </div>
        <button type="submit" className="btn btn-primary">Save</button>
      </form>

      {groups.length === 0 ? (
        <div className="card p-10 text-center">
          <h2 className="text-xl font-semibold">Nothing to ship</h2>
          <p className="mt-2 text-muted">Toner shows up here once a copier has enough readings to estimate days left.</p>
        </div>
      ) : (
        <div className="space-y-3">
        {groups.map(({ client, lines }) => (
          <ClientFold
            key={client.id}
            open={notice.client === client.id || groups.length === 1}
            title={client.business_name}
            detail={addressOf(client) || "No address"}
            badge={lines.length === 1 ? "1 cartridge" : `${lines.length} cartridges`}
          >
            <div className="flex justify-end px-5 py-3">
              <Link href={`/dashboard/clients/${client.id}`} className="text-sm font-medium text-olive underline-offset-4 hover:underline">
                Open client
              </Link>
            </div>
            <ul className="divide-y divide-line md:hidden">
              {lines.map((line) => (
                <li key={`${line.copier.id}-${line.supplyKey}`} className="space-y-3 px-5 py-4 text-sm">
                  <div>
                    <p className="font-medium">{[line.copier.brand, line.copier.model].filter(Boolean).join(" ") || "Copier"}</p>
                    <p className="text-muted">{line.copier.serial_number ? `Serial ${line.copier.serial_number}` : "No serial"}</p>
                  </div>
                  <dl className="grid grid-cols-3 gap-2">
                    <div>
                      <dt className="text-muted">Color</dt>
                      <dd>{line.color}</dd>
                    </div>
                    <div>
                      <dt className="text-muted">Days left</dt>
                      <dd className="font-semibold">{line.days}</dd>
                    </div>
                    <div>
                      <dt className="text-muted">Level</dt>
                      <dd>{line.level == null ? "Not read" : `${line.level}%`}</dd>
                    </div>
                  </dl>
                  <form action={markShipped}>
                    <input type="hidden" name="client_id" value={client.id} />
                    <input type="hidden" name="copier_id" value={line.copier.id} />
                    <input type="hidden" name="supply_key" value={line.supplyKey} />
                    <input type="hidden" name="color" value={line.color} />
                    <input type="hidden" name="level" value={line.level ?? ""} />
                    <button type="submit" className="btn btn-primary w-full">Mark shipped</button>
                  </form>
                </li>
              ))}
            </ul>
            <table className="hidden w-full text-left text-sm md:table">
              <thead className="text-muted">
                <tr>
                  <th scope="col" className="px-5 py-3 font-medium">Copier</th>
                  <th scope="col" className="px-5 py-3 font-medium">Color</th>
                  <th scope="col" className="px-5 py-3 font-medium">Days left</th>
                  <th scope="col" className="px-5 py-3 font-medium">Level</th>
                  <th scope="col" className="px-5 py-3 font-medium"><span className="sr-only">Ship</span></th>
                </tr>
              </thead>
              <tbody>
                {lines.map((line) => (
                  <tr key={`${line.copier.id}-${line.supplyKey}`} className="border-t border-line">
                    <td className="px-5 py-3">
                      <div className="font-medium">{[line.copier.brand, line.copier.model].filter(Boolean).join(" ") || "Copier"}</div>
                      <div className="text-muted">{line.copier.serial_number ? `Serial ${line.copier.serial_number}` : "No serial"}</div>
                    </td>
                    <td className="px-5 py-3">{line.color}</td>
                    <td className="px-5 py-3 font-semibold">{line.days}</td>
                    <td className="px-5 py-3">{line.level == null ? "Not read" : `${line.level}%`}</td>
                    <td className="px-5 py-3 text-right">
                      <form action={markShipped}>
                        <input type="hidden" name="client_id" value={client.id} />
                        <input type="hidden" name="copier_id" value={line.copier.id} />
                        <input type="hidden" name="supply_key" value={line.supplyKey} />
                        <input type="hidden" name="color" value={line.color} />
                        <input type="hidden" name="level" value={line.level ?? ""} />
                        <button type="submit" className="btn btn-primary">Mark shipped</button>
                      </form>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ClientFold>
        ))}
        </div>
      )}
    </div>
  );
}
