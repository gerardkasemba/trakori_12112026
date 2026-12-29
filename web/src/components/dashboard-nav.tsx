"use client";

import Link from "next/link";
import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { Logo } from "@/components/logo";

export type NavItem = { href: string; label: string; badge?: number };
export type NavGroup = { id: string; label: string; items: NavItem[] };

const SHEET_ID = "mobile-nav";

function itemActive(href: string, path: string): boolean {
  if (href === "/dashboard") {
    return path === "/dashboard" || (path.startsWith("/dashboard/clients/") && !path.startsWith("/dashboard/clients/new"));
  }
  if (href === "/admin") return path === "/admin";
  return path === href || path.startsWith(`${href}/`);
}

function closeSheet() {
  const box = document.getElementById(SHEET_ID);
  if (box instanceof HTMLInputElement) box.checked = false;
}

export function DashboardNav({
  groups,
  company,
  email,
  home = "/dashboard",
}: {
  groups: NavGroup[];
  company: string;
  email: string;
  home?: string;
}) {
  const path = usePathname();

  useEffect(() => {
    closeSheet();
  }, [path]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") closeSheet();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return (
    <>
      <div className="md:hidden">
        <input id={SHEET_ID} type="checkbox" className="sr-only" />
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-paper px-4 py-3">
          <Logo href={home} />
          <p className="min-w-0 flex-1 truncate text-sm text-muted">{company}</p>
          <label htmlFor={SHEET_ID} className="inline-flex size-11 shrink-0 cursor-pointer touch-manipulation items-center justify-center rounded-lg border border-line bg-card">
            <span className="sr-only">Open menu</span>
            <MenuIcon />
          </label>
        </header>
        <label htmlFor={SHEET_ID} className="nav-sheet-backdrop" aria-label="Close menu" />
        <aside className="nav-sheet-panel" aria-label="Dashboard">
          <NavPanel groups={groups} path={path} company={company} email={email} home={home} sheetId={SHEET_ID} />
        </aside>
      </div>

      <nav className="fixed inset-y-0 left-0 z-40 hidden w-64 flex-col border-r border-line bg-card md:flex" aria-label="Dashboard">
        <NavPanel groups={groups} path={path} company={company} email={email} home={home} />
      </nav>
    </>
  );
}

