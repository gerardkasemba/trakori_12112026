import type { Metadata } from "next";
import Link from "next/link";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Offices" };

export default async function OfficesPage() {
  const admin = createAdminClient();
  const [{ data }, { data: licenses }] = await Promise.all([
    admin.from("office_accounts").select("id, company_name, email, created_at").order("created_at", { ascending: false }),
    admin.from("licenses").select("office_id, status, valid_until").order("valid_until", { ascending: false }),
  ]);
  const licenseOf = new Map<string, { status: string; valid_until: string }>();
  for (const license of licenses ?? []) {
    if (!licenseOf.has(license.office_id)) licenseOf.set(license.office_id, license);
  }
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Offices</h1>
        <p className="mt-2 text-muted">Offices that pay TraKoRi, not a dealer. Open one to change its price or its key.</p>
      </div>
      <ul className="card divide-y divide-line">
        {(data ?? []).map((office) => {
          const license = licenseOf.get(office.id);
          return (
            <li key={office.id}>
              <Link href={`/admin/offices/${office.id}`} className="block px-5 py-3 hover:bg-soft">
                <span className="font-medium">{office.company_name}</span>
                <span className="ml-2 text-sm text-muted">{office.email}</span>
                <span className="mt-1 block text-sm text-muted">{license ? `${license.status} until ${license.valid_until}` : "No license yet"}</span>
              </Link>
            </li>
          );
        })}
        {(data ?? []).length === 0 ? <li className="px-5 py-6 text-muted">No offices yet.</li> : null}
      </ul>
    </>
  );
}
