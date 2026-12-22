import type { Metadata } from "next";
import { AuthShell } from "@/components/auth-shell";
import { OfficeSignupForm } from "./signup-form";

export const metadata: Metadata = { title: "Office sign up" };

export default function OfficeSignupPage() {
  return (
    <AuthShell title="Create an office account">
      <p className="mb-4 text-sm text-muted">This is for an office that uses TraKoRi on its own. A copier dealer applies separately.</p>
      <OfficeSignupForm />
    </AuthShell>
  );
}
