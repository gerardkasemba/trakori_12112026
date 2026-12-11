import Link from "next/link";

/** The Pulse mark and name, drawn inline so it follows the page's colors. */
export function Logo({ href = "/", light = false }: { href?: string; light?: boolean }) {
  return (
    <Link href={href} className="inline-flex items-center gap-2.5" aria-label="TraKoRi home">
      <svg viewBox="0 0 96 96" className="size-8 shrink-0" aria-hidden="true">
        <circle cx="48" cy="48" r="40" fill={light ? "#a9c48f" : "#3d5a2c"} />
        <path
          d="M14 52 H33 L40 36 L48 66 L55 42 L60 52 H82"
          fill="none"
          stroke={light ? "#1c2430" : "#fffdf8"}
          strokeWidth="5.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <span className={`font-display text-xl font-semibold tracking-tight ${light ? "text-paper" : "text-ink"}`}>
        TraKo<span className={light ? "text-olive-light" : "text-olive"}>R</span>i
      </span>
    </Link>
  );
}
