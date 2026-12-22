import type { Metadata } from "next";
import Link from "next/link";
import { listPayers } from "@/lib/paying";

export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "Paying" };

export default async function PayingPage() {
  const payers = await listPayers();
  const offices = payers.filter((payer) => payer.kind === "Office").length;
  const dealers = payers.length - offices;

  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Paying</h1>
        <p className="mt-2 text-muted">Offices and dealers with a paid license key. A free key is not listed. Each key can be entered on one PC.</p>
      </div>
      <p className="text-sm text-muted">{offices} {offices === 1 ? "office" : "offices"} · {dealers} {dealers === 1 ? "dealer" : "dealers"}</p>
      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line text-muted">
            <tr>
              <th className="px-5 py-3 font-medium">Company</th>
              <th className="px-5 py-3 font-medium">Key</th>
              <th className="px-5 py-3 font-medium">Kind</th>
              <th className="px-5 py-3 font-medium">Price</th>
              <th className="px-5 py-3 font-medium">Billing</th>
              <th className="px-5 py-3 font-medium">Valid until</th>
              <th className="px-5 py-3 font-medium">PC</th>
              <th className="px-5 py-3 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {payers.map((payer) => (
              <tr key={payer.id} className="border-b border-line last:border-0">
                <td className="px-5 py-4">
                  {payer.officeId ? (
                    <Link href={`/admin/offices/${payer.officeId}`} className="font-medium underline-offset-4 hover:underline">{payer.company}</Link>
                  ) : (
                    <span className="font-medium">{payer.company}</span>
                  )}
                  {payer.email ? <p className="text-muted">{payer.email}</p> : null}
                </td>
                <td className="px-5 py-4 font-mono tracking-wide">{payer.pc === "Not entered" ? "" : (payer.code || "Code not ready")}</td>
                <td className="px-5 py-4">{payer.kind}</td>
                <td className="px-5 py-4">{payer.amount}</td>
                <td className="px-5 py-4">{payer.billing}</td>
                <td className="px-5 py-4">{payer.validUntil}</td>
                <td className="px-5 py-4">{payer.pc}</td>
                <td className="px-5 py-4">{payer.payStatus}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {payers.length === 0 ? <p className="p-6 text-muted">No one is paying for a key yet.</p> : null}
      </div>
    </>
  );
}
