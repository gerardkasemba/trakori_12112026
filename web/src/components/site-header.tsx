import Link from "next/link";
import { Logo } from "@/components/logo";

export function SiteHeader() {
  return (
    <header className="border-b border-line bg-paper/90">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-6 py-4">
        <Logo />
        <nav className="flex flex-wrap items-center gap-2 text-sm" aria-label="Main">
          <Link href="/#office" className="rounded-lg px-3 py-2 hover:bg-soft">
            For offices
          </Link>
          <Link href="/#dealers" className="rounded-lg px-3 py-2 hover:bg-soft">
            For dealers
          </Link>
          <Link href="/login" className="btn btn-secondary">
            Dealer sign in
          </Link>
        </nav>
      </div>
    </header>
  );
}
