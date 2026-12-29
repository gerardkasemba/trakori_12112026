import Link from "next/link";
import { IBM_Plex_Sans, Sora } from "next/font/google";
import { HomeHeader } from "@/components/home-header";
import { Logo } from "@/components/logo";
import type { SiteDownloads } from "@/lib/site-home";

const sora = Sora({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-home-display" });
const plex = IBM_Plex_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-home-body" });

const brands = ["Kyocera", "Canon", "Ricoh", "HP", "Xerox", "Lexmark"];

const jobs = [
  ["Address book", "Pull the people off a copier, edit them on the laptop, then send the list to another machine of the same brand."],
  ["Scan to email", "Read the mail server the copier already uses, or write Use TraKoRi SMTP so scans leave through Resend."],
  ["Save a file", "Keep a named .trakori profile on this laptop. Passwords stay out of the file."],
  ["No account", "Open the Field Tool, accept the agreement, and work. A dealer account is optional."],
] as const;

const steps = [
  ["Download the Field Tool", "Windows uses TraKoRi-Field-Setup.exe. Mac and Linux use TraKoRi-Field.zip. This is a different program from the office installer."],
  ["Find one copier", "Open the tool on the laptop, accept the agreement, and connect to the machine in front of you."],
  ["Pull, save, or push", "Bring the address book and scan-to-email onto the laptop, then save a file or send them to the next copier."],
] as const;

export function FieldHome({ downloads }: { downloads: SiteDownloads }) {
  const windows = downloads.fieldWindows;
  const unix = downloads.fieldUnix;
  return (
    <div className={`home-page ${sora.variable} ${plex.variable}`}>
      <HomeHeader variant="field" />
      <main id="top">
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 pt-16 pb-14 lg:grid-cols-2">
          <div>
            <p className="mb-4 text-[12px] font-semibold uppercase tracking-[0.14em] text-olive">Free standalone tool · for technicians</p>
            <h1 className="text-4xl font-bold leading-[1.08] text-ink sm:text-5xl">
              Move a copier&apos;s address book
              <br className="hidden sm:block" /> and scan-to-email.
            </h1>
            <p className="mt-5 max-w-xl text-lg leading-relaxed text-[var(--home-muted)]">
              The TraKoRi Field Tool runs on the technician&apos;s own laptop. Find one copier, pull the list and the mail settings, then save a file or push them to the next machine. No office PC and no account are required.
            </p>
            <div className="mt-7 flex flex-wrap gap-3">
              <a href="#download" className="inline-flex items-center rounded-lg bg-olive px-5 py-3 text-sm font-semibold text-white hover:bg-olive-dark">
                Download the Field Tool
              </a>
              <a href="#how" className="inline-flex items-center rounded-lg border border-line bg-card px-5 py-3 text-sm font-semibold text-ink hover:border-olive">
                See how it works
              </a>
            </div>
            <p className="mt-4 text-sm text-[var(--home-muted)]">Windows, Mac, or Linux laptop · passwords you type stay on that computer.</p>
          </div>
          <div className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
            <img src="/field-download-hero.jpg" alt="TraKoRi Field Tool on a technician laptop" className="w-full" />
          </div>
        </section>

        <section id="brands" className="scroll-mt-20 border-y border-line bg-card/60">
          <div className="mx-auto max-w-6xl px-5 py-8">
            <p className="text-center text-sm font-semibold text-ink">Fully supported machines</p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              {brands.map((brand) => (
                <span key={brand} className="inline-flex items-center gap-2 rounded-full border border-line bg-paper py-1 pr-3 pl-1">
                  <span className="grid size-6 place-items-center rounded-full bg-[var(--home-accent-soft)] font-display text-[11px] font-bold text-olive">
                    {brand.slice(0, 1)}
                  </span>
                  <span className="text-sm font-medium text-ink">{brand}</span>
                </span>
              ))}
            </div>
            <p className="mx-auto mt-4 max-w-2xl text-center text-xs text-[var(--home-muted)]">
              The Field Tool pulls and pushes the address book and scan-to-email on these brands. A network folder is written to Kyocera, Canon, Ricoh, HP, Xerox, and Lexmark.
            </p>
          </div>
        </section>

        <section id="what" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-16">
          <div className="mb-10 max-w-2xl">
            <h2 className="text-3xl font-bold text-ink">What a technician does with it</h2>
            <p className="mt-3 text-lg text-[var(--home-muted)]">
              Build the address book and scan-to-email on the laptop first. Find a copier when you need to pull or send.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {jobs.map(([title, text]) => (
              <div key={title} className="rounded-2xl border border-line bg-card p-6">
                <div className="text-base font-semibold text-ink">{title}</div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="how" className="scroll-mt-20 border-y border-line bg-card">
          <div className="mx-auto max-w-6xl px-5 py-16">
            <div className="mb-10 max-w-2xl">
              <p className="mb-3 text-[12px] font-semibold uppercase tracking-[0.14em] text-olive">How it works</p>
              <h2 className="text-3xl font-bold text-ink">Three steps on the laptop in front of the copier.</h2>
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              {steps.map(([title, text], index) => (
                <div key={title} className="rounded-2xl border border-line bg-paper p-6">
                  <div className="mb-3 grid size-7 place-items-center rounded-full bg-olive text-sm font-bold text-white">{index + 1}</div>
                  <div className="text-base font-semibold text-ink">{title}</div>
                  <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">{text}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section id="download" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-16">
          <div className="mb-10 max-w-2xl">
            <h2 className="text-3xl font-bold text-ink">Download the Field Tool</h2>
            <p className="mt-3 text-lg text-[var(--home-muted)]">
              This is the technician download. An office that wants TraKoRi on the computer that stays on uses the office installer instead.
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Windows</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Field-Setup.exe</span>. Setup shows the TraKoRi logo and asks you to accept the agreement. The office computer uses TraKoRi-Host-Setup.exe.
              </p>
              {windows ? (
                <a href={windows} className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-olive px-4 py-2 text-sm font-semibold text-white hover:bg-olive-dark">
                  <DownloadIcon />
                  Download TraKoRi-Field-Setup.exe
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Mac &amp; Linux</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Field.zip</span>. On a Mac, open TraKoRi-Field.command. On Linux, run <code className="rounded bg-soft px-1.5 py-0.5 text-[12px] text-ink">bash TraKoRi-Field.sh</code>.
              </p>
              {unix ? (
                <a href={unix} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-line bg-paper px-4 py-2 text-sm font-semibold text-ink hover:border-olive">
                  <DownloadIcon />
                  Download TraKoRi-Field.zip
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
          </div>
        </section>

        <section className="border-t border-line bg-ink text-paper">
          <div className="mx-auto grid max-w-6xl items-start gap-10 px-5 py-16 lg:grid-cols-2">
            <div>
              <p className="mb-3 text-[12px] font-semibold uppercase tracking-[0.14em] text-[var(--home-online)]">Doing this for many offices?</p>
              <h2 className="text-3xl font-bold text-[#f6f1e8]">A dealer account keeps every client&apos;s profile.</h2>
              <p className="mt-4 text-base leading-relaxed text-[rgba(246,241,232,.72)]">
                The Field Tool stays free and local. A TraKoRi dealer account saves each office automatically, lets the team push with one click, and remembers the client for next time.
              </p>
            </div>
            <div className="rounded-2xl border border-[rgba(246,241,232,.12)] bg-[rgba(246,241,232,.06)] p-6">
              <Link href="/join" className="flex w-full items-center justify-center rounded-lg bg-olive px-4 py-3 text-sm font-semibold text-white hover:bg-olive-dark">
                Apply to become a dealer
              </Link>
              <Link href="/login" className="mt-3 flex w-full items-center justify-center rounded-lg border border-[rgba(246,241,232,.25)] px-4 py-3 text-sm font-semibold text-[#f6f1e8]">
                I already have a dealer account
              </Link>
              <Link href="/?preview=office" className="mt-3 flex w-full items-center justify-center rounded-lg border border-[rgba(246,241,232,.25)] px-4 py-3 text-sm font-semibold text-[#f6f1e8]">
                Office TraKoRi
              </Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-5 py-10 sm:flex-row sm:items-center">
          <div>
            <Logo />
            <p className="mt-2 text-sm text-[var(--home-muted)]">The free Field Tool for a copier technician&apos;s laptop.</p>
          </div>
          <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-[var(--home-muted)]">
            <a href="#what" className="hover:text-ink">What it does</a>
            <a href="#how" className="hover:text-ink">How it works</a>
            <a href="#download" className="hover:text-ink">Download</a>
            <Link href="/field" className="hover:text-ink">Field Tool page</Link>
            <Link href="/about" className="hover:text-ink">About</Link>
            <Link href="/pricing" className="hover:text-ink">Pricing</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}

function DownloadIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true">
      <path d="M12 3v12" />
      <path d="m8 11 4 4 4-4" />
      <path d="M5 21h14" />
    </svg>
  );
}
