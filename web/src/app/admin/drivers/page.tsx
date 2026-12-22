import type { Metadata } from "next";
import { DRIVER_BRANDS } from "@/lib/driver-brands";
import { listPoolDrivers, type PoolDriver } from "@/lib/driver-pool";
import { removePoolDriver, savePoolDriver } from "./actions";
import { DriverResult, PoolDriverForm } from "./pool-driver-form";

export const metadata: Metadata = { title: "Drivers" };

function sizeLabel(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${Math.round(bytes / (1024 * 1024))} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

export default async function DriversPage({ searchParams }: { searchParams: Promise<{ saved?: string; bad?: string; why?: string }> }) {
  const query = await searchParams;
  let rows: PoolDriver[] = [];
  let problem = "";
  try {
    rows = await listPoolDrivers();
  } catch (err) {
    const code = typeof err === "object" && err && "code" in err ? String((err as { code: string }).code) : "";
    problem = code === "42501" ? "grant" : "missing";
  }

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Drivers</h1>
        <p className="mt-2 max-w-2xl text-muted">
          Offices upload the driver on the copier. The file stays on that office PC. Nothing saved here is copied to those computers.
        </p>
      </div>
      {query.saved ? <DriverResult kind="ok" title="Driver saved" message="Saved here. Offices still upload the driver on the copier. This file is not copied to those PCs." /> : null}
      {query.bad === "table" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">The driver pool is not in the database yet. Run supabase/migrations/20261214000100_driver_pool.sql in the Supabase SQL editor, then reload.</p> : null}
      {query.bad === "1" ? <DriverResult kind="bad" title="That driver was not saved" message={query.why || "This file is larger than Supabase allows. Open Storage, then Settings, and raise Global file size limit. The free plan stops at 50 MB, and a printer driver is usually larger than that."} /> : null}
      {problem === "grant" ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">The driver table is there. In the Supabase SQL editor, run: GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE public.driver_pool TO service_role;</p> : null}
      {problem === "missing" ? <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">The driver list could not be read. Run supabase/migrations/20261214000100_driver_pool.sql in the Supabase SQL editor.</p> : null}
      <PoolDriverForm action={savePoolDriver} brands={DRIVER_BRANDS} />
      <section className="card p-6">
        <h2 className="text-lg font-semibold">In the pool</h2>
        {rows.length === 0 ? <p className="mt-3 text-sm text-muted">No brand has a driver yet. An office will be asked to upload one for that copier.</p> : (
          <ul className="mt-4 divide-y divide-line text-sm">
            {rows.map((row) => (
              <li key={row.brand} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span>
                  <span className="font-medium">{row.brand}</span>
                  <span className="mt-1 block text-muted">{row.label} · {row.filename} · {sizeLabel(row.bytes)}</span>
                </span>
                <form action={removePoolDriver}>
                  <input type="hidden" name="brand" value={row.brand} />
                  <button className="btn btn-secondary" type="submit">Remove</button>
                </form>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  );
}
