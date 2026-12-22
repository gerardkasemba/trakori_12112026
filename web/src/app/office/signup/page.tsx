import type { Metadata } from "next";
import { AuthShell } from "@/components/auth-shell";
import { pageMetadata } from "@/lib/seo";
import { OfficeSignupForm } from "./signup-form";

export const metadata: Metadata = pageMetadata({
  title: "Office sign up",
  description: "Create a TraKoRi office account for a business that runs TraKoRi on its own computer.",
  path: "/office/signup",
});

export default function OfficeSignupPage() {
  return (
    <AuthShell title="Create an office account">
      <p className="mb-4 text-sm text-muted">This is for an office that uses TraKoRi on its own. A copier dealer applies separately.</p>
      <OfficeSignupForm />
    </AuthShell>
  );
}
