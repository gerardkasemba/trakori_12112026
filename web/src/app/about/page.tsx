import type { Metadata } from "next";
import Link from "next/link";
import { SiteHeader } from "@/components/site-header";
import { pageMetadata } from "@/lib/seo";

export const metadata: Metadata = pageMetadata({
  title: "About",
  description: "TraKoRi was built by Gerard Kasemba, a field technician who saw the same office printing problems every day.",
  path: "/about",
});

const problems = [
  ["“The printer is offline.”", "The copier got a new network address overnight, and every computer lost it."],
  ["A new employee can’t print.", "Someone has to come in and install drivers on that one computer."],
  ["Scan to email stopped working.", "The office changed its email password or provider, and the copier was never updated."],
  ["A new copier arrives.", "The whole address book, scan folders and email settings get typed in again by hand."],
];

export default function About() {
  return (
    <>
      <SiteHeader />
      <main>
        <section className="mx-auto grid max-w-6xl items-center gap-10 px-6 py-16 md:grid-cols-2 md:py-24">
          <div>
            <p className="eyebrow">About TraKoRi</p>
            <h1 className="mt-3 text-4xl font-semibold leading-tight md:text-5xl">
              Built by the technician who gets the call.
            </h1>
            <div className="mt-5 space-y-5 text-lg text-muted">
              <p>
                I’m Gerard Kasemba. For more than five years I’ve worked as a field technician, going from office to
                office to keep copiers and printers running.
              </p>
              <p>
                Over those years I noticed something. Most of the calls I went out on weren’t about a broken machine.
                The copier was fine. The problem was everything around it: the drivers, the network, the address book,
                the email settings. And the offices dealing with it were usually small businesses with no IT department,
                losing time every week to the same struggles.
              </p>
            </div>
          </div>
          <div className="card flex items-center gap-5 p-6">
            <span
              className="flex size-16 shrink-0 items-center justify-center rounded-full bg-olive text-xl font-semibold text-card"
              aria-hidden="true"
            >
              GK
            </span>
            <div>
              <p className="text-xl font-semibold">Gerard Kasemba</p>
              <p className="mt-1 text-muted">Founder · Field technician</p>
            </div>
          </div>
        </section>

        <section className="border-t border-line bg-card">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <h2 className="text-3xl font-semibold">What I kept seeing</h2>
            <ul className="mt-8 grid gap-6 md:grid-cols-2">
              {problems.map(([title, text]) => (
                <li key={title} className="card flex gap-4 p-6">
                  <span className="mt-2 size-2.5 shrink-0 rounded-full bg-olive" aria-hidden="true" />
                  <span>
                    <strong className="font-semibold">{title}</strong> <span className="text-muted">{text}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="border-t border-line">
          <div className="mx-auto grid max-w-6xl items-start gap-10 px-6 py-16 md:grid-cols-2">
            <div>
              <h2 className="text-3xl font-semibold">Why I built TraKoRi</h2>
              <div className="mt-6 space-y-5 text-lg leading-relaxed">
                <p>
                  I wanted every office to have what bigger companies get from their IT department: one place that
                  takes care of the copiers, so people can just print and scan.
                </p>
                <p>
                  TraKoRi runs on one office computer. Copier drivers are installed there once, and everyone on the
                  network prints. The address book and scan-to-email are kept in TraKoRi, so when a copier is replaced,
                  one push sends everything to the new one. It works across copier brands, and your documents stay in
                  your office.
                </p>
                <p>
                  It’s the tool I wished I could leave behind at every office I visited. Now I can.
                </p>
              </div>
            </div>
            <div className="card flex flex-col justify-center gap-4 p-6">
              <p className="text-xl font-semibold">Try TraKoRi free for 30 days.</p>
              <p className="text-muted">
                Install it on the computer that stays on. Everyone on the network can print.
              </p>
              <Link href="/#office" className="btn btn-primary">
                Download TraKoRi
              </Link>
              <Link href="/join" className="btn btn-secondary">
                For copier dealers
              </Link>
            </div>
          </div>
        </section>
      </main>
      <footer className="border-t border-line">
        <div className="mx-auto max-w-6xl px-6 py-8 text-sm text-muted">TraKoRi · Set up your copiers once. Everyone prints.</div>
      </footer>
    </>
  );
}
