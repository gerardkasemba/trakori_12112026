import type { Metadata } from "next";
import { AuthShell } from "@/components/auth-shell";
import { safeNext } from "@/lib/redirects";
import { LoginForm } from "@/app/login/login-form";

export const metadata: Metadata = { title: "Office sign in" };

export default async function OfficeLoginPage({ searchParams }: { searchParams: Promise<{ next?: string }> }) {
  const params = await searchParams;
  const next = params.next && params.next.startsWith("/") ? params.next : "/account";
  return (
    <AuthShell title="Office sign in">
      <LoginForm next={safeNext(next)} office />
    </AuthShell>
  );
}
