import type { Metadata } from "next";
import { FieldHome } from "@/components/field-home";
import { OfficeHome } from "@/components/office-home";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TAGLINE, pageMetadata } from "@/lib/seo";
import { homepageOf, loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}): Promise<Metadata> {
  const query = await searchParams;
  const site = await loadSitePublic();
  const preview = query.preview === "field" || query.preview === "office" ? query.preview : "";
  const homepage = preview || site.homepage;
  if (homepage === "field") {
    return {
      ...pageMetadata({
        title: "TraKoRi Field Tool",
        description: "Download the free TraKoRi Field Tool. A copier technician runs it on their own laptop to pull an address book and scan-to-email settings, then save or push them.",
        path: "/",
      }),
      title: { absolute: "TraKoRi Field Tool · For technicians" },
    };
  }
  return {
    ...pageMetadata({
      title: `${SITE_NAME} · ${SITE_TAGLINE}`,
      description: SITE_DESCRIPTION,
      path: "/",
    }),
    title: { absolute: `${SITE_NAME} · ${SITE_TAGLINE}` },
  };
}

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const query = await searchParams;
  const site = await loadSitePublic();
  const preview = query.preview === "field" || query.preview === "office" ? homepageOf(query.preview) : "";
  const homepage = preview || site.homepage;
  if (homepage === "field") return <FieldHome downloads={site.downloads} />;
  return <OfficeHome downloads={site.downloads} />;
}
