import type { Metadata } from "next";
import { FieldHome } from "@/components/field-home";
import { OfficeHome } from "@/components/office-home";
import { getSession } from "@/lib/dealer";
import { officeSiteOpen } from "@/lib/office-gate";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TAGLINE, pageMetadata } from "@/lib/seo";
import { homepageOf, loadSitePublic } from "@/lib/site-home";

export const dynamic = "force-dynamic";

async function shownHomepage(previewRaw: string | undefined) {
  const site = await loadSitePublic();
  const preview = previewRaw === "field" || previewRaw === "office" ? homepageOf(previewRaw) : "";
  if (preview === "office" && !officeSiteOpen(site.homepage)) {
    const session = await getSession();
    if (!session?.isAdmin) return { site, homepage: site.homepage };
  }
  return { site, homepage: preview || site.homepage };
}

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}): Promise<Metadata> {
  const query = await searchParams;
  const { homepage } = await shownHomepage(query.preview);
  if (homepage === "field") {
    return {
      ...pageMetadata({
        title: "TraKoRi Field Tool",
        description: "A free tool made by a copier tech. Download the TraKoRi Field Tool, pull an address book and scan-to-email settings, then save or push them.",
        path: "/",
      }),
      title: { absolute: "TraKoRi, a free tool, made by a copier tech" },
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
  const { site, homepage } = await shownHomepage(query.preview);
  if (homepage === "field") return <FieldHome downloads={site.downloads} />;
  return <OfficeHome downloads={site.downloads} />;
}
