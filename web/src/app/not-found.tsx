import Link from "next/link";
import { Logo } from "@/components/logo";

export default function NotFound() {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-6 px-6 text-center">
      <Logo />
      <h1 className="text-3xl font-semibold">Page not found</h1>
      <Link href="/" className="btn btn-primary">
        Go home
      </Link>
    </main>
  );
}
