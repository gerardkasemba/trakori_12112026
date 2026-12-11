import Link from "next/link";
import { Logo } from "@/components/logo";
import { requireDealer } from "@/lib/dealer";

export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  const { dealer, email, isAdmin } = await requireDealer();
  return (
    <div className="min-h-dvh">
      <header className="border-b border-line bg-ink text-paper">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-3">
          <div className="flex flex-wrap items-center gap-6">
            <Logo href="/dashboard" light />
            <nav className="flex flex-wrap gap-1 text-sm" aria-label="Dashboard">
              <Link href="/dashboard" className="rounded-lg px-3 py-2 hover:bg-white/10">
                Clients
              </Link>
              <Link href="/dashboard/clients/new" className="rounded-lg px-3 py-2 hover:bg-white/10">
                Add client
              </Link>
              {isAdmin ? (
                <Link href="/admin" className="rounded-lg px-3 py-2 hover:bg-white/10">
                  Admin
                </Link>
              ) : null}
            </nav>
          </div>
          <div className="flex items-center gap-4 text-sm">
            <span className="hidden text-paper/80 sm:inline">
              {dealer.company_name} · {email}
            </span>
            <form action="/logout" method="post">
              <button type="submit" className="rounded-lg border border-white/25 px-3 py-2 hover:bg-white/10">
                Sign out
              </button>
            </form>
          </div>
        </div>
      </header>
      {dealer.status !== "active" ? (
        <div className={dealer.status === "pending" ? "bg-warn/10" : "bg-bad/10"}>
          <p className="mx-auto max-w-7xl px-6 py-3 text-sm font-medium">
            {dealer.status === "pending"
              ? "Your dealer account is waiting for approval. You can look around; adding clients opens once it is approved."
              : "Your dealer account is suspended. Clients' TraKoRi keeps printing, but monitoring is paused. Contact TraKoRi."}
          </p>
        </div>
      ) : null}
      <main className="mx-auto max-w-7xl px-6 py-8">{children}</main>
    </div>
  );
}
