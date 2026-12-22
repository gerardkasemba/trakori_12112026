import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { requireDealer } from "@/lib/dealer";
import { canDeleteClients, canEditClients } from "@/lib/roles";
import { createClient } from "@/lib/supabase/server";
import type { Client } from "@/lib/types";
import { deleteClientAction, updateClientAction } from "../../../actions";
import { ClientForm } from "../../../client-form";

export const metadata: Metadata = { title: "Edit client" };

export default async function EditClientPage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ delete?: string; owner?: string }>;
}) {
  const { id } = await params;
  const query = await searchParams;
  const deleteState = query.delete;
  const { dealer, role } = await requireDealer();
  if (!canEditClients(role)) redirect(`/dashboard/clients/${id}`);
  const supabase = await createClient();
  const { data } = await supabase.from("clients").select("*").eq("id", id).maybeSingle();
  const client = data as Client | null;
  if (!client) notFound();

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <div>
        <Link href={`/dashboard/clients/${client.id}`} className="text-sm text-muted underline-offset-4 hover:underline">
          {client.business_name}
        </Link>
        <h1 className="mt-1 text-3xl font-semibold">Edit client</h1>
      </div>
      {query.owner ? (
        <p role="status" className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          Only the account owner can do that.
        </p>
      ) : null}
      {dealer.status === "active" ? (
        <>
          <ClientForm action={updateClientAction.bind(null, client.id)} client={client} submitLabel="Save changes" />
          {canDeleteClients(role) ? <section className="card border-bad/30 p-6" aria-labelledby="delete-title">
            <h2 id="delete-title" className="text-lg font-semibold text-bad">
              Delete client
            </h2>
            <p className="mt-2 text-sm text-muted">
              Deletes the client, its copier history and its office connection. Their TraKoRi keeps printing; it just
              stops reporting to you. This cannot be undone.
            </p>
            {deleteState === "mismatch" ? <p className="mt-3 text-sm text-bad">The name did not match. Nothing was deleted.</p> : null}
            {deleteState === "failed" ? <p className="mt-3 text-sm text-bad">The client could not be deleted. Try again.</p> : null}
            <form action={deleteClientAction.bind(null, client.id)} className="mt-4 flex flex-wrap items-end gap-3">
              <div className="min-w-64 flex-1">
                <label htmlFor="confirm_name" className="label">
                  Type <strong>{client.business_name}</strong> to confirm
                </label>
                <input id="confirm_name" name="confirm_name" className="input" autoComplete="off" />
              </div>
              <button type="submit" className="btn btn-danger">
                Delete client
              </button>
            </form>
          </section> : null}
        </>
      ) : (
        <div className="card p-8 text-muted">Editing opens once your dealer account is approved.</div>
      )}
    </div>
  );
}
