import { IBM_Plex_Sans, Sora } from "next/font/google";
import { Logo } from "@/components/logo";
import type { SiteDownloads } from "@/lib/site-home";

const sora = Sora({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-home-display" });
const plex = IBM_Plex_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-home-body" });

const LINKEDIN = "https://www.linkedin.com/in/gerard-kasemba-9374a367/";

export function FieldHome({ downloads }: { downloads: SiteDownloads }) {
  const windows = downloads.fieldWindows;
  const mac = downloads.fieldMac;
  const unix = downloads.fieldUnix;
  return (
    <div className={`home-page ${sora.variable} ${plex.variable}`}>
      <header className="mx-auto flex max-w-6xl items-center justify-between px-5 pt-7 pb-2">
        <Logo />
        <a
          href={LINKEDIN}
          target="_blank"
          rel="noreferrer"
          className="text-sm font-medium text-olive underline decoration-olive/40 underline-offset-4 hover:text-olive-dark hover:decoration-olive-dark"
        >
          Connect on LinkedIn
        </a>
      </header>

      <main className="mx-auto max-w-6xl px-5">
        <section className="border-b border-line pt-10 pb-14">
          <p className="mb-5 text-xs font-semibold uppercase tracking-[0.14em] text-olive">A free tool · made by a copier tech</p>
          <h1 className="mb-6 text-4xl font-bold leading-[1.08] tracking-tight text-ink sm:text-5xl">
            Hi, I&apos;m Gerard.
            <br />
            I fix copiers for a living.
          </h1>
          <p className="mb-8 max-w-2xl text-lg leading-relaxed text-ink/80">
            After years in the field, I got tired of rebuilding a copier&apos;s address book and scan-to-email
            by hand every time a machine got swapped. So I built <span className="font-semibold text-ink">TraKoRi</span>,
            a free tool that pulls those settings off one copier and moves them to the next.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <a href="#download" className="inline-flex items-center gap-2 rounded-xl bg-olive px-5 py-3 text-sm font-semibold text-white hover:bg-olive-dark">
              <DownloadIcon />
              Download the Field Tool
            </a>
            <a
              href={LINKEDIN}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-2 rounded-xl border border-line bg-card px-5 py-3 text-sm font-semibold text-ink hover:bg-soft"
            >
              Connect on LinkedIn
            </a>
          </div>
          <p className="mt-5 text-sm text-ink/55">Windows, Mac, or Linux · free · needs internet and a Field Tool key for a pull or push.</p>
        </section>

        <section className="border-b border-line py-14">
          <div className="grid items-center gap-10 md:grid-cols-2 md:gap-12">
            <div>
              <h2 className="mb-5 text-2xl font-bold tracking-tight text-ink">What TraKoRi is</h2>
              <p className="mb-4 text-base leading-relaxed text-ink/80">
                The Field Tool runs on your own laptop. Find a copier, pull its address book and mail settings,
                then save them as a file or push them straight onto the next machine. The laptop talks to the copier.
                TraKoRi reads and writes the brand settings. A pull or push needs internet and a free Field Tool key.
              </p>
              <p className="text-base leading-relaxed text-ink/80">
                It works across the brands most of us touch every day, Kyocera, Canon, Ricoh, HP, Xerox, Lexmark,
                Toshiba and their families.
                <span className="font-semibold text-ink"> The Field Tool is free and always will be.</span>
              </p>
            </div>
            <div>
              <div className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
                <img src="/field-dashboard.png" alt="The TraKoRi Field Tool running on a laptop" className="block w-full" />
              </div>
              <p className="mt-3 text-sm text-ink/55">The Field Tool, running local on a laptop.</p>
            </div>
          </div>
        </section>

        <section className="border-b border-line py-14">
          <h2 className="mb-6 text-2xl font-bold tracking-tight text-ink">Who I am</h2>
          <div className="flex flex-col gap-7 sm:flex-row sm:items-start">
            <div className="shrink-0">
              <img src="/gerard.jpg" alt="Gerard Kasemba" className="size-28 rounded-full object-cover shadow-sm ring-2 ring-line" />
              <p className="mt-3 font-display text-sm font-semibold leading-tight">Gerard Kasemba</p>
              <p className="text-xs text-ink/55">Copier field tech</p>
            </div>
            <div className="max-w-2xl">
              <p className="mb-4 text-base leading-relaxed text-ink/80">
                I&apos;m a working copier field tech with 5+ years on the road, the same calls you run: installs,
                IP changes, scan-to-email that won&apos;t send, address books that need to move. TraKoRi is the tool
                I wished I had on those jobs, so I built it and I&apos;m sharing it.
              </p>
              <p className="mb-6 text-base leading-relaxed text-ink/80">
                This is an early build and I&apos;m putting it in front of other techs for honest feedback. If you try it,
                I&apos;d genuinely like to hear what worked, what broke, and what brand quirk tripped it up.
              </p>
              <a
                href={LINKEDIN}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-2 text-sm font-semibold text-olive underline decoration-olive/40 underline-offset-4 hover:text-olive-dark hover:decoration-olive-dark"
              >
                <LinkedInIcon />
                Find me on LinkedIn
              </a>
            </div>
          </div>
        </section>

        <section id="download" className="scroll-mt-20 py-14">
          <h2 className="mb-2 text-2xl font-bold tracking-tight text-ink">Download the Field Tool</h2>
          <p className="mb-7 max-w-2xl text-base leading-relaxed text-ink/70">
            This is the technician download, it runs on your laptop.
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="rounded-2xl border border-line bg-card p-6">
              <h3 className="mb-2 text-base font-semibold text-ink">Windows</h3>
              <p className="mb-5 text-sm leading-relaxed text-ink/70">
                Download <span className="font-semibold text-ink">TraKoRi-Field-Setup.exe</span>. You&apos;ll see the
                standard &quot;unknown publisher&quot; prompt for now, it&apos;s an early build; choose Run to continue.
              </p>
              {windows ? (
                <a href={windows} className="inline-flex items-center gap-2 rounded-xl bg-olive px-4 py-2.5 text-sm font-semibold text-white hover:bg-olive-dark">
                  <DownloadIcon size={16} />
                  TraKoRi-Field-Setup.exe
                </a>
              ) : (
                <p className="text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <h3 className="mb-2 text-base font-semibold text-ink">Mac</h3>
              <p className="mb-5 text-sm leading-relaxed text-ink/70">
                Download <span className="font-semibold text-ink">TraKoRi-Field.pkg</span>. Open it to install TraKoRi Field on an Intel or Apple Silicon Mac.
              </p>
              {mac ? (
                <a href={mac} className="inline-flex items-center gap-2 rounded-xl border border-line bg-card px-4 py-2.5 text-sm font-semibold text-ink hover:bg-soft">
                  <DownloadIcon size={16} />
                  TraKoRi-Field.pkg
                </a>
              ) : (
                <p className="text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <h3 className="mb-2 text-base font-semibold text-ink">Linux</h3>
              <p className="mb-5 text-sm leading-relaxed text-ink/70">
                Download <span className="font-semibold text-ink">TraKoRi-Field.zip</span>, then run <code className="rounded bg-soft px-1.5 py-0.5 text-xs">bash TraKoRi-Field.sh</code>.
              </p>
              {unix ? (
                <a href={unix} className="inline-flex items-center gap-2 rounded-xl border border-line bg-card px-4 py-2.5 text-sm font-semibold text-ink hover:bg-soft">
                  <DownloadIcon size={16} />
                  TraKoRi-Field.zip
                </a>
              ) : (
                <p className="text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
          </div>
        </section>
      </main>

      <footer className="mt-6 bg-ink text-paper/70">
        <div className="mx-auto flex max-w-6xl flex-col gap-5 px-5 py-10 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <Logo light />
            <p className="mt-2 text-xs text-paper/50">A free tool from a copier tech.</p>
          </div>
          <div className="flex items-center gap-6 text-sm">
            <a href="#download" className="hover:text-paper">Download</a>
            <a href={LINKEDIN} target="_blank" rel="noreferrer" className="hover:text-paper">LinkedIn</a>
          </div>
        </div>
      </footer>
    </div>
  );
}

function DownloadIcon({ size = 17 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3v12" />
      <path d="m8 11 4 4 4-4" />
      <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
    </svg>
  );
}

function LinkedInIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14zM8.34 9.67H5.67V18h2.67V9.67zM7 5.5A1.5 1.5 0 1 0 7 8.5a1.5 1.5 0 0 0 0-3zM18.33 18v-4.57c0-2.45-1.31-3.59-3.05-3.59a2.63 2.63 0 0 0-2.38 1.31V9.67H10.5V18h2.67v-4.4c0-1.16.22-2.28 1.66-2.28 1.42 0 1.44 1.33 1.44 2.36V18h2.06z" />
    </svg>
  );
}
