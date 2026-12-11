import type { Connection } from "@/lib/format";

const CONNECTION: Record<Connection, { text: string; tone: string }> = {
  connected: { text: "Connected", tone: "bg-good/10 text-good" },
  offline: { text: "Not checking in", tone: "bg-bad/10 text-bad" },
  waiting: { text: "Waiting for access code", tone: "bg-soft text-muted" },
  disconnected: { text: "Disconnected", tone: "bg-soft text-muted" },
};

export function ConnectionBadge({ state }: { state: Connection }) {
  const { text, tone } = CONNECTION[state];
  return <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ${tone}`}>{text}</span>;
}

export function CopierStatus({ status }: { status: string }) {
  const word = status || "Unknown";
  const low = word.toLowerCase();
  const tone =
    low === "offline"
      ? "bg-bad/10 text-bad"
      : low === "ready" || low === "printing" || low === "online"
        ? "bg-good/10 text-good"
        : low === "sleeping" || low.startsWith("warming")
          ? "bg-soft text-muted"
          : "bg-warn/10 text-warn";
  return <span className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-semibold ${tone}`}>{word}</span>;
}

/** A level bar. Below 15% is shown in red. */
export function LevelBar({ label, percent }: { label: string; percent: number | null | undefined }) {
  const known = typeof percent === "number" && percent >= 0;
  const value = known ? Math.min(100, percent) : 0;
  const low = known && value < 15;
  return (
    <div>
      <div className="mb-1 flex justify-between text-sm">
        <span>{label}</span>
        <span className={low ? "font-semibold text-bad" : "text-muted"}>{known ? `${value}%` : "Not reported"}</span>
      </div>
      <div
        className="h-2 overflow-hidden rounded-full bg-soft"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={known ? value : undefined}
      >
        <div className={`h-full rounded-full ${low ? "bg-bad" : "bg-olive"}`} style={{ width: `${value}%` }} />
      </div>
    </div>
  );
}
