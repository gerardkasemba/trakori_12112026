import { CopyButton } from "@/components/copy-button";
import { dateOnly } from "@/lib/format";

/** A code is shown once, right after it is made. Afterwards only its last four characters are kept. */
export function AccessCodeReveal({ code, expiresAt }: { code: string; expiresAt: string }) {
  return (
    <div className="rounded-xl border-2 border-olive bg-olive/5 p-5">
      <p className="text-sm font-semibold">Access code</p>
      <p className="mt-2 font-mono text-2xl font-semibold tracking-wider sm:text-3xl" aria-live="polite">
        {code}
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <CopyButton text={code} label="Copy code" />
        <span className="text-sm text-muted">Works once. Expires {dateOnly(expiresAt)}.</span>
      </div>
      <p className="mt-4 text-sm">
        <strong>Copy it now.</strong> For security it is shown only this once. If it is lost, make a new one.
      </p>
      <p className="mt-2 text-sm text-muted">
        On the client&apos;s TraKoRi PC: open TraKoRi, go to Settings › Dealer connection, enter the code and choose
        Connect.
      </p>
    </div>
  );
}
