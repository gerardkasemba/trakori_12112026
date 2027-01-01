import Link from "next/link";
import { IBM_Plex_Sans, Sora } from "next/font/google";
import { HomeHeader } from "@/components/home-header";
import { JsonLd } from "@/components/json-ld";
import { Logo } from "@/components/logo";
import type { SiteDownloads } from "@/lib/site-home";

const sora = Sora({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-home-display" });
const plex = IBM_Plex_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-home-body" });

const hero = [
  { name: "Kyocera TASKalfa", loc: "Front Desk", state: "ok" },
  { name: "Canon imageRUNNER", loc: "Billing", state: "ok" },
  { name: "Ricoh MP 5055", loc: "Back Office", state: "sleep" },
  { name: "Xerox VersaLink", loc: "Reception", state: "ok" },
] as const;

const brands = ["Kyocera", "Canon", "Ricoh", "HP", "Xerox", "Lexmark", "Toshiba", "Konica Minolta"];

const pillars = [
  ["print", "Print for everyone", "Install each copier's driver once on the host. Every Windows PC, Mac, and phone on the network prints, no setup desk by desk."],
  ["mail", "Scan to email that lands", "TraKoRi delivers scans reliably, even as Gmail and Microsoft 365 tighten SMTP. No more “the scanner stopped emailing” tickets."],
  ["book", "One address book", "Keep contacts in one place; TraKoRi writes them to every copier in each brand's own format, email destinations and network folders alike."],
  ["wrench", "Keeps working", "A copier changes IP and TraKoRi re-points it. Replace a copier and one push moves the address book and scan settings to the new one."],
  ["layers", "Any brand, one way", "Kyocera to Xerox, Ricoh to HP, managed the same way, so a mixed-brand office is one system, not seven."],
  ["pc", "Runs on one PC", "On your own network, no cloud required for the core. The computer that stays on holds the drivers, groups, and scanning."],
] as const;

const steps = [
  ["Install on one PC", "Only the computer that stays on gets the file. The copier drivers live there."],
  ["Share the copiers", "Open localhost:8080 on that PC, find the copiers, and share them with the office."],
  ["Let people print", "PCs run TraKoRi-Connect once; phones and Macs use the normal print menu."],
] as const;

export function OfficeHome({ downloads }: { downloads: SiteDownloads }) {
  const windows = downloads.officeWindows;
  const mac = downloads.officeMac;
  const unix = downloads.officeUnix;
  const fieldWindows = downloads.fieldWindows;
  const fieldMac = downloads.fieldMac;
  const fieldUnix = downloads.fieldUnix;
  return (
    <div className={`home-page ${sora.variable} ${plex.variable}`}>
      <JsonLd />
      <HomeHeader />
      <main id="top">
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 pt-16 pb-14 lg:grid-cols-2">
          <div>
            <p className="mb-4 text-[12px] font-semibold uppercase tracking-[0.14em] text-olive">One computer · every copier</p>
            <h1 className="text-4xl font-bold leading-[1.08] text-ink sm:text-5xl">
              Make every copier
              <br className="hidden sm:block" /> in the office just work.
            </h1>
            <p className="mt-5 max-w-xl text-lg leading-relaxed text-[var(--home-muted)]">
              TraKoRi runs on one office computer and makes your copiers, <span className="font-medium text-ink">any brand</span>, print, scan to email, and share one address book. Set it up once; it keeps working when an IP changes or a copier is replaced.
            </p>
            <div className="mt-7 flex flex-wrap gap-3">
              <a href="#office" className="inline-flex items-center rounded-lg bg-olive px-5 py-3 text-sm font-semibold text-white hover:bg-olive-dark">
                Try free for 30 days
              </a>
              <a href="#what" className="inline-flex items-center rounded-lg border border-line bg-card px-5 py-3 text-sm font-semibold text-ink hover:border-olive">
                See how it works
              </a>
            </div>
            <p className="mt-4 text-sm text-[var(--home-muted)]">Runs on one Windows, Mac, or Linux PC · no cloud required for the core.</p>
          </div>

          <div className="rounded-2xl border border-line bg-card p-5 shadow-sm">
            <div className="mb-3 flex items-center gap-2 text-xs text-[var(--home-muted)]">
              <span className="size-2 rounded-full bg-[var(--home-online)]" />
              localhost, this computer
            </div>
            <div className="mb-4 flex items-center justify-between">
              <div className="font-display text-lg font-semibold text-ink">Office host</div>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--home-good-bg)] px-2.5 py-1 text-[11px] font-semibold text-good">
                <span className="size-1.5 rounded-full bg-good" />
                All working
              </span>
            </div>
            <div className="mb-4 grid grid-cols-3 gap-2 text-center">
              <div className="rounded-lg bg-soft p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-[var(--home-muted)]">Copiers</div>
                <div className="font-display text-lg font-bold text-ink">6</div>
              </div>
              <div className="rounded-lg bg-soft p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-[var(--home-muted)]">Host PC</div>
                <div className="mt-1 text-sm font-semibold text-ink">Running</div>
              </div>
              <div className="rounded-lg bg-soft p-2.5">
                <div className="text-[10px] uppercase tracking-wide text-[var(--home-muted)]">Agent</div>
                <div className="mt-1 text-sm font-semibold text-ink">Ready</div>
              </div>
            </div>
            <div className="divide-y divide-line overflow-hidden rounded-xl border border-line">
              {hero.map((copier) => (
                <div key={copier.name} className="flex items-center gap-3 px-4 py-2.5">
                  <div className="grid size-7 shrink-0 place-items-center rounded-lg border border-line bg-soft text-[var(--home-muted)]">
                    <PrinterIcon />
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium text-ink">{copier.name}</div>
                    <div className="text-[11px] text-[var(--home-muted)]">{copier.loc}</div>
                  </div>
                  {copier.state === "ok" ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--home-good-bg)] px-2 py-0.5 text-[11px] font-semibold text-good">
                      <span className="size-1.5 rounded-full bg-good" />
                      Online
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-soft px-2 py-0.5 text-[11px] font-semibold text-[var(--home-muted)]">
                      <span className="size-1.5 rounded-full bg-[var(--home-muted)]" />
                      Sleeping
                    </span>
                  )}
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="border-y border-line bg-card/60">
          <div className="mx-auto max-w-6xl px-5 py-8">
            <p className="text-center text-sm font-semibold text-ink">Works with every major copier brand</p>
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
              …and the names they&apos;re sold under, Savin, Lanier, Gestetner, Nashuatec, Rex-Rotary, Infotec, Copystar, UTAX, Triumph-Adler, Develop, Fujifilm/Fuji Xerox. One integration, many nameplates.
            </p>
          </div>
        </section>

        <section id="what" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-16">
          <div className="mb-10 max-w-2xl">
            <h2 className="text-3xl font-bold text-ink">One place that makes copiers work</h2>
            <p className="mt-3 text-lg text-[var(--home-muted)]">
              Printing is just the start. TraKoRi handles the parts that normally need a technician on site, across whatever brands you already own.
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {pillars.map(([icon, title, text]) => (
              <div key={title} className="rounded-2xl border border-line bg-card p-6">
                <div className="mb-4 grid size-10 place-items-center rounded-xl bg-[var(--home-accent-soft)] text-olive">
                  <PillarIcon name={icon} />
                </div>
                <div className="text-base font-semibold text-ink">{title}</div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="scanning" className="scroll-mt-20 border-y border-line bg-card">
          <div className="mx-auto max-w-6xl px-5 py-16">
            <div className="mb-8 max-w-2xl">
              <p className="mb-3 text-[12px] font-semibold uppercase tracking-[0.14em] text-olive">Scanning</p>
              <h2 className="text-3xl font-bold text-ink">Scans can stay on the copier, or come through TraKoRi.</h2>
              <p className="mt-3 text-lg text-[var(--home-muted)]">
                The office picks one way. Nothing changes on a copier until someone chooses folder or relay, then connects that copier.
              </p>
            </div>
            <div className="grid gap-4 md:grid-cols-3">
              <div className="rounded-2xl border border-line bg-paper p-6">
                <div className="text-base font-semibold text-ink">Use your own scanning</div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">
                  Copiers keep the scan-to-email they already have. TraKoRi leaves their mail server alone. This is the starting point.
                </p>
              </div>
              <div className="rounded-2xl border border-line bg-paper p-6">
                <div className="text-base font-semibold text-ink">TraKoRi folder only</div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">
                  Each scan comes to the office PC and is filed in that person&apos;s folder. No email is sent.
                </p>
              </div>
              <div className="rounded-2xl border border-line bg-paper p-6 ring-1 ring-olive/30">
                <div className="flex items-center gap-2">
                  <div className="text-base font-semibold text-ink">TraKoRi relay</div>
                  <span className="inline-flex items-center rounded-full bg-[var(--home-accent-soft)] px-2 py-0.5 text-[10px] font-bold tracking-wide text-olive">
                    RELIABLE
                  </span>
                </div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">
                  The scan is filed on the office PC, then delivered through the office&apos;s own email, signed, so it lands in the inbox. The copier never holds a mailbox password.
                </p>
              </div>
            </div>
            <div className="mt-6 grid gap-6 rounded-2xl border border-line bg-paper p-6 lg:grid-cols-2">
              <div>
                <div className="mb-3 text-base font-semibold text-ink">Who can receive a scan</div>
                <ul className="space-y-2 text-sm text-[var(--home-muted)]">
                  {[
                    "Anyone already in the address book.",
                    "Only addresses at the office domain, right for dental, medical, and legal offices.",
                    "The office domain, plus a short list of outside addresses.",
                  ].map((text) => (
                    <li key={text} className="flex gap-2">
                      <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-olive" />
                      {text}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="lg:border-l lg:border-line lg:pl-6">
                <div className="mb-3 text-base font-semibold text-ink">Big scans don&apos;t bounce</div>
                <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                  A scan too large to email is still saved on the office PC, and the message tells the person where to open it, instead of a silent failure at the copier.
                </p>
              </div>
            </div>
          </div>
        </section>

        <section id="office" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-16">
          <div className="mb-10 max-w-2xl">
            <h2 className="text-3xl font-bold text-ink">For the office</h2>
            <p className="mt-3 text-lg text-[var(--home-muted)]">
              Install TraKoRi on the computer that stays on. That PC holds the drivers, the groups, the address book, and scanning. People on the network print to the shared copiers.
            </p>
          </div>
          <div className="mb-10 grid gap-4 md:grid-cols-3">
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Windows</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Host-Setup.exe</span>. It runs as a Windows service. Open <code className="rounded bg-soft px-1.5 py-0.5 text-[12px] text-ink">localhost:8080</code> on that PC afterward. SmartScreen may warn because this installer is not signed with a public publisher certificate. Install it only if you downloaded it from this page.
              </p>
              {windows ? (
                <a href={windows} className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-olive px-4 py-2 text-sm font-semibold text-white hover:bg-olive-dark">
                  <DownloadIcon />
                  Download TraKoRi-Host-Setup.exe
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The download link is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Mac</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Host.pkg</span>. Open that installer on the Mac that stays on. It runs on Intel and Apple Silicon and includes everything TraKoRi needs. Printers are shared through CUPS.
              </p>
              {mac ? (
                <a href={mac} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-line bg-paper px-4 py-2 text-sm font-semibold text-ink hover:border-olive">
                  <DownloadIcon />
                  Download TraKoRi-Host.pkg
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The download link is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Linux</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Host.zip</span>, then run <code className="rounded bg-soft px-1.5 py-0.5 text-[12px] text-ink">sudo bash TraKoRi-Host.sh</code>. Printers are shared through CUPS.
              </p>
              {unix ? (
                <a href={unix} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-line bg-paper px-4 py-2 text-sm font-semibold text-ink hover:border-olive">
                  <DownloadIcon />
                  Download TraKoRi-Host.zip
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The download link is not set up yet.</p>
              )}
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            {steps.map(([title, text], index) => (
              <div key={title} className="rounded-2xl border border-line bg-card p-6">
                <div className="mb-3 grid size-7 place-items-center rounded-full bg-olive text-sm font-bold text-white">{index + 1}</div>
                <div className="text-base font-semibold text-ink">{title}</div>
                <p className="mt-2 text-sm leading-relaxed text-[var(--home-muted)]">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="field" className="mx-auto max-w-6xl scroll-mt-20 px-5 py-16">
          <div className="mb-10 max-w-2xl">
            <h2 className="text-3xl font-bold text-ink">For technicians</h2>
            <p className="mt-3 text-lg text-[var(--home-muted)]">
              The Field Tool is a free download for a copier technician&apos;s own laptop. It is a different program from the office installer. Pull an address book and scan-to-email settings, then save a file or push them to another copier. No account is needed.
            </p>
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Windows</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Field-Setup.exe</span>. The office computer uses TraKoRi-Host-Setup.exe.
              </p>
              {fieldWindows ? (
                <a href={fieldWindows} className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-olive px-4 py-2 text-sm font-semibold text-white hover:bg-olive-dark">
                  <DownloadIcon />
                  Download TraKoRi-Field-Setup.exe
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Mac</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Field.pkg</span>. Open it to install TraKoRi Field on an Intel or Apple Silicon Mac.
              </p>
              {fieldMac ? (
                <a href={fieldMac} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-line bg-paper px-4 py-2 text-sm font-semibold text-ink hover:border-olive">
                  <DownloadIcon />
                  Download TraKoRi-Field.pkg
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
            <div className="rounded-2xl border border-line bg-card p-6">
              <div className="mb-1 text-base font-semibold text-ink">Linux</div>
              <p className="text-sm leading-relaxed text-[var(--home-muted)]">
                Download <span className="font-medium text-ink">TraKoRi-Field.zip</span>, then run <code className="rounded bg-soft px-1.5 py-0.5 text-[12px] text-ink">bash TraKoRi-Field.sh</code>.
              </p>
              {fieldUnix ? (
                <a href={fieldUnix} className="mt-4 inline-flex items-center gap-1.5 rounded-lg border border-line bg-paper px-4 py-2 text-sm font-semibold text-ink hover:border-olive">
                  <DownloadIcon />
                  Download TraKoRi-Field.zip
                </a>
              ) : (
                <p className="mt-4 text-sm text-warn">The Field Tool download is not set up yet.</p>
              )}
            </div>
          </div>
        </section>

        <section id="dealers" className="scroll-mt-20 bg-ink text-paper">
          <div className="mx-auto grid max-w-6xl items-start gap-12 px-5 py-16 lg:grid-cols-2">
            <div>
              <p className="mb-3 text-[12px] font-semibold uppercase tracking-[0.14em] text-[var(--home-online)]">For copier dealers &amp; MSPs</p>
              <h2 className="text-3xl font-bold text-[#f6f1e8]">Run managed copier service across every client, from one dashboard.</h2>
              <p className="mt-4 text-base leading-relaxed text-[rgba(246,241,232,.72)]">
                Install TraKoRi at your clients and watch all of their copiers from one place. Each client gets an access code; their fleet appears in your account. TraKoRi configures and fixes, it is not another meter or toner tool, so it sits beside the monitoring you already run.
              </p>
              <ul className="mt-6 space-y-3 text-sm text-[rgba(246,241,232,.82)]">
                <li className="flex gap-3">
                  <span className="mt-1 shrink-0 text-[var(--home-online)]">▸</span>
                  <span><span className="font-semibold text-[#f6f1e8]">Every client&apos;s fleet in one place</span>, status across all offices and brands.</span>
                </li>
                <li className="flex gap-3">
                  <span className="mt-1 shrink-0 text-[var(--home-online)]">▸</span>
                  <span><span className="font-semibold text-[#f6f1e8]">Fixed before the call</span>, alerts when a scan path breaks, a copier goes offline, or an IP changes, so you repair it before the customer notices, often without a truck roll.</span>
                </li>
                <li className="flex gap-3">
                  <span className="mt-1 shrink-0 text-[var(--home-online)]">▸</span>
                  <span><span className="font-semibold text-[#f6f1e8]">Managed scan-to-email</span>, offer reliable scanning as a service, under your name, on every copier.</span>
                </li>
                <li className="flex gap-3">
                  <span className="mt-1 shrink-0 text-[var(--home-online)]">▸</span>
                  <span><span className="font-semibold text-[#f6f1e8]">Per-device billing</span>, recurring revenue that matches the devices you actually manage.</span>
                </li>
              </ul>
              <p className="mt-6 text-xs text-[rgba(246,241,232,.55)]">TraKoRi reports device status and what it fixed, never scan contents or document names.</p>
            </div>
            <div className="rounded-2xl border border-[rgba(246,241,232,.12)] bg-[rgba(246,241,232,.06)] p-6">
              <div className="mb-1 font-display text-lg font-semibold text-[#f6f1e8]">Become a TraKoRi dealer</div>
              <p className="mb-5 text-sm text-[rgba(246,241,232,.7)]">Turn reliable printing and scanning into a managed line of recurring revenue.</p>
              <Link href="/join" className="flex w-full items-center justify-center rounded-lg bg-olive px-4 py-3 text-sm font-semibold text-white hover:bg-olive-dark">
                Apply to become a dealer
              </Link>
              <Link href="/login" className="mt-3 flex w-full items-center justify-center rounded-lg border border-[rgba(246,241,232,.25)] px-4 py-3 text-sm font-semibold text-[#f6f1e8]">
                I already have a dealer account
              </Link>
              <div className="mt-6 grid grid-cols-3 gap-3 border-t border-[rgba(246,241,232,.12)] pt-5 text-center">
                <div>
                  <div className="font-display text-xl font-bold text-[#f6f1e8]">16+</div>
                  <div className="text-[11px] text-[rgba(246,241,232,.6)]">nameplates covered</div>
                </div>
                <div>
                  <div className="font-display text-xl font-bold text-[#f6f1e8]">1</div>
                  <div className="text-[11px] text-[rgba(246,241,232,.6)]">dashboard</div>
                </div>
                <div>
                  <div className="font-display text-xl font-bold text-[var(--home-online)]">↓</div>
                  <div className="text-[11px] text-[rgba(246,241,232,.6)]">truck rolls</div>
                </div>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-4 px-5 py-10 sm:flex-row sm:items-center">
          <div>
            <Logo />
            <p className="mt-2 text-sm text-[var(--home-muted)]">Set up your copiers once. Everyone prints, and scans.</p>
          </div>
          <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-[var(--home-muted)]">
            <a href="#what" className="hover:text-ink">Product</a>
            <a href="#scanning" className="hover:text-ink">Scanning</a>
            <a href="#office" className="hover:text-ink">For offices</a>
            <a href="#field" className="hover:text-ink">For technicians</a>
            <Link href="/field" className="hover:text-ink">Field Tool</Link>
            <a href="#dealers" className="hover:text-ink">For dealers</a>
            <Link href="/about" className="hover:text-ink">About</Link>
            <Link href="/pricing" className="hover:text-ink">Pricing</Link>
          </div>
        </div>
      </footer>
    </div>
  );
}

function PrinterIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      <path d="M6 9V4h12v5" />
      <rect x="4" y="9" width="16" height="7" rx="2" />
      <path d="M7 16h10v4H7z" />
    </svg>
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

function PillarIcon({ name }: { name: (typeof pillars)[number][0] }) {
  const paths = {
    print: (
      <>
        <path d="M6 9V4h12v5" />
        <rect x="4" y="9" width="16" height="7" rx="2" />
        <path d="M7 16h10v4H7z" />
      </>
    ),
    mail: (
      <>
        <rect x="3" y="5" width="18" height="14" rx="2" />
        <path d="m4 7 8 6 8-6" />
      </>
    ),
    book: (
      <>
        <path d="M5 4h13v16H5z" />
        <path d="M5 4v16" />
        <circle cx="12" cy="10" r="2" />
        <path d="M9.5 15c.5-1.5 4.5-1.5 5 0" />
      </>
    ),
    wrench: <path d="M14 7a4 4 0 0 1-5 5l-6 6 2 2 6-6a4 4 0 0 1 5-5z" />,
    layers: (
      <>
        <path d="m12 3 9 5-9 5-9-5 9-5z" />
        <path d="m3 13 9 5 9-5" />
      </>
    ),
    pc: (
      <>
        <rect x="3" y="4" width="18" height="12" rx="2" />
        <path d="M8 20h8M12 16v4" />
      </>
    ),
  };
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true">
      {paths[name]}
    </svg>
  );
}
