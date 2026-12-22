import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { canEditClients } from "@/lib/roles";
import { createClientAction } from "../../actions";
import { ClientForm } from "../../client-form";

export const metadata: Metadata = { title: "Add client" };

export default async function NewClientPage() {
  const { dealer, role } = await requireDealer();
  if (!canEditClients(role)) redirect("/dashboard");
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <Link href="/dashboard" className="text-sm text-muted underline-offset-4 hover:underline">
          Clients
        </Link>
        <h1 className="mt-1 text-3xl font-semibold">Add client</h1>
        <p className="mt-2 text-muted">
          After saving you get the client&apos;s access code. They enter it once in their TraKoRi settings.
        </p>
      </div>
      {dealer.status === "active" ? (
        <ClientForm action={createClientAction} submitLabel="Save and get access code" />
      ) : (
        <div className="card p-8 text-muted">Adding clients opens once your dealer account is approved.</div>
      )}
    </div>
  );
}
