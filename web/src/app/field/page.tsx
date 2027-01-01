import type { Metadata } from "next";
import Link from "next/link";
import { SiteHeader } from "@/components/site-header";
import { officeSiteOpen } from "@/lib/office-gate";
import { loadSitePublic } from "@/lib/site-home";
import { pageMetadata } from "@/lib/seo";

export const metadata: Metadata = pageMetadata({
  title: "Field Tool",
  description: "Download the free TraKoRi Field Tool. A copier technician runs it on their own laptop to pull an address book and scan-to-email settings, then save or push them.",
  path: "/field",
});

export const dynamic = "force-dynamic";

export default async function FieldPage() {
  const site = await loadSitePublic();
  const windows = site.downloads.fieldWindows;
  const mac = site.downloads.fieldMac;
  const unix = site.downloads.fieldUnix;
  return (
    <>
      <SiteHeader officeOpen={officeSiteOpen(site.homepage)} />
      <main className="mx-auto max-w-5xl px-6 py-12">
        <div className="overflow-hidden rounded-3xl border border-line bg-card">
          <img src="/field-download-hero.jpg" alt="TraKoRi Field Tool" className="w-full" />
          <div className="px-6 py-8 sm:px-8">
            <p className="eyebrow">For technicians</p>
            <h1 className="mt-2 text-3xl font-semibold">TraKoRi Field Tool</h1>
            <p className="mt-3 max-w-2xl text-muted">
              This is the free standalone download for a copier technician.
              Open it on your laptop, accept the agreement, connect to one copier, pull the address book and scan-to-email settings, then save a file or push them to another copier.
            </p>
          </div>
        </div>
        <div className="mt-8 grid gap-4 sm:grid-cols-3">
          <div className="rounded-2xl border border-line bg-card p-6">
            <div className="text-base font-semibold">Windows</div>
            <p className="mt-2 text-sm text-muted">Download <span className="font-medium text-ink">TraKoRi-Field-Setup.exe</span>. Setup shows the TraKoRi logo and asks you to accept the agreement.</p>
            {windows ? (
              <a href={windows} className="btn btn-primary mt-4">Download TraKoRi-Field-Setup.exe</a>
            ) : (
              <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
            )}
          </div>
          <div className="rounded-2xl border border-line bg-card p-6">
            <div className="text-base font-semibold">Mac</div>
            <p className="mt-2 text-sm text-muted">Download <span className="font-medium text-ink">TraKoRi-Field.pkg</span>. Open it to install TraKoRi Field on an Intel or Apple Silicon Mac. The tool asks you to accept the agreement before you connect.</p>
            {mac ? (
              <a href={mac} className="btn btn-secondary mt-4">Download TraKoRi-Field.pkg</a>
            ) : (
              <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
            )}
          </div>
          <div className="rounded-2xl border border-line bg-card p-6">
            <div className="text-base font-semibold">Linux</div>
            <p className="mt-2 text-sm text-muted">Download <span className="font-medium text-ink">TraKoRi-Field.zip</span>, then run bash TraKoRi-Field.sh. The tool asks you to accept the agreement before you connect.</p>
            {unix ? (
              <a href={unix} className="btn btn-secondary mt-4">Download TraKoRi-Field.zip</a>
            ) : (
              <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
            )}
          </div>
        </div>
        {officeSiteOpen(site.homepage) ? (
          <p className="mt-8 text-sm text-muted">
            An office that wants TraKoRi on the computer that stays on should use the <Link href="/#office" className="underline underline-offset-4">office download</Link>.
          </p>
        ) : null}
      </main>
    </>
  );
}
