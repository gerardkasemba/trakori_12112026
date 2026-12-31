import type { Metadata } from "next";
import { siteUrl } from "@/lib/env";

export const SITE_NAME = "TraKoRi";
export const SITE_TAGLINE = "Make every copier in the office just work";
export const SITE_DESCRIPTION =
  "TraKoRi runs on one office computer and makes copiers of any brand print, scan to email, and share one address book.";

export const PUBLIC_PATHS = ["/", "/about", "/pricing", "/join", "/office/signup", "/field"] as const;
export const FIELD_PUBLIC_PATHS = ["/", "/field"] as const;

const PRIVATE_ROBOTS = { index: false, follow: false } as const;

export function absoluteUrl(path: string): string {
  const base = siteUrl();
  if (!path || path === "/") return base;
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

export function pageMetadata({
  title,
  description,
  path,
  index = true,
}: {
  title: string;
  description: string;
  path: string;
  index?: boolean;
}): Metadata {
  const socialTitle = title.includes(SITE_NAME) ? title : `${title} · ${SITE_NAME}`;
  return {
    title,
    description,
    alternates: { canonical: path },
    robots: index ? { index: true, follow: true } : PRIVATE_ROBOTS,
    openGraph: {
      title: socialTitle,
      description,
      url: path,
      siteName: SITE_NAME,
      type: "website",
      locale: "en_US",
      images: [{ url: "/opengraph-image", width: 1200, height: 630, alt: `${SITE_NAME} · ${SITE_TAGLINE}` }],
    },
    twitter: {
      card: "summary_large_image",
      title: socialTitle,
      description,
      images: ["/twitter-image"],
    },
  };
}

export function privateMetadata(title: string, path: string): Metadata {
  return {
    title,
    alternates: { canonical: path },
    robots: PRIVATE_ROBOTS,
    openGraph: {
      title: `${title} · ${SITE_NAME}`,
      url: path,
      siteName: SITE_NAME,
      images: [{ url: "/opengraph-image", width: 1200, height: 630, alt: `${SITE_NAME} · ${SITE_TAGLINE}` }],
    },
    twitter: {
      card: "summary_large_image",
      title: `${title} · ${SITE_NAME}`,
      images: ["/twitter-image"],
    },
  };
}
