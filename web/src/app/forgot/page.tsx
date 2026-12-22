import type { Metadata } from "next";
import { AuthShell } from "@/components/auth-shell";
import { privateMetadata } from "@/lib/seo";
import { ForgotForm } from "./forgot-form";

export const metadata: Metadata = privateMetadata("Reset password", "/forgot");

export default function ForgotPage() {
  return (
    <AuthShell title="Reset your password">
      <ForgotForm />
    </AuthShell>
  );
}
