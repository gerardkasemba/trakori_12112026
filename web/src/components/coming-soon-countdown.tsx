"use client";

import { useEffect, useState } from "react";
import { comingSoonRemaining, type ComingSoonRemaining } from "@/lib/coming-soon-launch";

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-2xl bg-ink px-3 py-4 text-center text-paper sm:px-4">
      <div className="font-display text-3xl font-bold tracking-tight sm:text-4xl">{value}</div>
      <div className="mt-1 text-[11px] font-semibold uppercase tracking-[0.16em] text-paper/65">{label}</div>
    </div>
  );
}

export function ComingSoonCountdown({ initial }: { initial: ComingSoonRemaining }) {
  const [left, setLeft] = useState(initial);

  useEffect(() => {
    const tick = () => setLeft(comingSoonRemaining());
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-olive">
        {left.done ? "Launch day is here" : "Launching in"}
      </p>
      <div className="mt-3 grid grid-cols-4 gap-2 sm:gap-3" aria-live="polite">
        <Tile label="Days" value={String(left.days)} />
        <Tile label="Hours" value={pad(left.hours)} />
        <Tile label="Minutes" value={pad(left.minutes)} />
        <Tile label="Seconds" value={pad(left.seconds)} />
      </div>
    </div>
  );
}
