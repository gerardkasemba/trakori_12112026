import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { AuthShell } from "@/components/auth-shell";
import { getSession } from "@/lib/dealer";
import { privateMetadata } from "@/lib/seo";
import { PasswordForm } from "./password-form";

export const metadata: Metadata = privateMetadata("New password", "/auth/update-password");

export default async function UpdatePasswordPage() {
  if (!(await getSession())) redirect("/login?failed=1");
  return (
    <AuthShell title="Choose a new password">
      <PasswordForm />
    </AuthShell>
  );
}
