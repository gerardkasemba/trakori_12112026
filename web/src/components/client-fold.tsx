export function ClientFold({
  open,
  title,
  detail,
  badge,
  badgeClass,
  children,
}: {
  open?: boolean;
  title: string;
  detail?: string;
  badge?: string;
  badgeClass?: string;
  children: React.ReactNode;
}) {
  return (
    <details className="card" open={open || undefined}>
      <summary className="flex min-h-16 cursor-pointer list-none items-center gap-3 px-4 py-3 sm:px-5 [&::-webkit-details-marker]:hidden">
        <span className="min-w-0 flex-1">
          <span className="block truncate font-display text-lg font-semibold">{title}</span>
          {detail ? <span className="mt-0.5 block truncate text-sm text-muted">{detail}</span> : null}
        </span>
        {badge ? <span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold ${badgeClass ?? "bg-soft"}`}>{badge}</span> : null}
        <svg viewBox="0 0 24 24" className="fold-chevron size-4 shrink-0 text-muted" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </summary>
      <div className="border-t border-line">{children}</div>
    </details>
  );
}
