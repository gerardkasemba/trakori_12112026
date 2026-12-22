import { requireDealer } from "@/lib/dealer";
import { toCsv } from "@/lib/csv";
import { canShip } from "@/lib/roles";
import { shipmentStillCovers, tonerNeeds } from "@/lib/ship-list";
import { createClient } from "@/lib/supabase/server";
import type { CopierMonitor, CopierPrediction } from "@/lib/types";

export const dynamic = "force-dynamic";

type CopierRow = {
  id: string;
  brand: string;
  model: string;
  serial_number: string;
  supplies: Record<string, number | null> | null;
  prediction: CopierPrediction | null;
  monitor: CopierMonitor | null;
};

export async function GET() {
  const { dealer, role } = await requireDealer();
  if (!canShip(role)) return new Response("Shipping is for office staff.", { status: 403 });
  const supabase = await createClient();
  const within = dealer.supply_ship_days ?? 14;
  const { data } = await supabase
    .from("clients")
    .select("business_name, address_line1, address_line2, city, region, postal_code, copiers(id, brand, model, serial_number, supplies, prediction, monitor)")
    .eq("status", "active")
    .order("business_name");
  const { data: shipments } = await supabase.from("supply_shipments").select("copier_id, supply_key, level_at_ship").is("cleared_at", null);
  const open = new Set(
    (shipments ?? [])
      .filter((shipment) => {
        const copier = (data ?? []).flatMap((client) => (client.copiers ?? []) as CopierRow[]).find((item) => item.id === shipment.copier_id);
        const level = copier?.supplies?.[shipment.supply_key];
        return shipmentStillCovers(shipment.level_at_ship, typeof level === "number" ? level : null);
      })
      .map((shipment) => `${shipment.copier_id}:${shipment.supply_key}`),
  );
  const rows: (string | number | null)[][] = [["Client", "Address", "City", "Region", "Postal code", "Copier", "Serial", "Color", "Days left", "Level"]];
  for (const client of data ?? []) {
    const address = [client.address_line1, client.address_line2].filter(Boolean).join(", ");
    for (const copier of (client.copiers ?? []) as CopierRow[]) {
      for (const need of tonerNeeds(copier.supplies, copier.prediction?.toner, copier.monitor?.forecast, within)) {
        if (open.has(`${copier.id}:${need.supplyKey}`)) continue;
        rows.push([
          client.business_name,
          address,
          client.city,
          client.region,
          client.postal_code,
          [copier.brand, copier.model].filter(Boolean).join(" "),
          copier.serial_number,
          need.color,
          need.days,
          need.level,
        ]);
      }
    }
  }
  return new Response(toCsv(rows), {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition": 'attachment; filename="trakori-toner-to-ship.csv"',
    },
  });
}
