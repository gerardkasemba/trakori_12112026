import Link from "next/link";
import { SiteHeader } from "@/components/site-header";
import { downloadUnixUrl, downloadWindowsUrl } from "@/lib/env";

export default function Home() {
  const windows = downloadWindowsUrl();
  const unix = downloadUnixUrl();
  return (
    <>
      <SiteHeader />
      <main>
        <section className="mx-auto grid max-w-6xl gap-10 px-6 py-16 md:grid-cols-[1.2fr_1fr] md:py-24">
          <div>
            <p className="eyebrow">Office print host</p>
            <h1 className="mt-3 text-4xl font-semibold leading-tight md:text-5xl">
              One host PC. The rest of the office just prints.
            </h1>
            <p className="mt-5 max-w-xl text-lg text-muted">
              TraKoRi runs on one office computer. It finds the copiers, shares them, keeps them working when their
              address changes, and files scans for each person. Your copier dealer can watch every copier before it
              stops.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <a href="#office" className="btn btn-primary">
                Download TraKoRi
              </a>
              <Link href="/join" className="btn btn-secondary">
                Become a dealer
              </Link>
            </div>
          </div>
          <div className="card p-6">
            <p className="eyebrow">What the dealer sees</p>
            <ul className="mt-4 space-y-3 text-sm">
              {[
                ["Every client's copiers", "status, page counts and toner, from one dashboard"],
                ["Alerts before the call", "jams, empty trays, service codes and toner running out"],
                ["Days left, not guesses", "toner and parts forecasts from each copier's own meters"],
                ["The next lease", "copiers near the end of their life or their lease"],
              ].map(([title, text]) => (
                <li key={title} className="flex gap-3">
                  <span className="mt-1.5 size-2 shrink-0 rounded-full bg-olive" aria-hidden="true" />
                  <span>
                    <strong className="font-semibold">{title}:</strong> <span className="text-muted">{text}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section id="office" className="border-t border-line bg-card">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <h2 className="text-3xl font-semibold">For the office</h2>
            <p className="mt-3 max-w-2xl text-muted">
              Install TraKoRi once, on the computer that stays on. Employees do not install it.
            </p>
            <div className="mt-8 grid gap-6 md:grid-cols-2">
              <div className="card p-6">
                <h3 className="text-xl font-semibold">Windows</h3>
                <p className="mt-2 text-sm text-muted">
                  Runs as a Windows service. Open <code className="rounded bg-soft px-1">http://localhost:8080</code>{" "}
                  on that PC afterwards. SmartScreen may warn because this installer is not signed with a public
                  publisher certificate. Run it only if you downloaded it from this page.
                </p>
                {windows ? (
                  <a href={windows} className="btn btn-primary mt-5">
                    Download TraKoRi-Host-Setup.exe
                  </a>
                ) : (
                  <p className="mt-5 text-sm text-warn">The download link is not set up yet.</p>
                )}
              </div>
              <div className="card p-6">
                <h3 className="text-xl font-semibold">Mac and Linux</h3>
                <p className="mt-2 text-sm text-muted">
                  Unzip on the computer that stays on. Mac: double-click TraKoRi-Host.command. Linux: run
                  ./TraKoRi-Host.sh. Printers are shared through CUPS.
                </p>
                {unix ? (
                  <a href={unix} className="btn btn-secondary mt-5">
                    Download TraKoRi-Host.zip
                  </a>
                ) : (
                  <p className="mt-5 text-sm text-warn">The download link is not set up yet.</p>
                )}
              </div>
            </div>
            <ol className="mt-10 grid gap-6 md:grid-cols-3">
              {[
                ["Install on the host PC", "Only the computer that stays on gets this file."],
                ["Find and share the copiers", "Open localhost:8080 on that PC, scan, upload each driver and create the shared printers."],
                ["Add employees' PCs", "Each Windows PC runs TraKoRi-Connect once. Phones and Macs use the normal print menu."],
              ].map(([title, text], index) => (
                <li key={title} className="flex gap-4">
                  <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-olive font-display font-semibold text-white">
                    {index + 1}
                  </span>
                  <span>
                    <strong className="block font-semibold">{title}</strong>
                    <span className="text-sm text-muted">{text}</span>
                  </span>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="dealers" className="border-t border-line">
          <div className="mx-auto grid max-w-6xl gap-10 px-6 py-16 md:grid-cols-2">
            <div>
              <h2 className="text-3xl font-semibold">For copier dealers</h2>
              <p className="mt-3 text-muted">
                Install TraKoRi at your clients, then watch all of their copiers from one dashboard. Each client gets
                an access code; they enter it once in their TraKoRi settings, and their copiers appear in your account.
              </p>
              <p className="mt-3 text-muted">
                TraKoRi sends page counts and device status only. It never sends document names or scans.
              </p>
            </div>
            <div className="card flex flex-col justify-center gap-4 p-6">
              <Link href="/join" className="btn btn-primary">
                Apply to become a dealer
              </Link>
              <Link href="/login" className="btn btn-secondary">
                I already have a dealer account
              </Link>
            </div>
          </div>
        </section>
      </main>
      <footer className="border-t border-line">
        <div className="mx-auto max-w-6xl px-6 py-8 text-sm text-muted">TraKoRi · One host PC. The rest of the office just prints.</div>
      </footer>
    </>
  );
}
