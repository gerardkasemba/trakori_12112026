"use client";

import { FormEvent, useState } from "react";
import { ComingSoonCountdown } from "@/components/coming-soon-countdown";
import type { ComingSoonRemaining } from "@/lib/coming-soon-launch";

export function ComingSoonForm({ initial }: { initial: ComingSoonRemaining }) {
  const [email, setEmail] = useState("");
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const [message, setMessage] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setPending(true);
    setMessage("");
    try {
      const answer = await fetch("/api/coming-soon", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email }),
      });
      const body = (await answer.json()) as { message?: string };
      if (!answer.ok) {
        setMessage(body.message || "The email could not be saved.");
        return;
      }
      setDone(true);
    } catch {
      setMessage("The email could not be saved.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="rounded-3xl border-2 border-olive bg-card p-5 shadow-[0_18px_50px_rgba(61,90,44,0.16)] sm:p-8">
      <ComingSoonCountdown initial={initial} />
      <div className="mt-7 border-t border-line pt-7">
        <h2 className="text-2xl font-bold tracking-tight text-ink">Get the launch email</h2>
        <p className="mt-2 max-w-xl text-base leading-relaxed text-ink/75">
          Leave your email and we will write you the moment TraKoRi is ready. One email. No spam, ever.
        </p>
        {done ? (
          <p className="mt-5 text-base font-semibold text-good">Thanks, you are on the list. We will email you the moment it is ready.</p>
        ) : (
          <form onSubmit={onSubmit} className="mt-5 flex flex-col gap-3 sm:flex-row">
            <label className="sr-only" htmlFor="coming-soon-email">Email</label>
            <input
              id="coming-soon-email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@email.com"
              className="min-h-14 flex-1 rounded-2xl border-2 border-olive/30 bg-paper px-5 text-lg text-ink placeholder:text-ink/40 focus:border-olive focus:outline-none focus:ring-4 focus:ring-olive/20"
            />
            <button
              type="submit"
              disabled={pending}
              className="min-h-14 rounded-2xl bg-olive px-8 text-base font-semibold text-white hover:bg-olive-dark disabled:opacity-60"
            >
              {pending ? "Saving..." : "Notify me"}
            </button>
          </form>
        )}
        {message ? <p className="mt-3 text-sm text-bad">{message}</p> : null}
      </div>
    </div>
  );
}
