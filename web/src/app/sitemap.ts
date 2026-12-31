import type { MetadataRoute } from "next";
import { publicPathsFor } from "@/lib/office-gate";
import { absoluteUrl } from "@/lib/seo";
import { loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const site = await loadSitePublic();
  return publicPathsFor(site.homepage).map((path) => ({
    url: absoluteUrl(path),
    changeFrequency: path === "/" ? "weekly" : "monthly",
    priority: path === "/" ? 1 : 0.7,
  }));
}
