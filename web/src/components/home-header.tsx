"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Logo } from "@/components/logo";

const officeLinks = [
  { href: "#what", label: "Product" },
  { href: "#scanning", label: "Scanning" },
  { href: "#office", label: "For offices" },
  { href: "#field", label: "For technicians" },
  { href: "#dealers", label: "For dealers" },
];

const fieldLinks = [
  { href: "#what", label: "What it does" },
  { href: "#how", label: "How it works" },
  { href: "#brands", label: "Brands" },
  { href: "#download", label: "Download" },
];

export function HomeHeader({ variant = "office" }: { variant?: "office" | "field" }) {
  const [open, setOpen] = useState(false);
  const links = variant === "field" ? fieldLinks : officeLinks;
  const actionHref = variant === "field" ? "#download" : "/login";
  const actionLabel = variant === "field" ? "Download" : "Dealer sign in";

  useEffect(() => {
    document.body.style.overflow = open ? "hidden" : "";
    return () => {
      document.body.style.overflow = "";
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <>
    <header className="sticky top-0 z-40 border-b border-line bg-[color-mix(in_srgb,var(--home-bg)_90%,transparent)] backdrop-blur">
      <div className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-5">
        <Logo />
        <nav className="ml-6 hidden items-center gap-6 text-sm text-[var(--home-muted)] md:flex" aria-label="Main">
          {links.map((link) => (
            <a key={link.href} href={link.href} className="hover:text-ink">
              {link.label}
            </a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          {variant === "field" ? (
            <a href={actionHref} className="inline-flex items-center rounded-lg bg-olive px-3.5 py-2 text-sm font-semibold text-white hover:bg-olive-dark">
              {actionLabel}
            </a>
          ) : (
            <Link href={actionHref} className="inline-flex items-center rounded-lg bg-olive px-3.5 py-2 text-sm font-semibold text-white hover:bg-olive-dark">
              {actionLabel}
            </Link>
          )}
          <button
            type="button"
            className="inline-flex size-10 items-center justify-center rounded-lg border border-line bg-card md:hidden"
            aria-expanded={open}
            aria-controls="home-menu"
            onClick={() => setOpen(true)}
          >
            <span className="sr-only">Open menu</span>
            <MenuIcon />
          </button>
        </div>
      </div>
    </header>
      {open ? (
        <div className="fixed inset-0 z-50 md:hidden">
          <button type="button" className="absolute inset-0 bg-ink/50" aria-label="Close menu" onClick={() => setOpen(false)} />
          <nav
            id="home-menu"
            aria-label="Main"
            className="absolute inset-y-0 right-0 flex w-[min(20rem,88vw)] flex-col bg-card pt-[env(safe-area-inset-top)] shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <p className="font-display text-lg font-semibold">Menu</p>
              <button
                type="button"
                className="inline-flex size-11 items-center justify-center rounded-xl border border-line"
                onClick={() => setOpen(false)}
              >
                <span className="sr-only">Close menu</span>
                <CloseIcon />
              </button>
            </div>
            <div className="flex flex-1 flex-col gap-1 overflow-y-auto p-3">
              {links.map((link) => (
                <a
                  key={link.href}
                  href={link.href}
                  className="rounded-xl px-4 py-3 text-base font-medium hover:bg-soft"
                  onClick={() => setOpen(false)}
                >
                  {link.label}
                </a>
              ))}
              {variant === "field" ? (
                <a href={actionHref} className="btn btn-primary mt-2" onClick={() => setOpen(false)}>
                  {actionLabel}
                </a>
              ) : (
                <Link href={actionHref} className="btn btn-primary mt-2" onClick={() => setOpen(false)}>
                  {actionLabel}
                </Link>
              )}
            </div>
          </nav>
        </div>
      ) : null}
    </>
  );
}

function MenuIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M4 7h16M4 12h16M4 17h16" strokeLinecap="round" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M6 6l12 12M18 6L6 18" strokeLinecap="round" />
    </svg>
  );
}
