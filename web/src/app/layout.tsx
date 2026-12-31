import type { Metadata, Viewport } from "next";
import { currentHomepage } from "@/lib/homepage-flag";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TAGLINE } from "@/lib/seo";
import { siteUrl } from "@/lib/env";
import "./globals.css";

const FIELD_TITLE = "TraKoRi, a free tool, made by a copier tech";
const FIELD_DESCRIPTION =
  "A free tool made by a copier tech. Download the TraKoRi Field Tool, pull an address book and scan-to-email settings, then save or push them.";
const COMING_TITLE = "TraKoRi, coming soon";
const COMING_DESCRIPTION =
  "TraKoRi is a free tool for copier techs. Leave your email and we will tell you the moment it is ready.";

export async function generateMetadata(): Promise<Metadata> {
  const homepage = await currentHomepage();
  const field = homepage === "field";
  const coming = homepage === "coming";
  const title = coming ? COMING_TITLE : field ? FIELD_TITLE : `${SITE_NAME} · ${SITE_TAGLINE}`;
  const description = coming ? COMING_DESCRIPTION : field ? FIELD_DESCRIPTION : SITE_DESCRIPTION;
  return {
    metadataBase: new URL(siteUrl()),
    title: { default: title, template: `%s · ${SITE_NAME}` },
    description,
    applicationName: SITE_NAME,
    authors: [{ name: "Gerard Kasemba" }],
    creator: "Gerard Kasemba",
    publisher: SITE_NAME,
    category: "business",
    keywords: coming
      ? ["TraKoRi", "coming soon", "copier technician", "scan to email", "copier address book", "Kyocera", "Canon", "Ricoh", "HP", "Xerox"]
      : field
        ? ["TraKoRi", "Field Tool", "copier technician", "scan to email", "copier address book", "Kyocera", "Canon", "Ricoh", "HP", "Xerox"]
      : [
          "TraKoRi",
          "office copier software",
          "print server",
          "scan to email",
          "copier address book",
          "Kyocera",
          "Canon",
          "Ricoh",
          "HP",
          "Xerox",
        ],
    robots: {
      index: true,
      follow: true,
      googleBot: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1, "max-video-preview": -1 },
    },
    alternates: { canonical: "/" },
    openGraph: {
      type: "website",
      locale: "en_US",
      url: "/",
      siteName: SITE_NAME,
      title,
      description,
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
    },
    icons: {
      icon: [{ url: "/icon.svg", type: "image/svg+xml" }],
      apple: [{ url: "/apple-icon", sizes: "180x180", type: "image/png" }],
    },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#f3efe6",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-dvh bg-paper font-sans text-ink antialiased" suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
