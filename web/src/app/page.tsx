import type { Metadata } from "next";
import { ComingSoonHome } from "@/components/coming-soon-home";
import { FieldHome } from "@/components/field-home";
import { OfficeHome } from "@/components/office-home";
import { getSession } from "@/lib/dealer";
import { fieldSiteOpen, officeSiteOpen } from "@/lib/office-gate";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TAGLINE, pageMetadata } from "@/lib/seo";
import { homepageOf, loadSitePublic, type HomepageKind } from "@/lib/site-home";

export const dynamic = "force-dynamic";

function previewOf(raw: string | undefined): HomepageKind | "" {
  return raw === "field" || raw === "office" || raw === "coming" ? homepageOf(raw) : "";
}

async function shownHomepage(previewRaw: string | undefined) {
  const site = await loadSitePublic();
  const preview = previewOf(previewRaw);
  if (!preview || preview === site.homepage) return { site, homepage: site.homepage };
  const closed =
    (preview === "office" && !officeSiteOpen(site.homepage)) ||
    (preview === "field" && !fieldSiteOpen(site.homepage)) ||
    preview === "coming";
  if (closed) {
    const session = await getSession();
    if (!session?.isAdmin) return { site, homepage: site.homepage };
  }
  return { site, homepage: preview };
}

export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}): Promise<Metadata> {
  const query = await searchParams;
  const { homepage } = await shownHomepage(query.preview);
  if (homepage === "coming") {
    return {
      ...pageMetadata({
        title: "TraKoRi, coming soon",
        description: "TraKoRi is a free tool for copier techs. Leave your email and we will tell you the moment it is ready.",
        path: "/",
      }),
      title: { absolute: "TraKoRi, coming soon" },
    };
  }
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
  if (homepage === "coming") return <ComingSoonHome />;
  if (homepage === "field") return <FieldHome downloads={site.downloads} />;
  return <OfficeHome downloads={site.downloads} />;
}
