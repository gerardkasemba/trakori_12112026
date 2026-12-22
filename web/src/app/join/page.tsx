import type { Metadata } from "next";
import { SiteHeader } from "@/components/site-header";
import { pageMetadata } from "@/lib/seo";
import { JoinForm } from "./join-form";

export const metadata: Metadata = pageMetadata({
  title: "Become a dealer",
  description: "Apply to become a TraKoRi dealer and manage client copiers, alerts, and scan-to-email from one dashboard.",
  path: "/join",
});

export default async function JoinPage({ searchParams }: { searchParams: Promise<{ missing?: string }> }) {
  const { missing } = await searchParams;
  return (
    <>
      <SiteHeader />
      <main className="mx-auto grid max-w-6xl gap-10 px-6 py-12 lg:grid-cols-[1fr_2fr]">
        <div>
          <p className="eyebrow">Dealers</p>
          <h1 className="mt-2 text-3xl font-semibold">Become a TraKoRi dealer</h1>
          <p className="mt-4 text-muted">
            Install TraKoRi at your clients and watch their copiers from one dashboard: status, page counts, toner,
            alerts and forecasts.
          </p>
          <ol className="mt-6 space-y-3 text-sm">
            <li><strong>1.</strong> Apply with this form and confirm your email.</li>
            <li><strong>2.</strong> TraKoRi approves your account.</li>
            <li><strong>3.</strong> Add a client. You get an access code for that client.</li>
            <li><strong>4.</strong> The client enters the code in TraKoRi under Settings › Dealer connection.</li>
          </ol>
          {missing ? (
            <p className="mt-6 rounded-lg border border-warn/30 bg-warn/5 p-4 text-sm text-warn">
              You are signed in, but this sign-in is not part of a dealer account. Ask your dealership&apos;s owner to
              add you, or sign out and apply with your work email.
            </p>
          ) : null}
        </div>
        <JoinForm />
      </main>
    </>
  );
}
