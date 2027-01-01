import type { MetadataRoute } from "next";
import { siteUrl } from "@/lib/env";
import { fieldSiteOpen, officeSiteOpen } from "@/lib/office-gate";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export default async function robots(): Promise<MetadataRoute.Robots> {
  const base = siteUrl();
  const site = await loadSitePublic();
  const officeClosed = !officeSiteOpen(site.homepage);
  const fieldClosed = !fieldSiteOpen(site.homepage);
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: [
        "/dashboard",
        "/admin",
        "/account",
        "/api/",
        "/auth/",
        ...(officeClosed ? ["/about", "/pricing", "/join", "/office", "/downloads/TraKoRi-Host-Setup.exe", "/downloads/TraKoRi-Host.pkg", "/downloads/TraKoRi-Host.zip"] : []),
        ...(fieldClosed ? ["/field", "/downloads/TraKoRi-Field-Setup.exe", "/downloads/TraKoRi-Field.pkg", "/downloads/TraKoRi-Field.zip"] : []),
      ],
    },
    sitemap: `${base}/sitemap.xml`,
    host: base,
  };
}
