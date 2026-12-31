import { IBM_Plex_Sans, Sora } from "next/font/google";
import { ComingSoonForm } from "@/components/coming-soon-form";
import { Logo } from "@/components/logo";
import { comingSoonRemaining } from "@/lib/coming-soon-launch";

const sora = Sora({ subsets: ["latin"], weight: ["500", "600", "700"], variable: "--font-home-display" });
const plex = IBM_Plex_Sans({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-home-body" });

const LINKEDIN = "https://www.linkedin.com/in/gerard-kasemba-9374a367/";

export function ComingSoonHome() {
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
          <p className="mb-5 text-xs font-semibold uppercase tracking-[0.14em] text-olive">Coming soon · for copier techs</p>
          <h1 className="mb-6 max-w-4xl text-4xl font-bold leading-[1.08] tracking-tight text-ink sm:text-5xl">
            Move a copier&apos;s address book and scan-to-email, across any brand.
          </h1>
          <p className="mb-8 max-w-2xl text-lg leading-relaxed text-ink/80">
            TraKoRi is a free tool for techs. We are putting the finishing touches on a properly signed,
            trusted release, plus short videos showing exactly how it works. Want to know the moment it is ready?
          </p>
          <ComingSoonForm initial={comingSoonRemaining()} />
        </section>

        <section className="border-b border-line py-14">
          <div className="overflow-hidden rounded-2xl border border-line bg-card shadow-sm">
            <img src="/field-dashboard.png" alt="A preview of the TraKoRi Field Tool" className="block w-full" />
          </div>
          <p className="mt-3 text-sm text-ink/55">A peek at what is coming, the Field Tool dashboard.</p>
        </section>

        <section className="grid gap-5 border-b border-line py-14 sm:grid-cols-3">
          <div>
            <h2 className="mb-1.5 text-sm font-semibold text-ink">Across brands</h2>
            <p className="text-sm leading-relaxed text-ink/70">Pull from a Kyocera, push to a Canon. Kyocera, Canon, Ricoh, HP, Xerox, Lexmark, Toshiba and their families.</p>
          </div>
          <div>
            <h2 className="mb-1.5 text-sm font-semibold text-ink">Address book and scan-to-email</h2>
            <p className="text-sm leading-relaxed text-ink/70">Pulled off one machine and onto the next in minutes, no rebuilding by hand.</p>
          </div>
          <div>
            <h2 className="mb-1.5 text-sm font-semibold text-ink">Free, on your laptop</h2>
            <p className="text-sm leading-relaxed text-ink/70">Runs local, no account, no server. Demo videos on the way.</p>
          </div>
        </section>

        <section className="py-14">
          <div className="flex items-center gap-4 rounded-2xl border border-line bg-card p-5">
            <img src="/gerard.jpg" alt="Gerard Kasemba" className="size-14 shrink-0 rounded-full object-cover ring-2 ring-line" />
            <p className="text-sm leading-relaxed text-ink/75">
              Built by <span className="font-semibold text-ink">Gerard Kasemba</span>, a working copier field tech with 5+ years
              in the field, the tool he wished he had on the job.
            </p>
          </div>
        </section>
      </main>

      <footer className="mt-6 bg-ink text-paper/70">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-6 text-sm">
          <span>TraKoRi, coming soon</span>
          <a href={LINKEDIN} target="_blank" rel="noreferrer" className="hover:text-paper">LinkedIn</a>
        </div>
      </footer>
    </div>
  );
}