function NavPanel({
  groups,
  path,
  company,
  email,
  home,
  sheetId,
}: {
  groups: NavGroup[];
  path: string;
  company: string;
  email: string;
  home: string;
  sheetId?: string;
}) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-4">
        <Logo href={home} />
        {sheetId ? (
          <label htmlFor={sheetId} className="inline-flex size-11 shrink-0 cursor-pointer touch-manipulation items-center justify-center rounded-lg border border-line">
            <span className="sr-only">Close menu</span>
            <CloseIcon />
          </label>
        ) : null}
      </div>

      <div className="flex-1 overflow-y-auto overscroll-contain px-3 py-4">
        {groups.map((group, index) => (
          <section key={group.id} className={index === 0 ? "" : "mt-6"} aria-label={group.label}>
            {group.items.length > 1 ? (
              <h2 className="px-3 pb-1 text-xs font-semibold uppercase tracking-wider text-muted">{group.label}</h2>
            ) : null}
            <ul className="space-y-1">
              {group.items.map((item) => (
                <li key={item.href}>
                  <NavLink item={item} path={path} />
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      <div className="border-t border-line p-4">
        <p className="truncate text-sm font-semibold">{company}</p>
        <p className="truncate text-xs text-muted">{email}</p>
        <form action="/logout" method="post" className="mt-3">
          <button type="submit" className="btn btn-secondary w-full">
            Sign out
          </button>
        </form>
      </div>
    </div>
  );
}

function NavLink({ item, path }: { item: NavItem; path: string }) {
  const on = itemActive(item.href, path);
  return (
    <Link
      href={item.href}
      aria-current={on ? "page" : undefined}
      className={`flex min-h-11 items-center gap-3 rounded-lg px-3 text-sm ${on ? "bg-olive font-semibold text-white" : "text-ink hover:bg-soft"}`}
    >
      <NavIcon href={item.href} />
      <span className="min-w-0 flex-1 truncate">{item.label}</span>
      {item.badge ? (
        <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${on ? "bg-white text-bad" : "bg-bad text-white"}`}>
          {item.badge > 99 ? "99+" : item.badge}
        </span>
      ) : null}
    </Link>
  );
}

function NavIcon({ href }: { href: string }) {
  const props = {
    viewBox: "0 0 24 24",
    className: "size-4 shrink-0",
    "aria-hidden": true as const,
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.75,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
  };
  if (href === "/dashboard/clients/new") {
    return (
      <svg {...props}>
        <path d="M12 5v14M5 12h14" />
      </svg>
    );
  }
  if (href === "/dashboard/alerts") {
    return (
      <svg {...props}>
        <path d="M6 9a6 6 0 0 1 12 0c0 7 3 7 3 9H3c0-2 3-2 3-9" />
        <path d="M10 20a2 2 0 0 0 4 0" />
      </svg>
    );
  }
  if (href === "/dashboard/supplies") {
    return (
      <svg {...props}>
        <path d="M12 3 20 7.5v9L12 21 4 16.5v-9L12 3z" />
        <path d="M12 12 4.5 7.5M12 12l7.5-4.5M12 12v9" />
      </svg>
    );
  }
  if (href === "/dashboard/billing") {
    return (
      <svg {...props}>
        <rect x="5" y="3" width="14" height="18" rx="2" />
        <path d="M8 8h8M8 12h8M8 16h5" />
      </svg>
    );
  }
  if (href === "/dashboard/team") {
    return (
      <svg {...props}>
        <circle cx="9" cy="9" r="3" />
        <path d="M4 19c.6-2.6 2.6-4 5-4s4.4 1.4 5 4" />
        <circle cx="17" cy="10" r="2.2" />
        <path d="M16 15.2c1.8.3 3.2 1.4 3.8 3.3" />
      </svg>
    );
  }
  if (href === "/dashboard/notifications") {
    return (
      <svg {...props}>
        <rect x="3" y="5" width="18" height="14" rx="2" />
        <path d="m4 7 8 6 8-6" />
      </svg>
    );
  }
  if (href === "/admin") {
    return (
      <svg {...props}>
        <path d="M12 3 5 6v6c0 4.2 2.8 7.2 7 8.5 4.2-1.3 7-4.3 7-8.5V6l-7-3z" />
      </svg>
    );
  }
  if (href === "/admin/dealers") {
    return (
      <svg {...props}>
        <circle cx="9" cy="8" r="3" />
        <path d="M3.5 19c.7-3 2.8-4.5 5.5-4.5S13.8 16 14.5 19" />
        <circle cx="17" cy="9" r="2.2" />
        <path d="M16.2 14.6c1.9.4 3.3 1.6 3.8 3.4" />
      </svg>
    );
  }
  if (href === "/admin/offices") {
    return (
      <svg {...props}>
        <path d="M4 20V6.5L12 3l8 3.5V20" />
        <path d="M9 20v-6h6v6" />
        <path d="M8 10h.01M12 10h.01M16 10h.01" />
      </svg>
    );
  }
  if (href === "/admin/paying") {
    return (
      <svg {...props}>
        <rect x="3" y="6" width="18" height="12" rx="2" />
        <path d="M3 10h18" />
        <path d="M7 15h4" />
      </svg>
    );
  }
  if (href === "/admin/licenses") {
    return (
      <svg {...props}>
        <circle cx="8" cy="12" r="3.2" />
        <path d="M11 12h9M17 12v3M20 12v2" />
      </svg>
    );
  }
  if (href === "/admin/trials") {
    return (
      <svg {...props}>
        <circle cx="12" cy="13" r="7" />
        <path d="M12 13V9.5M12 13l2.5 1.5" />
        <path d="M9 4h6" />
      </svg>
    );
  }
  if (href === "/admin/plans") {
    return (
      <svg {...props}>
        <path d="M8 6h12M8 12h12M8 18h12" />
        <path d="M4 6h.01M4 12h.01M4 18h.01" />
      </svg>
    );
  }
  if (href === "/admin/drivers") {
    return (
      <svg {...props}>
        <path d="M12 4v10" />
        <path d="m8 10 4 4 4-4" />
        <path d="M5 18h14" />
      </svg>
    );
  }
  if (href === "/admin/site") {
    return (
      <svg {...props}>
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <path d="M3 9h18" />
        <path d="M8 13h8M8 16h5" />
      </svg>
    );
  }
  if (href === "/admin/settings") {
    return (
      <svg {...props}>
        <circle cx="12" cy="12" r="3" />
        <path d="M19.4 13a7.7 7.7 0 0 0 .1-2l2-1.5-2-3.4-2.4.9a7.4 7.4 0 0 0-1.7-1L14.9 3h-5.8L8.6 6a7.4 7.4 0 0 0-1.7 1L4.5 6.1l-2 3.4 2 1.5a7.7 7.7 0 0 0 .1 2l-2 1.5 2 3.4 2.4-.9a7.4 7.4 0 0 0 1.7 1l.5 3h5.8l.5-3a7.4 7.4 0 0 0 1.7-1l2.4.9 2-3.4z" />
      </svg>
    );
  }
  if (href === "/admin/resend") {
    return (
      <svg {...props}>
        <rect x="3" y="5" width="18" height="14" rx="2" />
        <path d="m4 7 8 6 8-6" />
      </svg>
    );
  }
  if (href === "/admin/discounts") {
    return (
      <svg {...props}>
        <path d="M4 12.5 12.5 4H20v7.5L11.5 20 4 12.5z" />
        <circle cx="16" cy="8" r="1.2" />
      </svg>
    );
  }
  if (href === "/admin/prices/history") {
    return (
      <svg {...props}>
        <path d="M4 19V5" />
        <path d="M4 19h16" />
        <path d="m7 14 3.5-4 3 2.5L18 8" />
      </svg>
    );
  }
  return (
    <svg {...props}>
      <path d="M4 20V6.5L12 3l8 3.5V20" />
      <path d="M9 20v-6h6v6" />
    </svg>
  );
}

function MenuIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round">
      <path d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round">
      <path d="M6 6l12 12M18 6 6 18" />
    </svg>
  );
}
