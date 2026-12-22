"use client";

import { useEffect, useState } from "react";

const tabs = [
  { id: "how", label: "How" },
  { id: "scanning", label: "Scanning" },
  { id: "office", label: "Office" },
  { id: "dealers", label: "Dealers" },
] as const;

export function HomeTabs() {
  const [active, setActive] = useState<string>("how");

  useEffect(() => {
    const nodes = tabs
      .map((tab) => document.getElementById(tab.id))
      .filter((node): node is HTMLElement => node instanceof HTMLElement);
    if (nodes.length === 0) return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target.id) setActive(visible.target.id);
      },
      { rootMargin: "-30% 0px -45% 0px", threshold: [0.15, 0.4] },
    );
    nodes.forEach((node) => observer.observe(node));
    return () => observer.disconnect();
  }, []);

  return (
    <nav
      className="fixed inset-x-0 bottom-0 z-30 border-t border-line bg-card/95 pb-[max(0.25rem,env(safe-area-inset-bottom))] backdrop-blur md:hidden"
      aria-label="Sections"
    >
      <div className="grid grid-cols-4">
        {tabs.map((tab) => {
          const on = active === tab.id;
          return (
            <a
              key={tab.id}
              href={`#${tab.id}`}
              aria-current={on ? "true" : undefined}
              onClick={() => setActive(tab.id)}
              className={`flex min-h-14 flex-col items-center justify-center gap-1 text-xs font-medium ${on ? "text-olive" : "text-muted"}`}
            >
              <TabIcon id={tab.id} />
              {tab.label}
            </a>
          );
        })}
      </div>
    </nav>
  );
}

function TabIcon({ id }: { id: (typeof tabs)[number]["id"] }) {
  const common = { viewBox: "0 0 24 24", className: "size-5", fill: "none", stroke: "currentColor", strokeWidth: 1.8, "aria-hidden": true as const };
  if (id === "how") {
    return (
      <svg {...common}>
        <path d="M8 6h11M8 12h11M8 18h11" strokeLinecap="round" />
        <circle cx="4.5" cy="6" r="1" fill="currentColor" stroke="none" />
        <circle cx="4.5" cy="12" r="1" fill="currentColor" stroke="none" />
        <circle cx="4.5" cy="18" r="1" fill="currentColor" stroke="none" />
      </svg>
    );
  }
  if (id === "scanning") {
    return (
      <svg {...common}>
        <path d="M7 3h10a2 2 0 0 1 2 2v14l-4-2-3 2-3-2-4 2V5a2 2 0 0 1 2-2z" strokeLinejoin="round" />
      </svg>
    );
  }
  if (id === "office") {
    return (
      <svg {...common}>
        <path d="M4 20V8l8-4 8 4v12" strokeLinejoin="round" />
        <path d="M9 20v-6h6v6" strokeLinejoin="round" />
      </svg>
    );
  }
  return (
    <svg {...common}>
      <circle cx="8" cy="9" r="2.2" />
      <circle cx="16" cy="9" r="2.2" />
      <path d="M4.5 18c.6-2.2 2.2-3.2 3.5-3.2S11 15.8 11.5 18M12.5 18c.6-2.2 2.2-3.2 3.5-3.2s2.9 1 3.5 3.2" strokeLinecap="round" />
    </svg>
  );
}
