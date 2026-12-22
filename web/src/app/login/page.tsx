import type { Metadata } from "next";
import { AuthShell } from "@/components/auth-shell";
import { safeNext } from "@/lib/redirects";
import { privateMetadata } from "@/lib/seo";
import { LoginForm } from "./login-form";

export const metadata: Metadata = privateMetadata("Dealer sign in", "/login");

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; confirmed?: string; failed?: string }>;
}) {
  const params = await searchParams;
  const notice = params.confirmed
    ? "Your email is confirmed. Sign in to continue."
    : params.failed
      ? "That link has expired or was already used. Sign in, or ask for a new link."
      : undefined;
  return (
    <AuthShell title="Dealer sign in">
      <LoginForm next={safeNext(params.next)} notice={notice} />
    </AuthShell>
  );
}
