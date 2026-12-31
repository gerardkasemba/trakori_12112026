"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Logo } from "@/components/logo";

const officeLinks = [
  { href: "/about", label: "About" },
  { href: "/pricing", label: "Pricing" },
  { href: "/field", label: "Field Tool" },
  { href: "/office/login", label: "Office sign in" },
];

const fieldLinks = [{ href: "/field", label: "Field Tool" }];

export function SiteHeader({ officeOpen = true }: { officeOpen?: boolean }) {
  const [open, setOpen] = useState(false);
  const links = officeOpen ? officeLinks : fieldLinks;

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
      <header className="sticky top-0 z-30 border-b border-line bg-paper/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3 pt-[max(0.75rem,env(safe-area-inset-top))] lg:px-6">
          <Logo />
          <nav className="hidden items-center gap-1 text-sm lg:flex" aria-label="Main">
            {links.map((link) => (
              <Link key={link.href} href={link.href} className="rounded-lg px-3 py-2 hover:bg-soft">
                {link.label}
              </Link>
            ))}
            {officeOpen ? (
              <Link href="/login" className="btn btn-secondary ml-1">
                Dealer sign in
              </Link>
            ) : null}
          </nav>
          <button
            type="button"
            className="inline-flex size-11 items-center justify-center rounded-xl border border-line bg-card lg:hidden"
            aria-expanded={open}
            aria-controls="site-menu"
            onClick={() => setOpen(true)}
          >
            <span className="sr-only">Open menu</span>
            <MenuIcon />
          </button>
        </div>
      </header>
      {open ? (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button type="button" className="absolute inset-0 bg-ink/50" aria-label="Close menu" onClick={() => setOpen(false)} />
          <nav
            id="site-menu"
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
            <div className="flex flex-1 flex-col gap-1 overflow-y-auto p-3 pb-[max(1rem,env(safe-area-inset-bottom))]">
              {links.map((link) => (
                <Link
                  key={link.href}
                  href={link.href}
                  className="rounded-xl px-4 py-3 text-base font-medium hover:bg-soft"
                  onClick={() => setOpen(false)}
                >
                  {link.label}
                </Link>
              ))}
              {officeOpen ? (
                <Link href="/login" className="btn btn-primary mt-2" onClick={() => setOpen(false)}>
                  Dealer sign in
                </Link>
              ) : null}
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
